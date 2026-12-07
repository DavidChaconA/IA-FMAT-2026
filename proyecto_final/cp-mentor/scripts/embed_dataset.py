#!/usr/bin/env python3
"""Indexa el dataset guardado de Codeforces en Chroma usando BGE local."""
import argparse
from pathlib import Path

from chunking import CHUNKING_VERSION, DEFAULT_OVERLAP_TOKENS, chunk_text, split_text

ROOT = Path(__file__).resolve().parents[1]


def row_text(row):
    """Prepara el texto para buscar; conserva identificadores y dificultad como metadatos."""
    parts = []
    for field, label in [('title', 'Title'), ('description', 'Problem'),
                         ('editorial', 'Editorial')]:
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            parts.append(f'{label}: {value.strip()}')
    tags = row.get('tags') or []
    if tags:
        parts.append('Tags: ' + ', '.join(tags))
    return '\n\n'.join(parts)


def prepare_documents(rows, budget_measure, max_units, overlap_tokens=DEFAULT_OVERLAP_TOKENS):
    documents, seen = [], set()
    for row in rows:
        pid = row.get('id')
        if not isinstance(pid, str) or not pid.strip():
            raise ValueError('Every problem needs a nonempty string id.')
        if pid in seen:
            raise ValueError(f'Duplicate problem id: {pid}')
        seen.add(pid)
        text = row_text(row)
        if not text:
            raise ValueError(f'Problem {pid} has no text.')
        metadata = {key: row.get(key) for key in ['id', 'contest_id', 'index', 'title', 'tags', 'rating']}
        metadata['source'] = 'codeforces'
        contest, index = row.get('contest_id'), row.get('index')
        if contest is not None and index is not None:
            route = 'gym' if str(contest).isdigit() and int(contest) >= 100000 else 'contest'
            metadata['problem_url'] = f'https://codeforces.com/{route}/{contest}/problem/{index}'
        metadata['contains_editorial'] = bool((row.get('editorial') or '').strip())
        # Cada fragmento conserva su problema de origen y las posiciones del corte.
        for number, chunk in enumerate(chunk_text(text, budget_measure, max_units, overlap_tokens)):
            documents.append({'id': f'{pid}:chunk:{number}', 'problem_id': pid,
                              'chunk_index': number, 'text': chunk.text, 'metadata': {**metadata, 'chunk_start': chunk.start,
                                  'chunk_end': chunk.end, 'overlap_tokens_actual': chunk.overlap_tokens}})
    return documents


def main():
    from local_embeddings import DEFAULT_CHUNK_TOKENS, LocalEmbedder, MAX_TOKENS
    from vector_store import DB_PATH, client, ingest
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset_codeforces_with_editorial')
    parser.add_argument('--db', type=Path, default=DB_PATH)
    parser.add_argument('--collection', default='codeforces')
    parser.add_argument('--batch-size', type=int, default=32)
    parser.add_argument('--max-tokens', type=int, default=DEFAULT_CHUNK_TOKENS)
    parser.add_argument('--overlap-tokens', type=int, default=DEFAULT_OVERLAP_TOKENS)
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 512 or not 64 <= args.max_tokens <= MAX_TOKENS or (args.limit is not None and args.limit < 1):
        parser.error(f'batch-size must be 1..512 and limit positive; max-tokens must be 64..{MAX_TOKENS}.')
    if not 0 <= args.overlap_tokens < args.max_tokens:
        parser.error('overlap-tokens must be >= 0 and less than max-tokens.')
    try:
        from datasets import Dataset, load_from_disk
        embedder = LocalEmbedder()
        dataset = load_from_disk(str(args.dataset))
        if not isinstance(dataset, Dataset):
            raise ValueError('--dataset must point to a saved Dataset.')
        required = {'id', 'title', 'description', 'editorial', 'tags', 'rating'}
        if not required.issubset(dataset.column_names):
            raise ValueError(f'Missing columns: {sorted(required - set(dataset.column_names))}')
        if args.limit:
            dataset = dataset.select(range(min(args.limit, len(dataset))))
        print(f'Fragmentando {len(dataset)} problemas: hasta {args.max_tokens} tokens y '
              f'{args.overlap_tokens} de solapamiento...', flush=True)
        documents = prepare_documents(dataset, embedder.tokenizer, args.max_tokens, args.overlap_tokens)
        collection = ingest(client(args.db), args.collection, documents, 'codeforces', embedder,
                            args.batch_size, {'dataset_fingerprint': dataset._fingerprint,
                                              'rows': len(dataset), 'chunk_max_tokens': args.max_tokens,
                                              'overlap_tokens': args.overlap_tokens, 'chunking_version': CHUNKING_VERSION})
    except Exception as exc:
        parser.exit(1, f'Error: {exc}\n')
    print(f'Saved {collection.count()} chunks from {len(dataset)} problems in {args.db} / {args.collection}')


if __name__ == '__main__':
    main()
