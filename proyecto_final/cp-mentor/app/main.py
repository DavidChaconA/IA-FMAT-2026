"""API del mentor. Ejecutar: python -m uvicorn app.main:app --host 127.0.0.1 --port 8000"""
import logging

from fastapi import FastAPI, HTTPException
from pydantic import ValidationError

from app.config import Settings
from app.llm import ProviderError
from app.pipeline import Mentor
from app.retrieval import IndexNotReady, Retriever
from app.schemas import IngestRequest, QueryRequest, QueryResponse


def create_app(settings=None, retriever=None, mentor=None):
    settings = settings or Settings.from_env()
    retriever = retriever or Retriever(settings.db_path)
    mentor = mentor or Mentor(settings, retriever)
    api = FastAPI(title='CP Mentor', version='1.0.0', description='RAG para programación competitiva.')

    # La API puede estar disponible aunque el corpus todavía no esté listo.
    @api.get('/health')
    def health():
        try:
            return {'status': 'ok', **retriever.status()}
        except Exception:
            return {'status': 'ok', 'ready': False, 'collections': [], 'message': 'No se pudo leer el índice.'}

    @api.get('/config')
    def config():
        return settings.public()

    # El pipeline devuelve respuesta, citas y estado de abstención en un mismo objeto.
    @api.post('/query', response_model=QueryResponse)
    def query(request: QueryRequest):
        try:
            return mentor.answer(request)
        except IndexNotReady as exc:
            raise HTTPException(409, str(exc)) from None
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from None
        except (ValueError, ValidationError):
            raise HTTPException(422, 'No se pudo procesar la consulta. Acorta el texto o comprueba el índice.') from None
        except Exception as exc:
            logging.getLogger(__name__).error('Query failed (%s)', type(exc).__name__)
            raise HTTPException(500, 'No se pudo completar la consulta.') from None

    @api.post('/ingest')
    def ingest(request: IngestRequest):
        try:
            return retriever.ingest_notes(request.documents)
        except IndexNotReady as exc:
            raise HTTPException(409, str(exc)) from None
        except Exception as exc:
            logging.getLogger(__name__).error('Ingest failed (%s)', type(exc).__name__)
            raise HTTPException(500, 'No se pudo indexar el documento. Las colecciones originales siguen intactas.') from None

    return api


app = create_app()
