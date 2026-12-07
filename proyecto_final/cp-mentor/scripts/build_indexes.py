#!/usr/bin/env python3
"""Genera las colecciones Codeforces y CP-Algorithms con un solo comando."""
import argparse
from pathlib import Path
import shlex
import subprocess
import sys

from local_embeddings import DEFAULT_CHUNK_TOKENS, LocalEmbedder, MAX_TOKENS, ROOT
from chunking import DEFAULT_OVERLAP_TOKENS
from vector_store import DB_PATH, client, open_collection


def run(args):
    db_path = args.db.resolve()
    output = (args.output or db_path.with_name(db_path.name + '-cp-algorithms-source')).resolve()
    if output.exists():
        raise ValueError(f'La carpeta {output} ya existe. Usa otro --output o --db.')
    if not args.dataset.is_dir():
        raise ValueError(f'No existe el dataset: {args.dataset}')
    if args.source_dir and not args.source_dir.is_dir():
        raise ValueError(f'No existe el checkout: {args.source_dir}')
    if db_path.exists():
        existing = {c.name for c in client(db_path).list_collections()}
        if existing.intersection({'codeforces', 'cp_algorithms'}):
            raise ValueError('El destino ya contiene una de las colecciones. Usa otro --db; no se sobrescribe.')
    # Comprobamos que el modelo local esté disponible antes de lanzar los indexadores.
    LocalEmbedder()
    common = ['--db', str(db_path), '--batch-size', str(args.batch_size),
              '--max-tokens', str(args.max_tokens), '--overlap-tokens', str(args.overlap_tokens)]
    dataset = [sys.executable, str(ROOT / 'scripts/embed_dataset.py'),
               '--dataset', str(args.dataset.resolve()), *common]
    articles = [sys.executable, str(ROOT / 'scripts/embed_cp_algorithms.py'),
                '--output', str(output), '--source-ref', args.source_ref, *common]
    if args.limit_dataset is not None:
        dataset += ['--limit', str(args.limit_dataset)]
    if args.limit_articles is not None:
        articles += ['--limit', str(args.limit_articles)]
    if args.source_dir:
        articles += ['--source-dir', str(args.source_dir.resolve())]
    # Ejecutamos las dos fuentes en orden y detenemos el proceso si alguna falla.
    for number, (label, command) in enumerate([('Codeforces', dataset), ('CP-Algorithms', articles)], 1):
        print(f'[{number}/2] Indexando {label}...', flush=True)
        try:
            subprocess.run(command, check=True)
        except subprocess.CalledProcessError:
            raise RuntimeError(
                f'Falló {label}. Se detuvo la ejecución; no se borraron datos. '
                'Puede haber colecciones completas o parciales. '
                'Consulta la sección de indexación del README.md antes de volver a ejecutar.') from None
    db = client(db_path)
    for name in ('codeforces', 'cp_algorithms'):
        collection = open_collection(db, name)
        print(f'{name}: {collection.count()} fragmentos, lista.')
    print(f'Base Chroma: {db_path}\nFuentes y licencia: {output}')
    print('Buscar: ' + shlex.join([sys.executable, str(ROOT / 'scripts/search.py'),
                                  'range sum queries', '--db', str(db_path)]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DB_PATH)
    parser.add_argument('--output', type=Path, help='Archivos de CP-Algorithms; por defecto <db>-cp-algorithms-source')
    parser.add_argument('--dataset', type=Path, default=ROOT / 'dataset_codeforces_with_editorial')
    parser.add_argument('--limit-dataset', type=int, help='Limitar problemas; por defecto todos')
    parser.add_argument('--limit-articles', type=int, help='Limitar artículos; por defecto todos')
    parser.add_argument('--source-dir', type=Path, help='Checkout limpio de CP-Algorithms; omitir descarga')
    parser.add_argument('--source-ref', default='main')
    parser.add_argument('--batch-size', type=int, default=32)
    parser.add_argument('--max-tokens', type=int, default=DEFAULT_CHUNK_TOKENS)
    parser.add_argument('--overlap-tokens', type=int, default=DEFAULT_OVERLAP_TOKENS,
                        help='Solapamiento máximo entre fragmentos en tokens (por defecto 60)')
    args = parser.parse_args()
    if not 0 <= args.overlap_tokens < args.max_tokens:
        parser.error('overlap-tokens debe ser >= 0 y menor que max-tokens.')
    if not 1 <= args.batch_size <= 512 or not 64 <= args.max_tokens <= MAX_TOKENS:
        parser.error(f'batch-size debe ser 1..512 y max-tokens 64..{MAX_TOKENS}.')
    if any(n is not None and n < 1 for n in (args.limit_dataset, args.limit_articles)):
        parser.error('Los límites deben ser positivos.')
    try:
        run(args)
    except Exception as exc:
        parser.exit(1, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
