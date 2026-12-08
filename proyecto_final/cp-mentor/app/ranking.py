"""Selección híbrida sobre los vectores existentes de Chroma, sin regenerar el índice."""
import json
import re
from collections import Counter

import numpy as np

STOP = set('a an the and or of to in on for with is are how what why does do its it can use using '
           'algorithm algorithms implementation implement explain explanation complexity time space '
           'problem codeforces approach tutorial hint hints introduction'.split())


def terms(text):
    words = re.findall(r'[a-z0-9]+', text.lower())
    return {w[:-1] if len(w) > 4 and w.endswith('s') else w for w in words if w not in STOP}


def problem_ids(text):
    # Reconoce 1268/C, 1268C, 1268 C y enlaces con /contest/1268/problem/C.
    text = re.sub(r'(\d+)/problem/', r'\1/', text, flags=re.I)
    matches = re.findall(r'\b(\d{1,7})\s*/\s*([a-z]\d?)\b', text, flags=re.I)
    matches += re.findall(r'\b(\d{3,7})[ -]?([a-z]\d?)\b', text, flags=re.I)
    matches += re.findall(r'\bCodeforces\s+(\d{1,7})[ -]?([a-z]\d?)\b', text, flags=re.I)
    return {f'{number}/{letter.upper()}' for number, letter in matches}


def chunk_order(ident):
    numbers = re.findall(r':(?:section|chunk):(\d+)', ident)
    return tuple(int(n) for n in numbers) or (0,)


class CandidateCatalog:
    """Mantiene metadatos en memoria y los actualiza si cambia la identidad o tamaño de las colecciones."""
    def __init__(self):
        self.signature = None
        self.records = []

    def load(self, collections):
        signature = tuple((c.name, str(c.id), c.count()) for c in collections)
        if signature != self.signature:
            records = []
            for col in collections:
                for offset in range(0, col.count(), 500):
                    page = col.get(limit=500, offset=offset, include=['metadatas'])
                    for ident, meta in zip(page['ids'], page['metadatas']):
                        records.append({'id': ident, 'collection': col.name, 'source': col.metadata['source'],
                                        'parent_id': meta['parent_id'], 'title': meta.get('title', ''),
                                        'section': meta.get('section', ''),
                                        'title_terms': terms(meta.get('title', '')),
                                        'section_terms': terms(meta.get('section', ''))})
            self.records, self.signature = records, signature
        return self.records


def hybrid_search(collections, vector, query, top_k, source, intent, catalog, candidate_limit=None):
    collections = [c for c in collections if source == 'all' or c.metadata['source'] == source]
    if not collections:
        return []
    records = catalog.load(collections)
    qterms = terms(query)
    exact_ids = problem_ids(query)
    exact = [r for r in records if r['source'] == 'codeforces' and r['parent_id'].upper() in exact_ids]
    if exact_ids:
        # Si se pide un problema por ID, no debemos sustituirlo por otro parecido.
        if not exact:
            return []
        records = exact
    by_collection = {c.name: c for c in collections}
    by_key = {(r['collection'], r['id']): r for r in records}

    def lexical(r):
        title = len(qterms & r['title_terms']) / max(1, len(r['title_terms']))
        section = len(qterms & r['section_terms']) / max(1, len(r['section_terms']))
        # Una sola palabra común no debe dominar el ordenamiento por similitud.
        title *= min(1, len(qterms & r['title_terms']) / 2)
        return title, section

    candidates = {}
    # Con top_k=5 pedimos 30 vecinos por colección; con valores mayores ampliamos el grupo.
    limit = max(30, top_k * 6)
    if not exact_ids:
        for col in collections:
            if not col.count():
                continue
            result = col.query(query_embeddings=[vector], n_results=min(limit, col.count()),
                               include=['documents', 'metadatas', 'distances'])
            for ident, text, meta, distance in zip(result['ids'][0], result['documents'][0],
                                                  result['metadatas'][0], result['distances'][0]):
                candidates[(col.name, ident)] = (text, meta, 1.0 - distance)

    # Añadimos coincidencias de encabezados que pudieron quedar fuera de la búsqueda vectorial.
    ranked_headers = sorted(records, key=lambda r: (-(2 * lexical(r)[0] + lexical(r)[1]),
                                                  chunk_order(r['id']), r['id']))
    extra = records if exact_ids else [r for r in ranked_headers if any(lexical(r))][:40]
    keys = {(r['collection'], r['id']) for r in extra}
    # Incluimos el inicio de los artículos coincidentes para recuperar también la definición.
    # Los fragmentos añadidos reciben una puntuación vectorial, igual que los demás.
    parents = {(r['collection'], r['parent_id']) for r in extra if r['source'] == 'cp-algorithms'}
    for parent in parents:
        siblings = [r for r in records if (r['collection'], r['parent_id']) == parent]
        if siblings:
            first = min(siblings, key=lambda r: chunk_order(r['id']))
            keys.add((first['collection'], first['id']))
    for name in by_collection:
        missing = [ident for col, ident in keys if col == name and (col, ident) not in candidates]
        for start in range(0, len(missing), 500):
            page = by_collection[name].get(ids=missing[start:start+500],
                                          include=['documents', 'metadatas', 'embeddings'])
            for ident, text, meta, embedding in zip(page['ids'], page['documents'], page['metadatas'], page['embeddings']):
                score = float(np.dot(embedding, vector))
                candidates[(name, ident)] = (text, meta, score)

    ranked = []
    for (name, ident), (text, meta, cosine) in candidates.items():
        rec = by_key[(name, ident)]
        title, section = lexical(rec)
        # Los apuntes cuyo nombre coincide con la consulta no deben perderse entre editoriales.
        note_match = rec['source'] == 'notes' and bool(qterms & rec['title_terms'])
        # Pesos manuales: favorecen títulos y secciones, pero no representan probabilidades.
        bonus = 0.16 * title + 0.09 * section + (0.18 if note_match else 0)
        if intent == 'concept' and rec['source'] == 'cp-algorithms':
            bonus += 0.10
            if chunk_order(ident) == (0, 0):
                bonus += 0.04
        # Restamos prioridad a listas de ejercicios; esta regla también afecta peticiones de práctica.
        if re.search(r'practice|related problems|problems$', rec['section'], re.I):
            bonus -= 0.10
        original = json.loads(meta['metadata_json'])
        ranked.append({'id': ident, 'parent_id': meta['parent_id'], 'source': rec['source'],
                       'score': cosine, 'ranking_score': cosine + bonus,
                       'title': original.get('title'), 'url': original.get('url') or original.get('problem_url'),
                       'text': text, 'metadata': original, 'collection': name})
    ranked.sort(key=lambda r: (-r['ranking_score'], chunk_order(r['id']), r['id']))
    # El chat recibe este grupo amplio para que el LLM seleccione la evidencia final.
    if candidate_limit is not None:
        return ranked[:candidate_limit]
    # Sin selección por LLM, limitamos cuánto aporta un mismo documento para dar variedad.
    selected, per_parent = [], Counter()
    for row in ranked:
        key = (row['source'], row['parent_id'])
        cap = top_k if exact_ids else (3 if row['source'] == 'cp-algorithms' else 2)
        if per_parent[key] >= cap:
            continue
        selected.append(row)
        per_parent[key] += 1
        if len(selected) >= top_k:
            break
    return selected
