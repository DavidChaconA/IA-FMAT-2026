"""Configuración desde .env y datos públicos que puede consultar la interfaz."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    db_path: Path
    google_key: str
    openai_key: str
    gemini_models: tuple[str, ...]
    openai_models: tuple[str, ...]

    @classmethod
    def from_env(cls):
        # Las claves se leen en el servidor; public() solo indica si están configuradas.
        load_dotenv(ROOT / '.env')
        path = Path(os.getenv('CHROMA_PATH', 'data/chroma'))
        def models(name, default):
            return tuple(dict.fromkeys(m.strip() for m in os.getenv(name, default).split(',') if m.strip()))
        return cls(path if path.is_absolute() else ROOT / path,
                   os.getenv('GOOGLE_API_KEY') or os.getenv('GEMINI_API_KEY', ''),
                   os.getenv('OPENAI_API_KEY', ''),
                   models('GEMINI_MODELS', 'gemini-3.6-flash,gemini-3.8-flash'),
                   models('OPENAI_MODELS', 'gpt-4.1-mini,gpt-4.1'))

    # Esta respuesta se envía a Streamlit: nunca debe incluir las claves.
    def public(self):
        return {'providers': {
            'gemini': {'label': 'Gemini', 'configured': bool(self.google_key), 'models': self.gemini_models},
            'openai': {'label': 'OpenAI', 'configured': bool(self.openai_key), 'models': self.openai_models}},
            'embedding_model': 'BAAI/bge-small-en-v1.5'}
