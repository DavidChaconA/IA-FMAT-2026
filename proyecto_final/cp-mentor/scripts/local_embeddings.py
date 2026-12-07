"""Modelo BGE local en ONNX, compartido por la indexación y la búsqueda."""
import math
from pathlib import Path

MODEL = 'BAAI/bge-small-en-v1.5'
DIMENSIONS = 384
MAX_TOKENS = 512
DEFAULT_CHUNK_TOKENS = 450
# BGE usa esta instrucción en consultas; los documentos se incrustan sin ella.
QUERY_PREFIX = 'Represent this sentence for searching relevant passages: '
ROOT = Path(__file__).resolve().parents[1]


class TokenBudget:
    """Cuenta tokens con el tokenizador del modelo, sin truncar el texto."""

    def __init__(self, tokenizer):
        self.tokenizer = tokenizer

    @classmethod
    def from_fastembed(cls, model):
        from tokenizers import Tokenizer
        cloned = Tokenizer.from_str(model.model.tokenizer.to_str())
        # Contamos el texto completo para detectar excesos antes de que el modelo lo recorte.
        cloned.no_truncation()
        cloned.no_padding()
        return cls(cloned)

    def encode(self, text, add_special_tokens=True):
        return self.tokenizer.encode(text, add_special_tokens=add_special_tokens).ids

    def count(self, text, add_special_tokens=True):
        return len(self.encode(text, add_special_tokens=add_special_tokens))


def normalize(vectors, count, dimensions=DIMENSIONS):
    if len(vectors) != count:
        raise ValueError('Embedding response count does not match input.')
    output = []
    for vector in vectors:
        values = [float(x) for x in vector]
        if len(values) != dimensions or not all(math.isfinite(x) for x in values):
            raise ValueError('Invalid embedding dimensions or values.')
        # Normalizar a longitud uno permite comparar vectores mediante coseno o producto punto.
        norm = math.hypot(*values)
        if norm == 0:
            raise ValueError('Zero embedding received.')
        output.append([x / norm for x in values])
    return output


class LocalEmbedder:
    def __init__(self, model_name=MODEL, model=None, tokenizer=None):
        if model is None:
            from fastembed import TextEmbedding
            model = TextEmbedding(model_name=model_name)
        self.model_name = model_name
        self.model = model
        self.tokenizer = tokenizer or TokenBudget.from_fastembed(model)

    def embed(self, texts, batch_size=32, prefix=''):
        if not texts or any(not isinstance(t, str) or not t.strip() for t in texts):
            raise ValueError('Each text must be a nonempty string.')
        prefixed = [prefix + t for t in texts]
        for text in prefixed:
            if self.tokenizer.count(text, add_special_tokens=True) > MAX_TOKENS:
                raise ValueError(f'Input exceeds {MAX_TOKENS} tokens for {self.model_name}.')
        raw = list(self.model.embed(prefixed, batch_size=batch_size))
        return normalize(raw, len(texts))

    def documents(self, texts, batch_size=32):
        return self.embed(texts, batch_size=batch_size, prefix='')

    def query(self, text):
        return self.embed([text], batch_size=1, prefix=QUERY_PREFIX)[0]
