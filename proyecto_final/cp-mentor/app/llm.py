"""Adaptadores de Gemini y OpenAI; las citas web provienen de anotaciones del proveedor."""
import json
from urllib.parse import urlparse

from app.prompts import MENTOR
from app.schemas import Citation


class ProviderError(Exception):
    pass


def safe_url(url):
    if not isinstance(url, str):
        return None
    parts = urlparse(url)
    return url if parts.scheme in ('http', 'https') and parts.netloc and not parts.username else None


# Mostramos errores útiles sin exponer la excepción completa ni datos sensibles.
def safe_error(exc):
    code = getattr(exc, 'status_code', None) or getattr(exc, 'code', None)
    if code == 429 and (getattr(exc, 'code', None) in ('credit_balance_exhausted', 'insufficient_quota')
                        or getattr(exc, 'type', None) == 'insufficient_quota'):
        return ('La cuenta de API no tiene saldo o cuota disponible. Revisa Billing en la plataforma '
                'del proveedor. La suscripción de ChatGPT se factura por separado.')
    if code == 429:
        return 'El proveedor alcanzó un límite de cuota o solicitudes. Revisa su panel e inténtalo después.'
    if code in (401, 403):
        return 'El proveedor rechazó la clave o los permisos. Revisa el .env de CP Mentor.'
    if code in (400, 404):
        return 'El proveedor no aceptó el modelo o la función solicitada. Comprueba su disponibilidad en tu cuenta.'
    return 'No se pudo completar la solicitud al proveedor. Revisa la conexión y la disponibilidad del modelo.'


def with_markers(text, positions):
    # Insertar desde el final evita desplazar las posiciones de las citas anteriores.
    for position, numbers in sorted(positions.items(), reverse=True):
        if 0 <= position <= len(text):
            text = text[:position] + ''.join(f' [{n}]' for n in sorted(numbers)) + text[position:]
    return text


def openai_web_result(response):
    body = response.model_dump()
    if body.get('status') not in (None, 'completed'):
        return '', [], ''
    if not any(item.get('type') == 'web_search_call' and item.get('status') == 'completed'
               for item in body.get('output', [])):
        return '', [], ''
    sources, by_url, texts = [], {}, []
    for item in body.get('output', []):
        if item.get('type') != 'message':
            continue
        for part in item.get('content', []):
            if part.get('type') != 'output_text':
                continue
            text, positions = part.get('text', ''), {}
            for ann in part.get('annotations', []):
                url = safe_url(ann.get('url'))
                end = ann.get('end_index')
                if ann.get('type') != 'url_citation' or not url or not isinstance(end, int) or not 0 <= end <= len(text):
                    continue
                if url not in by_url:
                    by_url[url] = len(sources) + 1
                    sources.append(Citation(id=by_url[url], source='web', title=ann.get('title') or url, url=url))
                positions.setdefault(end, set()).add(by_url[url])
            texts.append(with_markers(text, positions))
    return '\n'.join(texts), sources, ''


def gemini_web_result(response):
    body = response.model_dump(exclude_none=True)
    candidates = body.get('candidates', [])
    if not candidates:
        return '', [], ''
    candidate = candidates[0]
    if candidate.get('finish_reason') not in (None, 'STOP'):
        return '', [], ''
    text = ''.join(part.get('text', '') for part in candidate.get('content', {}).get('parts', [])
                   if not part.get('thought'))
    grounding = candidate.get('grounding_metadata', {})
    chunks = grounding.get('grounding_chunks', [])
    sources, by_url, positions = [], {}, {}
    for support in grounding.get('grounding_supports', []):
        segment = support.get('segment', {}).get('text', '')
        # Buscamos el texto citado: las posiciones en bytes y caracteres Unicode pueden diferir.
        start = text.find(segment) if segment else -1
        if start < 0:
            continue
        for index in support.get('grounding_chunk_indices', []):
            if not isinstance(index, int) or not 0 <= index < len(chunks):
                continue
            web = chunks[index].get('web', {})
            url = safe_url(web.get('uri'))
            if not url:
                continue
            if url not in by_url:
                by_url[url] = len(sources) + 1
                sources.append(Citation(id=by_url[url], source='web', title=web.get('title') or url, url=url))
            positions.setdefault(start + len(segment), set()).add(by_url[url])
    suggestions = grounding.get('search_entry_point', {}).get('rendered_content', '')
    return with_markers(text, positions), sources, suggestions


class LLM:
    def __init__(self, settings, provider, model):
        self.provider = provider
        choices = settings.gemini_models if provider == 'gemini' else settings.openai_models
        self.model = model or (choices[0] if choices else '')
        self.key = settings.google_key if provider == 'gemini' else settings.openai_key
        if not self.key:
            variable = 'GOOGLE_API_KEY' if provider == 'gemini' else 'OPENAI_API_KEY'
            raise ProviderError(f'Configura {variable} en cp-mentor/.env y reinicia la API.')
        if self.model not in choices:
            raise ProviderError('El modelo no está en la lista configurada en el servidor.')

    # Solicitamos JSON con un esquema para poder validar las decisiones del modelo.
    def structured(self, prompt, schema, name):
        try:
            if self.provider == 'openai':
                from openai import OpenAI
                with OpenAI(api_key=self.key, timeout=60, max_retries=0) as api:
                    result = api.responses.create(model=self.model, instructions=MENTOR, input=prompt,
                        store=False, max_output_tokens=3000,
                        text={'format': {'type': 'json_schema', 'name': name, 'schema': schema, 'strict': True}})
                    text = result.output_text
            else:
                from google import genai
                from google.genai import types
                with genai.Client(api_key=self.key, http_options=types.HttpOptions(
                        timeout=60000, retry_options=types.HttpRetryOptions(attempts=1))) as api:
                    result = api.models.generate_content(model=self.model, contents=prompt,
                        config=types.GenerateContentConfig(system_instruction=MENTOR,
                            response_mime_type='application/json', response_json_schema=schema,
                            max_output_tokens=4096))
                    text = result.text
            return json.loads(text or '')
        except Exception as exc:
            if isinstance(exc, (ValueError, TypeError)):
                raise ProviderError('El modelo no devolvió una respuesta estructurada válida. Intenta otro modelo.') from None
            raise ProviderError(safe_error(exc)) from None

    # La búsqueda usa herramientas del proveedor; no basta con pedir enlaces en el prompt.
    def web(self, prompt):
        try:
            if self.provider == 'openai':
                from openai import OpenAI
                with OpenAI(api_key=self.key, timeout=90, max_retries=0) as api:
                    result = api.responses.create(model=self.model, instructions=MENTOR, input=prompt,
                        store=False, max_output_tokens=3000, tools=[{'type': 'web_search'}], tool_choice='required')
                    return openai_web_result(result)
            from google import genai
            from google.genai import types
            with genai.Client(api_key=self.key, http_options=types.HttpOptions(
                    timeout=90000, retry_options=types.HttpRetryOptions(attempts=1))) as api:
                result = api.models.generate_content(model=self.model, contents=prompt,
                    config=types.GenerateContentConfig(system_instruction=MENTOR, max_output_tokens=4096,
                        tools=[types.Tool(google_search=types.GoogleSearch())]))
                return gemini_web_result(result)
        except Exception as exc:
            raise ProviderError(safe_error(exc)) from None
