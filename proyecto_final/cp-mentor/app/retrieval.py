"""Acceso al índice BGE/Chroma y carga de apuntes desde la aplicación."""
import hashlib
import sys
import threading
from functools import lru_cache

from pathlib import Path

from app.ranking import CandidateCatalog, hybrid_search

# Los scripts importan módulos vecinos; añadimos su carpeta para reutilizar ese código.
SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
from local_embeddings import LocalEmbedder, DEFAULT_CHUNK_TOKENS
from chunking import CHUNKING_VERSION, DEFAULT_OVERLAP_TOKENS, chunk_text
from vector_store import CONFIG, client, open_collection, stored_metadata

BASE_COLLECTIONS = ('codeforces', 'cp_algorithms')


class IndexNotReady(Exception):
    pass


# Reutilizamos una sola instancia del modelo para no cargarlo en cada pregunta.
@lru_cache(maxsize=1)
def embedder():
    return LocalEmbedder()


class Retriever:
    def __init__(self, db_path):
        self.db_path = db_path
        self.lock = threading.RLock()
        self.catalog = CandidateCatalog()

    def status(self):
        if not (self.db_path / 'chroma.sqlite3').is_file():
            return {'ready': False, 'collections': [], 'message': 'Aún no se ha generado la base vectorial.'}
        db = client(self.db_path)
        rows = []
        for name in BASE_COLLECTIONS:
            try:
                col = db.get_collection(name, embedding_function=None)
                meta = col.metadata or {}
                count = col.count()
                ready = meta.get('status') == 'ready' and meta.get('chunks') == count and count > 0
                if ready:
                    open_collection(db, name)
                rows.append({'name': name, 'chunks': count, 'expected': meta.get('chunks'),
                             'ready': ready, 'state': meta.get('status', 'unknown')})
            except Exception:
                rows.append({'name': name, 'chunks': 0, 'ready': False, 'state': 'missing_or_incompatible'})
        ready = all(row['ready'] for row in rows)
        return {'ready': ready, 'collections': rows,
                'message': 'Corpus listo.' if ready else 'El corpus aún se está generando, está incompleto o es incompatible.'}

    def require_ready(self):
        status = self.status()
        if not status['ready']:
            raise IndexNotReady(status['message'])

    def retrieve(self, query, top_k, source, intent="concept", candidate_limit=None):
        with self.lock:
            self.require_ready()
            db = client(self.db_path)
            names = list(BASE_COLLECTIONS)
            # Los apuntes listos participan en la búsqueda junto a las dos fuentes principales.
            names.extend(c.name for c in db.list_collections()
                         if c.name.startswith('notes_') and (c.metadata or {}).get('status') == 'ready')
            collections = [open_collection(db, name) for name in names]
            return hybrid_search(collections, embedder().query(query), query, top_k, source, intent, self.catalog, candidate_limit=candidate_limit)

    def ingest_notes(self, documents):
        """Indexa apuntes en colecciones separadas, sin modificar Codeforces ni CP-Algorithms."""
        with self.lock:
            self.require_ready()
            db = client(self.db_path)
            model = embedder()
            total, skipped = 0, 0
            for doc in documents:
                # El nombre, contenido y política de fragmentación identifican una carga repetida.
                digest = hashlib.sha256((CHUNKING_VERSION + '\0' + doc.name + '\0' + doc.text).encode()).hexdigest()
                name = 'notes_' + digest[:24]
                if name in {c.name for c in db.list_collections()}:
                    existing = db.get_collection(name, embedding_function=None)
                    if (existing.metadata or {}).get('status') == 'ready':
                        total += open_collection(db, name).count()
                        skipped += 1
                        continue
                    # Solo reemplazamos una carga incompleta que corresponde exactamente al mismo contenido.
                    if (existing.metadata or {}).get('document_sha256') != digest:
                        raise ValueError('Conflicto de identificador de documento.')
                    db.delete_collection(name)
                chunks = chunk_text(doc.text, model.tokenizer, DEFAULT_CHUNK_TOKENS, DEFAULT_OVERLAP_TOKENS)
                meta = {**CONFIG, 'source': 'notes', 'chunks': len(chunks), 'status': 'building',
                        'document_sha256': digest, 'chunking_version': CHUNKING_VERSION,
                        'chunk_max_tokens': DEFAULT_CHUNK_TOKENS, 'overlap_tokens': DEFAULT_OVERLAP_TOKENS}
                col = db.create_collection(name, embedding_function=None, metadata=meta,
                                           configuration={'hnsw': {'space': 'cosine'}})
                for start in range(0, len(chunks), 16):
                    batch = chunks[start:start + 16]
                    docs = [{'id': f'{digest}:{start+i}', 'article_id': digest, 'text': chunk.text,
                             'metadata': {'title': doc.name, 'source': 'notes', 'chunk_index': start+i,
                                          'chunk_start': chunk.start, 'chunk_end': chunk.end,
                                          'overlap_tokens_actual': chunk.overlap_tokens}}
                            for i, chunk in enumerate(batch)]
                    col.add(ids=[d['id'] for d in docs], documents=[d['text'] for d in docs],
                            metadatas=[stored_metadata(d, 'notes') for d in docs],
                            embeddings=model.documents([d['text'] for d in docs]))
                # Marcamos como lista únicamente después de guardar todos sus fragmentos.
                col.modify(metadata={**meta, 'status': 'ready'})
                total += col.count()
            return {'documents': len(documents), 'chunks': total, 'already_indexed': skipped}
