"""Formatos y validaciones de preguntas, respuestas, citas y apuntes."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Message(StrictModel):
    role: Literal['user', 'assistant']
    content: str = Field(min_length=1, max_length=6000)


# Limita entradas y opciones antes de ejecutar una consulta costosa.
class QueryRequest(StrictModel):
    question: str = Field(min_length=1, max_length=6000)
    provider: Literal['gemini', 'openai'] = 'gemini'
    model: str = Field(default='', max_length=120, pattern=r'^[A-Za-z0-9_.:/-]*$')
    mode: Literal['auto', 'hints', 'explanation', 'solution'] = 'auto'
    allow_web: bool = False
    top_k: int = Field(default=5, ge=1, le=8)
    source: Literal['all', 'codeforces', 'cp-algorithms'] = 'all'
    history: list[Message] = Field(default_factory=list, max_length=6)

    @field_validator('question')
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError('Escribe una pregunta.')
        return value.strip()


class Citation(StrictModel):
    id: int
    source: str
    title: str
    url: str | None = None
    text: str = ''
    score: float | None = None
    chunk_id: str | None = None


# Distingue evidencia local, web y abstención para que la UI muestre su procedencia.
class QueryResponse(StrictModel):
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    retrieved: list[Citation] = Field(default_factory=list)
    abstained: bool = False
    origin: Literal['corpus', 'web', 'none']
    provider: str
    model: str
    search_query: str = ''
    notice: str = ''
    search_suggestions_html: str = ''


class UploadedDocument(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=100000)

    @field_validator('text')
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError('El documento está vacío.')
        return value


class IngestRequest(StrictModel):
    documents: list[UploadedDocument] = Field(min_length=1, max_length=5)
