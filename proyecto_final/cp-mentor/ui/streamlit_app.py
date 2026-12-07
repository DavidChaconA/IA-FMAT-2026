"""Interfaz del chat: solo llama a la API por HTTP; no accede a claves ni a Chroma."""
import os

import httpx
import streamlit as st
import streamlit.components.v1 as components

API = os.getenv('CP_MENTOR_API_URL', 'http://127.0.0.1:8000').rstrip('/')
st.set_page_config(page_title='CP Mentor', page_icon='🧩', layout='centered')
st.title('CP Mentor')
st.caption('Piensa el problema. Encuentra la idea. Practica con fuentes.')


def call(method, path, payload=None):
    try:
        response = httpx.request(method, API + path, json=payload, timeout=300)
        if response.is_error:
            detail = response.json().get('detail', 'La API no pudo completar la solicitud.')
            raise ValueError(detail if isinstance(detail, str) else 'Revisa la pregunta o los archivos enviados.')
        return response.json()
    except httpx.RequestError:
        raise ValueError('No se pudo conectar con la API. Comprueba que esté encendida en el puerto 8000.') from None


# Mostramos por separado la respuesta, las fuentes citadas y los fragmentos recuperados.
def render_result(result):
    if result.get('notice'):
        st.info(result['notice'])
    st.markdown(result['answer'])
    if result.get('abstained'):
        st.caption('Sin evidencia suficiente para responder.')
    elif result.get('origin'):
        st.caption('Fuentes: ' + ('corpus local' if result['origin'] == 'corpus' else 'internet'))
    if result.get('citations'):
        with st.expander('Fuentes citadas'):
            for cite in result['citations']:
                st.markdown(f"**[{cite['id']}] {cite['title']}**")
                st.caption(cite['source'])
                if cite.get('url'):
                    st.link_button('Abrir fuente', cite['url'])
                if cite.get('score') is not None:
                    st.caption(f"Similitud: {cite['score']:.3f} · No es una probabilidad de acierto")
                if cite.get('text'):
                    st.code(cite['text'], language=None, wrap_lines=True)
    if result.get('retrieved'):
        with st.expander('Fragmentos recuperados'):
            for cite in result['retrieved']:
                st.write(f"[{cite['id']}] {cite['title']}")
                st.caption(f"{cite['source']} · similitud {cite['score']:.3f}")
                st.code(cite['text'], language=None, wrap_lines=True)
    if result.get('search_suggestions_html'):
        # Mostramos las sugerencias HTML devueltas por Google Search dentro de un iframe aislado.
        components.html(result['search_suggestions_html'], height=180, scrolling=True)


try:
    config = call('GET', '/config')
    health = call('GET', '/health')
except ValueError as exc:
    st.error(str(exc))
    st.code('python -m uvicorn app.main:app --host 127.0.0.1 --port 8000')
    st.stop()

with st.sidebar:
    st.subheader('Tu mentor')
    available = [key for key, value in config['providers'].items() if value['configured']]
    providers = available or list(config['providers'])
    provider = st.selectbox('Proveedor', providers, format_func=lambda key: config['providers'][key]['label'])
    models = config['providers'][provider]['models']
    model = st.selectbox('Modelo', models) if models else ''
    mode = st.radio('Cómo te ayudo', ['auto', 'hints', 'explanation', 'solution'],
                    format_func=lambda x: {'auto': 'Automático', 'hints': 'Pistas', 'explanation': 'Explicación', 'solution': 'Solución'}[x])
    allow_web = st.checkbox('Buscar en internet si falta información', value=False)
    st.caption('El proveedor recibe tu pregunta y los fragmentos. La API y la búsqueda web pueden consumir cuota.')
    # Reiniciar el chat borra mensajes de la sesión, no documentos de Chroma.
    if st.button('Nueva conversación', use_container_width=True):
        st.session_state.messages = []
    # Los archivos se envían a FastAPI; la interfaz no calcula embeddings.
    with st.expander('Añadir apuntes'):
        st.caption('Sube notas o código explicado en .txt o .md. Se guardan como fuentes; el mentor consulta los fragmentos relevantes para cada pregunta.')
        files = st.file_uploader('Documentos', type=['txt', 'md'], accept_multiple_files=True)
        if st.button('Indexar apuntes', disabled=not health['ready'] or not files):
            try:
                if len(files) > 5 or any(f.size > 400000 for f in files):
                    raise ValueError('Sube hasta 5 archivos pequeños (máximo 100,000 caracteres por archivo).')
                docs = [{'name': f.name, 'text': f.getvalue().decode('utf-8')} for f in files]
                with st.spinner('Indexando apuntes...'):
                    response = call('POST', '/ingest', {'documents': docs})
                st.success(f"{response['documents']} documentos · {response['chunks']} fragmentos")
            except (ValueError, UnicodeError) as exc:
                st.error(str(exc))

if not health['ready']:
    st.info(health['message'] + ' Recarga la página cuando termine la generación.')
    for col in health.get('collections', []):
        st.caption(f"{col['name']}: {col['chunks']} fragmentos · {col['state']}")
if not available:
    st.warning('Configura GOOGLE_API_KEY o OPENAI_API_KEY en cp-mentor/.env y reinicia la API.')

identity = (provider, model)
if st.session_state.get('identity') != identity:
    st.session_state.identity = identity
    st.session_state.messages = []
if 'messages' not in st.session_state:
    st.session_state.messages = []
for message in st.session_state.messages:
    with st.chat_message(message['role']):
        if message['role'] == 'assistant':
            render_result(message['result'])
        else:
            st.markdown(message['content'])

question = st.chat_input('Pega un problema o pregunta por una técnica…',
                         disabled=not health['ready'] or not available or not model, max_chars=6000)
if question:
    # Enviamos como máximo seis mensajes recientes para resolver preguntas de seguimiento.
    history = [{'role': m['role'], 'content': m['content'][:6000]} for m in st.session_state.messages[-6:]]
    with st.chat_message('user'):
        st.markdown(question)
    try:
        with st.chat_message('assistant'):
            with st.spinner('Buscando evidencia y preparando una respuesta...'):
                result = call('POST', '/query', {'question': question, 'provider': provider, 'model': model,
                    'mode': mode, 'allow_web': allow_web, 'history': history})
            render_result(result)
        st.session_state.messages.extend([{'role': 'user', 'content': question},
            {'role': 'assistant', 'content': result['answer'], 'result': result}])
    except ValueError as exc:
        st.error(str(exc))
