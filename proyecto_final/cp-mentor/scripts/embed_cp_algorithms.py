#!/usr/bin/env python3
"""Indexa los artículos oficiales de CP-Algorithms en Chroma con embeddings BGE locales."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from embed_dataset import ROOT
from chunking import CHUNKING_VERSION, DEFAULT_OVERLAP_TOKENS, chunk_text

REPO = 'https://github.com/cp-algorithms/cp-algorithms.git'


def sections(markdown):
    """Quita la cabecera YAML y separa secciones sin confundir código con encabezados."""
    text = markdown.replace('\r\n', '\n')
    if text.startswith('---\n'):
        match = re.search(r'^---\s*$', text[4:], re.MULTILINE)
        if not match:
            raise ValueError('Unclosed YAML front matter')
        text = text[4 + match.end():].lstrip('\n')
    title, heading, buffer, fence = None, 'Introduction', [], None
    output = []
    for line in text.splitlines(keepends=True):
        marker = re.match(r'^\s{0,3}(`{3,}|~{3,})', line)
        if marker:
            mark = marker.group(1)
            if fence is None:
                fence = (mark[0], len(mark))
            elif mark[0] == fence[0] and len(mark) >= fence[1] and not line[marker.end():].strip():
                fence = None
        match = re.match(r'^(#{1,6})\s+(.+?)\s*$', line) if fence is None else None
        if match:
            if ''.join(buffer).strip():
                output.append((heading, ''.join(buffer).strip()))
            label = re.sub(r'\s*\{[^}]*\}\s*$', '', match.group(2)).strip()
            if len(match.group(1)) == 1 and title is None:
                title = label
            heading, buffer = label, []
        else:
            buffer.append(line)
    if ''.join(buffer).strip():
        output.append((heading, ''.join(buffer).strip()))
    return title, output


# Recorre artículos y añade título, sección y procedencia a cada fragmento.
def prepare_articles(repo, budget_measure, max_units, revision, limit=None, overlap_tokens=DEFAULT_OVERLAP_TOKENS):
    documents, articles = [], []
    src = repo / 'src'
    # Los artículos están en carpetas temáticas; omitimos las páginas de navegación de la raíz.
    paths = [p for p in sorted(src.rglob('*.md'))
             if len(p.relative_to(src).parts) > 1 and not p.is_symlink()]
    for path in paths:
        relative = path.relative_to(src).as_posix()
        title, parts = sections(path.read_text(encoding='utf-8'))
        if not title or not parts:
            continue
        aid = 'cp-algorithms:' + relative
        url = 'https://cp-algorithms.com/' + relative[:-3] + '.html'
        article = {'id': aid, 'title': title, 'url': url, 'path': relative,
                   'revision': revision, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        articles.append(article)
        for section_number, (heading, body) in enumerate(parts):
            prefix = f'Title: {title}\nSection: {heading}\n\n'
            chunks = chunk_text(body, budget_measure, max_units, overlap_tokens, prefix=prefix)
            for number, chunk in enumerate(chunks):
                text = chunk.text
                documents.append({'id': f'{aid}:section:{section_number}:chunk:{number}',
                                  'article_id': aid, 'text': text,
                                  'metadata': {**article, 'source': 'cp-algorithms',
                                               'section': heading, 'chunk_start': chunk.start, 'chunk_end': chunk.end,
                                               'overlap_tokens_actual': chunk.overlap_tokens, 'license': 'CC-BY-SA-4.0',
                                               'attribution': 'CP-Algorithms contributors',
                                               'source_url': f'https://github.com/cp-algorithms/cp-algorithms/blob/{revision}/src/{relative}'}})
        if limit is not None and len(articles) >= limit:
            break
    if not documents:
        raise ValueError('No algorithm articles found under src/<topic>/*.md')
    return documents, articles


def build_index(repo, output, db, collection_name, embedder, max_tokens, batch_size, limit, source_revision, overlap_tokens=DEFAULT_OVERLAP_TOKENS):
    from vector_store import CONFIG, ingest
    print(f'Fragmentando artículos: hasta {max_tokens} tokens y {overlap_tokens} de solapamiento...', flush=True)
    docs, articles = prepare_articles(repo, embedder.tokenizer, max_tokens, source_revision, limit, overlap_tokens)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.cp-index-') as temp:
        out = Path(temp) / 'result'
        out.mkdir()
        for name, rows in [('documents.jsonl', docs), ('articles.jsonl', articles)]:
            (out / name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
        shutil.copyfile(repo / 'LICENSE', out / 'SOURCE_LICENSE.txt')
        (out / 'ATTRIBUTION.md').write_text(
            '# CP-Algorithms corpus\n\nSource: https://github.com/cp-algorithms/cp-algorithms\n'
            'Authors: CP-Algorithms contributors. License: CC-BY-SA-4.0.\n'
            f'Source commit: {source_revision}\n\n'
            'Changes: removed YAML metadata; split Markdown into sections and token-budget chunks; '
            f'added title/section labels and up to {overlap_tokens} tokens of overlap within sections. '
            'Formulas and code retained as text.\n'
            'The extracted/adapted article text retains CC-BY-SA-4.0; see SOURCE_LICENSE.txt.\n', encoding='utf-8')
        manifest = {**CONFIG, 'source': 'cp-algorithms', 'source_revision': source_revision,
                    'articles': len(articles), 'chunks': len(docs),
                    'collection': collection_name, 'chunk_max_tokens': max_tokens,
                    'overlap_tokens': overlap_tokens, 'chunking_version': CHUNKING_VERSION,
                    'documents_sha256': hashlib.sha256((out / 'documents.jsonl').read_bytes()).hexdigest(),
                    'created_at': datetime.now(timezone.utc).isoformat()}
        (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        if output.exists():
            raise ValueError('Output already exists; choose another --output')
        # Conservamos fuentes y licencia aunque falle después la generación de embeddings.
        out.rename(output)
    collection = ingest(db, collection_name, docs, 'cp-algorithms', embedder, batch_size,
                        {'source_revision': source_revision, 'articles': len(articles),
                         'chunk_max_tokens': max_tokens, 'overlap_tokens': overlap_tokens,
                         'chunking_version': CHUNKING_VERSION, 'artifacts': str(output.resolve())})
    print(f'Saved {collection.count()} chunks from {len(articles)} articles in {collection_name}')


def main():
    from local_embeddings import DEFAULT_CHUNK_TOKENS, LocalEmbedder, MAX_TOKENS
    from vector_store import DB_PATH, client
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'data/cp-algorithms-source')
    parser.add_argument('--db', type=Path, default=DB_PATH)
    parser.add_argument('--collection', default='cp_algorithms')
    parser.add_argument('--source-dir', type=Path, help='Existing clean checkout; skip download')
    parser.add_argument('--source-ref', default='main', help='Official Git branch, tag or commit to fetch')
    parser.add_argument('--max-tokens', type=int, default=DEFAULT_CHUNK_TOKENS)
    parser.add_argument('--overlap-tokens', type=int, default=DEFAULT_OVERLAP_TOKENS)
    parser.add_argument('--batch-size', type=int, default=32)
    parser.add_argument('--limit', type=int, help='Limit articles for a small trial')
    args = parser.parse_args()
    if not 0 <= args.overlap_tokens < args.max_tokens:
        parser.error('overlap-tokens must be >= 0 and less than max-tokens.')
    if args.output.exists():
        parser.error('Output exists; choose a new --output')
    if not 64 <= args.max_tokens <= MAX_TOKENS or not 1 <= args.batch_size <= 512 or (args.limit is not None and args.limit < 1):
        parser.error(f'max-tokens must be 64..{MAX_TOKENS}; batch-size must be 1..512 and limit positive')
    embedder = LocalEmbedder()
    db = client(args.db)
    # Solo descargamos contenido; no ejecutamos scripts ni ejemplos del repositorio externo.
    with tempfile.TemporaryDirectory(prefix='cp-algorithms-') as temp:
        repo = args.source_dir.resolve() if args.source_dir else Path(temp) / 'source'
        if args.source_dir is None:
            subprocess.run(['git', 'init', '--quiet', str(repo)], check=True)
            subprocess.run(['git', '-C', str(repo), 'fetch', '--depth=1', REPO, args.source_ref], check=True)
            subprocess.run(['git', '-C', str(repo), 'checkout', '--quiet', '--detach', 'FETCH_HEAD'], check=True)
        source_revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip()
        dirty = subprocess.check_output(['git', '-C', str(repo), 'status', '--porcelain', '--', 'src', 'LICENSE'], text=True)
        if dirty:
            parser.error('Source checkout has local changes; use a clean checkout for reproducibility')
        if not (repo / 'src').is_dir() or not (repo / 'LICENSE').is_file():
            parser.error('Source must contain src/ and LICENSE')
        build_index(repo, args.output, db, args.collection, embedder, args.max_tokens,
                    args.batch_size, args.limit, source_revision, args.overlap_tokens)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        raise SystemExit(f'Error: {exc}') from None
