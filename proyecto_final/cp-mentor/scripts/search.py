#!/usr/bin/env python3
"""Busca en las colecciones persistentes de Chroma mediante vectores BGE locales."""
import argparse
import json
from pathlib import Path

from local_embeddings import LocalEmbedder
from vector_store import DB_PATH, client, open_collection, search


# Esta utilidad prueba la búsqueda vectorial sin llamar al LLM ni al pipeline del chat.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('query')
    parser.add_argument('--db', type=Path, default=DB_PATH)
    parser.add_argument('--collections', nargs='+', default=['codeforces', 'cp_algorithms'])
    parser.add_argument('--top-k', type=int, default=5)
    parser.add_argument('--source', choices=['all', 'codeforces', 'cp-algorithms'], default='all')
    parser.add_argument('--chunks', action='store_true', help='Allow multiple chunks per article/problem')
    parser.add_argument('--json', action='store_true', help='Return full result text as JSON')
    args = parser.parse_args()
    if not args.query.strip() or args.top_k < 1:
        parser.error('Nonempty query and positive top-k required')
    try:
        if not args.db.is_dir():
            raise ValueError('Chroma database does not exist; ingest documents first.')
        db = client(args.db)
        collections = [open_collection(db, name) for name in dict.fromkeys(args.collections)]
        vector = LocalEmbedder().query(args.query.strip())
        results = search(collections, vector, args.top_k, args.source, not args.chunks)
    except Exception as exc:
        parser.exit(1, f'Error: {exc}\n')
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        if not results:
            print('No results for the selected source.')
        for number, result in enumerate(results, 1):
            print(f'{number}. [{result["source"]}] {result["title"] or result["id"]} | cosine={result["score"]:.4f}')
            print(result['url'] or result['id'])
            print(result['text'][:1000] + ('\n[Preview shortened; use --json for full text]' if len(result['text']) > 1000 else ''))
            print()


if __name__ == '__main__':
    main()
