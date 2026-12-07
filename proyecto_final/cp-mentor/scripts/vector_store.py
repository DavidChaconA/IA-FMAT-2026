"""Guarda vectores BGE en Chroma y comprueba la compatibilidad de las colecciones."""
import json
from datetime import datetime, timezone
from pathlib import Path

from local_embeddings import DIMENSIONS, MAX_TOKENS, MODEL, QUERY_PREFIX, ROOT, normalize

DB_PATH = ROOT / 'data/chroma'
# Guardamos estas propiedades para impedir mezclar modelos o dimensiones incompatibles.
CONFIG = {'schema_version': 1, 'provider': 'fastembed', 'model': MODEL,
          'dimensions': DIMENSIONS, 'max_tokens': MAX_TOKENS, 'normalized': True,
          'distance': 'cosine', 'query_prefix': QUERY_PREFIX, 'document_prefix': ''}


def client(path=DB_PATH):
    import chromadb
    from chromadb.config import Settings
    return chromadb.PersistentClient(path=str(Path(path).resolve()),
                                   settings=Settings(anonymized_telemetry=False))


def open_collection(db, name):
    collection = db.get_collection(name, embedding_function=None)
    meta = collection.metadata or {}
    if any(meta.get(k) != v for k, v in CONFIG.items()):
        raise ValueError(f'{name}: incompatible embedding configuration; rebuild in a new collection.')
    # Una colección solo es utilizable si su configuración y conteo coinciden con lo esperado.
    if collection.configuration.get('hnsw', {}).get('space') != 'cosine':
        raise ValueError(f'{name}: expected cosine distance.')
    if meta.get('status') != 'ready' or meta.get('chunks') != collection.count():
        raise ValueError(f'{name}: incomplete collection; rebuild in a new collection.')
    return collection


def stored_metadata(doc, source):
    original = doc.get('metadata', {})
    metadata = {k: v for k, v in original.items() if isinstance(v, (str, int, float, bool))}
    # Conservamos los datos completos en JSON y exponemos campos simples para filtrar.
    metadata.update(source=source, parent_id=doc.get('article_id') or doc.get('problem_id') or doc['id'],
                    metadata_json=json.dumps(original, ensure_ascii=False))
    if 'chunk_index' in doc:
        metadata['chunk_index'] = doc['chunk_index']
    return metadata


def ingest(db, name, documents, source, embedder, batch_size=32, extra=None):
    if source not in ('codeforces', 'cp-algorithms') or not 1 <= batch_size <= 512 or not documents:
        raise ValueError('Nonempty documents, valid source and batch size of 1..512 required.')
    if len({d['id'] for d in documents}) != len(documents):
        raise ValueError('Duplicate document IDs.')
    metadata = {**(extra or {}), **CONFIG, 'source': source, 'status': 'building',
                'chunks': len(documents), 'created_at': datetime.now(timezone.utc).isoformat()}
    # Crear una colección con un nombre existente falla: no sobrescribimos datos en silencio.
    collection = db.create_collection(name, embedding_function=None, metadata=metadata,
                                      configuration={'hnsw': {'space': 'cosine'}})
    total = len(documents)
    for start in range(0, total, batch_size):
        batch = documents[start:start + batch_size]
        vectors = normalize(embedder.documents([d['text'] for d in batch], batch_size=len(batch)), len(batch))
        collection.add(ids=[d['id'] for d in batch], documents=[d['text'] for d in batch],
                       embeddings=vectors, metadatas=[stored_metadata(d, source) for d in batch])
        done = start + len(batch)
        if total > batch_size and (done == total or (start // batch_size + 1) % 10 == 0):
            print(f'  [{name}] {done}/{total} chunks embedded', flush=True)
    if collection.count() != total:
        raise ValueError('Incomplete ingestion.')
    collection.modify(metadata={**metadata, 'status': 'ready'})
    return collection


def search(collections, query_vector, top_k=5, source='all', group=True):
    if top_k < 1 or source not in ('all', 'codeforces', 'cp-algorithms'):
        raise ValueError('Invalid top-k or source.')
    vector = normalize([query_vector], 1)[0]
    candidates = []
    for collection in collections:
        kind = collection.metadata['source']
        if source != 'all' and kind != source:
            continue
        total = collection.count()
        if not total:
            continue
        n = min(total, max(top_k, top_k * 4 if group else top_k))
        while True:
            result = collection.query(query_embeddings=[vector], n_results=n,
                                      include=['documents', 'metadatas', 'distances'])
            rows = []
            for ident, text, meta, distance in zip(result['ids'][0], result['documents'][0],
                                                  result['metadatas'][0], result['distances'][0]):
                original = json.loads(meta['metadata_json'])
                rows.append({'id': ident, 'parent_id': meta['parent_id'], 'source': kind,
                             'score': 1.0 - distance, 'distance': distance,
                             'title': original.get('title'), 'url': original.get('url') or original.get('problem_url'),
                             'text': text, 'metadata': original, 'collection': collection.name})
            if not group or len({r['parent_id'] for r in rows}) >= top_k or n >= total:
                candidates.extend(rows)
                break
            n = min(total, n * 2)
    candidates.sort(key=lambda r: (-r['score'], r['source'], r['id']))
    output, seen = [], set()
    for row in candidates:
        key = (row['source'], row['parent_id'] if group else row['id'])
        if key not in seen:
            seen.add(key)
            output.append(row)
        if len(output) == top_k:
            break
    return output
