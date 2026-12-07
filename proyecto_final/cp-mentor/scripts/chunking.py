"""Fragmentación por tokens con solapamiento, conservando el texto y sus posiciones."""
from dataclasses import dataclass
import re

DEFAULT_OVERLAP_TOKENS = 60
CHUNKING_VERSION = 'overlap-v1'


@dataclass(frozen=True)
class TextChunk:
    text: str
    start: int
    end: int
    overlap_tokens: int


def _fences(text):
    blocks, opened, position = [], None, 0
    for line in text.splitlines(keepends=True):
        match = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)', line)
        if match:
            marker, rest = match.groups()
            if opened is None:
                opened = (position, marker[0], len(marker))
            elif marker[0] == opened[1] and len(marker) >= opened[2] and not rest.strip():
                blocks.append((opened[0], position + len(line)))
                opened = None
        position += len(line)
    if opened:
        blocks.append((opened[0], len(text)))
    return blocks


def chunk_text(text, tokenizer, max_tokens, overlap_tokens=DEFAULT_OVERLAP_TOKENS, prefix=''):
    """El solapamiento máximo cuenta contenido, sin prefijos ni tokens especiales.

    Comprobamos cada fragmento completo con el tokenizador real. Preferimos cortar
    por párrafos, líneas y palabras. Conservamos bloques de código si caben;
    los demasiado largos sí pueden partirse. Las posiciones permiten comprobar
    la cobertura y el solapamiento sin reconstruir texto desde los tokens.
    """
    if max_tokens < 1 or not 0 <= overlap_tokens < max_tokens:
        raise ValueError('Require 0 <= overlap_tokens < max_tokens.')
    if not text or not text.strip():
        return []

    def count(value, special=True):
        return len(tokenizer.encode(value, add_special_tokens=special))

    if count(prefix) + overlap_tokens >= max_tokens:
        raise ValueError('Prefix and overlap leave no room for new text; reduce overlap or increase max-tokens.')
    blocks = _fences(text)
    fitting_blocks = [(a, z) for a, z in blocks if count(prefix + text[a:z]) <= max_tokens]
    paragraphs = [m.end() for m in re.finditer(r'\n[ \t]*\n', text)]
    lines = [m.end() for m in re.finditer(r'\n', text)]
    words = [m.end() for m in re.finditer(r'\s+', text)]
    chunks, start, previous_end = [], 0, 0
    while start < len(text):
        # Buscamos un corte que quepa. El número de tokens no siempre crece de forma monótona;
        # la búsqueda binaria propone un límite y después validamos el tamaño exacto.
        low, high, end = start + 1, len(text), start
        while low <= high:
            mid = (low + high) // 2
            if count(prefix + text[start:mid]) <= max_tokens:
                end, low = mid, mid + 1
            else:
                high = mid - 1
        if end <= previous_end:
            # Si el solapamiento impide avanzar, lo retiramos en este corte.
            # Nunca descartamos texto que todavía no haya sido cubierto.
            if start < previous_end:
                start = previous_end
                continue
            raise ValueError('Chunk budget too small for the next character.')
        if end < len(text):
            for left, right in fitting_blocks:
                if left < end < right and left > max(start, previous_end):
                    end = left
                    break
            lower = max(previous_end + 1, start + (end - start) // 2)
            for boundaries in (paragraphs, lines, words):
                options = [b for b in boundaries if lower <= b <= end
                           and not any(a < b < z for a, z in fitting_blocks)]
                if options:
                    fitting = next((b for b in reversed(options)
                                    if count(prefix + text[start:b]) <= max_tokens), None)
                    if fitting is not None:
                        end = fitting
                        break
        content = text[start:end]
        if count(prefix + content) > max_tokens:
            raise ValueError('Chunk exceeds token budget.')
        if content.strip():
            overlap = count(text[start:previous_end], False) if start < previous_end else 0
            chunks.append(TextChunk(prefix + content, start, end, overlap))
        chunk_start = start
        previous_end = end
        if end == len(text):
            break
        start = end
        if overlap_tokens:
            low, high = chunk_start + 1, end
            while low <= high:
                mid = (low + high) // 2
                if count(text[mid:end], False) <= overlap_tokens:
                    start, high = mid, mid - 1
                else:
                    low = mid + 1
            # Preferimos empezar en un límite de palabra sin aumentar el solapamiento.
            boundary = next((b for b in words if start <= b < end), None)
            if boundary is not None:
                start = boundary
            for left, right in fitting_blocks:
                if left < start < right:
                    start = min(right, end)
                    break
            if count(text[start:end], False) > overlap_tokens:
                start = end
    return chunks


def split_text(text, budget_measure, max_units, overlap_tokens=DEFAULT_OVERLAP_TOKENS, prefix=''):
    return [c.text for c in chunk_text(text, budget_measure, max_units, overlap_tokens, prefix)]
