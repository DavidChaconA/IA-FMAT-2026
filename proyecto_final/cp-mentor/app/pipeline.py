"""Coordina la consulta: clasificación, recuperación, selección, respuesta y abstención."""
import re
import json
import unicodedata

from app.llm import LLM, ProviderError, safe_url
from app.prompts import (PLAN_SCHEMA, ANSWER_SCHEMA, SELECTION_SCHEMA, plan_prompt,
                         corpus_prompt, web_prompt, selection_prompt)
from app.schemas import Citation, QueryResponse
from app.ranking import problem_ids


def contains_image(text):
    """Rechaza imágenes incrustadas aunque el modelo ignore la instrucción de responder con texto."""
    return bool(re.search(r'!\[|<\s*(?:img|picture|svg|iframe|object|embed)\b', text, re.I))


class Mentor:
    def __init__(self, settings, retriever, llm_factory=LLM):
        self.settings = settings
        self.retriever = retriever
        self.llm_factory = llm_factory

    def answer(self, request):
        # No llamamos al LLM si el índice está incompleto, para evitar consumo inútil de cuota.
        self.retriever.require_ready()
        llm = self.llm_factory(self.settings, request.provider, request.model)
        result = QueryResponse(answer='', origin='none', provider=request.provider, model=llm.model)
        # Primero resolvemos el tema y las referencias al historial; aún no respondemos.
        plan = llm.structured(plan_prompt(request), PLAN_SCHEMA, 'retrieval_plan')
        if not isinstance(plan, dict) or type(plan.get('in_domain')) is not bool or not isinstance(plan.get('search_query'), str) or plan.get('intent') not in ('concept', 'problem'):
            raise ProviderError('El modelo devolvió un plan de búsqueda inválido.')
        if not plan['in_domain']:
            result.answer = 'Puedo ayudarte con programación competitiva, algoritmos y estructuras de datos. Reformula tu pregunta dentro de ese ámbito.'
            result.abstained = True
            return result
        if re.search(r'\b(?:dame|genera\w*|crea\w*|muestra\w*|env[ií]a\w*)\b[^.!?\n]{0,100}\b(?:imagen(?:es)?|dibujos?|diagramas?)\b|\bdib[uú]ja\w*\b', request.question, re.I):
            result.answer = ('No puedo generar ni mostrar imágenes. '
                             'Puedo ayudarte con una explicación en texto o con código.')
            return result
        query = plan['search_query'].strip()
        if not query or len(query) > 1600:
            raise ProviderError('No se pudo preparar una consulta breve. Prueba una pregunta más concreta.')
        original_ids = problem_ids(request.question)
        if original_ids and not original_ids <= problem_ids(query):
            query += ' ' + ' '.join(sorted(original_ids))
        result.search_query = query
        # Recuperamos hasta 32 candidatos; el contexto final será un subconjunto de ellos.
        rows = self.retriever.retrieve(query, request.top_k, request.source,
                                       intent=plan['intent'], candidate_limit=32)
        required_name = plan.get('required_name', '')
        if not isinstance(required_name, str) or len(required_name) > 200:
            raise ProviderError('El modelo devolvió una identidad de búsqueda inválida.')
        if required_name.strip():
            # Un nombre desconocido debe aparecer en la evidencia; un tema parecido no basta.
            def normalized(text):
                return ''.join(c for c in unicodedata.normalize('NFKD', text).casefold() if c.isalnum())
            needle = normalized(required_name)
            rows = [row for row in rows if needle and needle in normalized(
                (row.get('title') or '') + ' ' + row['text'])]
        # El LLM elige fragmentos complementarios, no cinco definiciones repetidas.
        if len(rows) > request.top_k:
            selection = llm.structured(selection_prompt(request, query, rows),
                                       SELECTION_SCHEMA, 'evidence_selection')
            chosen = selection.get('selected_indices') if isinstance(selection, dict) else None
            if (not isinstance(chosen, list) or len(chosen) > request.top_k
                    or any(type(i) is not int or not 1 <= i <= len(rows) for i in chosen)
                    or len(set(chosen)) != len(chosen)):
                # Una selección defectuosa no debe romper la conversación.
                chosen = list(range(1, min(request.top_k, len(rows)) + 1))
            rows = [rows[i - 1] for i in chosen]
        evidence = [Citation(id=i, source=row['source'], title=row.get('title') or row['id'],
                            url=safe_url(row.get('url')), text=row['text'], score=row['score'], chunk_id=row['id'])
                    for i, row in enumerate(rows, 1)]
        result.retrieved = evidence
        if evidence:
            draft = llm.structured(corpus_prompt(request, query, evidence), ANSWER_SCHEMA, 'grounded_answer')
            if not isinstance(draft, dict):
                raise ProviderError('El modelo devolvió una respuesta inválida.')
            for attempt in range(2):
                answer = draft.get('answer', '')
                ids = draft.get('citation_ids', [])
                # Excluimos el código para no confundir índices como a[1] con citas.
                prose = re.sub(r'```[\s\S]*?```|`[^`]*`', '', answer) if isinstance(answer, str) else ''
                markers = {int(n) for n in re.findall(r'\[(\d+)\]', prose)}
                valid = {c.id for c in evidence}
                if (draft.get('supported') is True and isinstance(answer, str) and answer.strip()
                        and isinstance(ids, list) and all(type(i) is int for i in ids)
                        and not contains_image(answer)
                        and markers and markers == set(ids) and markers <= valid):
                    result.answer = answer
                    result.citations = [c for c in evidence if c.id in markers]
                    result.origin = 'corpus'
                    return result
                if (attempt == 0 and draft.get('supported') is True and isinstance(answer, str)
                        and answer.strip() and not markers and isinstance(ids, list) and ids
                        and all(type(i) is int and i in valid for i in ids)):
                    repair = (corpus_prompt(request, query, evidence)
                              + '\nLa respuesta anterior omitió las citas dentro de answer. '
                              'Revisa el borrador contra la evidencia y añade [n] junto a las '
                              'afirmaciones respaldadas. Conserva el nivel de ayuda del modo: no añadas '
                              'pasos, explicaciones ni nombres de técnicas al corregir las citas. '
                              'En modo Pistas, si el borrador revela demasiado, redúcelo a una '
                              'sola pregunta orientadora. No basta citation_ids. Si no se puede '
                              'respaldar, supported=false. Borrador: '
                              + json.dumps(draft, ensure_ascii=False))
                    draft = llm.structured(repair, ANSWER_SCHEMA, 'citation_repair')
                    if not isinstance(draft, dict):
                        raise ProviderError('El modelo devolvió una respuesta inválida.')
                else:
                    break
        # La web es un respaldo explícito: solo se intenta si el corpus no dio respuesta.
        if request.allow_web:
            try:
                answer, sources, suggestions = llm.web(web_prompt(request, query))
                if answer.strip() and sources and not contains_image(answer) and 'INSUFFICIENT_EVIDENCE' not in answer:
                    result.answer = answer
                    result.citations = sources
                    result.search_suggestions_html = suggestions
                    result.origin = 'web'
                    result.notice = 'El corpus no aportó evidencia suficiente. Esta respuesta usa fuentes de internet.'
                    return result
                result.notice = 'La búsqueda web no devolvió evidencia con citas verificables.'
            except ProviderError as exc:
                result.notice = f'No se pudo completar la búsqueda web. {exc}'
        result.answer = 'No tengo evidencia suficiente para responder con fiabilidad.'
        result.abstained = True
        return result
