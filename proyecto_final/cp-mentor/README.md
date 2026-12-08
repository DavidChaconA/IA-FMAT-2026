# CP Mentor

**Integrantes:** David Efrain Chacon Ambrosio y Cristhian Leonel Ramirez Couoh.

Mentor de programación competitiva con RAG: consulta Codeforces, CP-Algorithms
y apuntes propios para responder con fuentes. Usa Streamlit, FastAPI, ChromaDB,
embeddings locales BGE y Gemini u OpenAI. El [reporte](REPORTE.md) explica el corpus,
las decisiones de búsqueda y sus límites. La [demostración en video](VIDEO.md)
muestra cómo usar la plataforma.

## Arquitectura general

```mermaid
flowchart LR
    DOC["Codeforces, CP-Algorithms<br/>y apuntes"] --> ING["Fragmentación<br/>y embeddings BGE"]
    ING --> DB[("ChromaDB local<br/>Colección: codeforces<br/>Colección: cp_algorithms<br/>Colecciones de apuntes")]
    UI["Usuario · Streamlit"] <-->|HTTP| API["FastAPI<br/>coordina el RAG"]
    API -->|Vectorizar consulta| BGE["BGE local"]
    BGE -->|Vector| DB
    DB -->|Fragmentos y fuentes| API
    API <-->|Interpretar, seleccionar y responder| LLM["Gemini u OpenAI"]
    LLM -.->|Solo si falta evidencia y se habilita| WEB["Búsqueda web"]
```

Los scripts preparan el corpus; los apuntes se indexan desde la API. Streamlit
solo habla con FastAPI. La respuesta vuelve al chat con citas o un mensaje de
abstención. El [flujo de recuperación](REPORTE.md#cómo-llega-una-pregunta-a-la-respuesta)
se detalla en el reporte.

## Instalación

Necesitas Python 3.12 y Git. En macOS/Linux:

```bash
git clone https://github.com/DavidChaconA/IA-FMAT-2026.git
cd IA-FMAT-2026/proyecto_final/cp-mentor
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

En Windows, crea el entorno con `py -3.12 -m venv .venv` y actívalo con
`.\.venv\Scripts\Activate.ps1`. El desarrollo principal está en [cp-mentor](https://github.com/DavidChaconA/cp-mentor).

Copia `.env.example` a `.env` si aún no existe. Configura la ruta y al menos una clave:

```dotenv
CHROMA_PATH=data/chroma-overlap
GOOGLE_API_KEY=
OPENAI_API_KEY=
```

Obtén tu clave en [Google AI Studio](https://aistudio.google.com/apikey) o
[OpenAI](https://platform.openai.com/api-keys). El LLM necesita internet y cuota
API; los embeddings se calculan localmente. No subas `.env` ni las bases de trabajo a Git; la muestra preparada está en `examples/`.

## Probar sin generar el corpus

Incluimos una [base de demostración](examples/README.md) con **20 problemas de
Codeforces y 12 artículos de CP-Algorithms**, ya vectorizados (260 fragmentos).
Después de instalar las dependencias:

```bash
python -m zipfile -e examples/chroma-demo.zip data
```

Pon **`CHROMA_PATH=data/chroma-demo`** en `.env` y continúa en «Abrir la aplicación».
Omite la generación del índice. La muestra permite probar búsqueda binaria,
Dijkstra, Fenwick y otros temas, pero no incluye todo el corpus. Necesitas una clave
para el LLM; BGE se descarga la primera vez para calcular el vector de la pregunta.
Extrae el ZIP solo una vez, nunca sobre una base abierta o con apuntes añadidos.

## Generar el índice completo

Desde `cp-mentor/`, con el entorno activado:

```bash
python scripts/build_indexes.py --db data/chroma-overlap --max-tokens 450 --overlap-tokens 60
```

Procesa el dataset incluido y descarga CP-Algorithms. Guarda las colecciones
`codeforces` y `cp_algorithms` en una misma base. Necesita internet para obtener
los artículos y descargar BGE la primera vez, pero no una API key.
**Si ambas colecciones ya están listas, omite este paso.** El script no sobrescribe
ni reanuda: para otro intento usa una carpeta nueva con `--db` y pon esa misma ruta
en `CHROMA_PATH`. Espera a que termine antes de consultar.

## Abrir la aplicación

En una terminal, desde `cp-mentor/` y con el entorno activado:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

En otra terminal, desde la misma carpeta, activa el entorno y ejecuta:

```bash
source .venv/bin/activate
python -m streamlit run ui/streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

Abre **http://localhost:8501** y elige proveedor/modelo. La API y sus operaciones
`/health`, `/ingest` y `/query` se pueden probar en **http://localhost:8000/docs**.
Reinicia la API si cambias `.env`. `app/` contiene el backend; `ui/`, la interfaz;
`scripts/`, la indexación y utilidades compartidas.

## Prueba rápida

Con la búsqueda web apagada, pregunta «Explica búsqueda binaria y su complejidad»
y revisa las citas y los fragmentos. Prueba también «Explica Zorblax-77» y «Dame
una receta»: esperamos abstención por falta de evidencia y rechazo fuera del tema,
respectivamente. El criterio es la evaluación de evidencia del LLM y la validación
de referencias, no un umbral fijo de similitud. La web solo se intenta si falta
evidencia local y activas la opción.

Puedes subir apuntes `.txt` o `.md`; espera la confirmación de indexación.
Los modos Automático, Pistas, Explicación y Solución cambian la forma de ayudar.
Para la entrega, captura una respuesta con citas y scores, la misma consulta en
`/docs` y un rechazo fuera del dominio.

Fuentes: [open-r1/codeforces](https://huggingface.co/datasets/open-r1/codeforces)
y [CP-Algorithms](https://github.com/cp-algorithms/cp-algorithms). La atribución y
licencia de CP-Algorithms se guardan en `data/chroma-overlap-cp-algorithms-source/`;
consérvalas al compartir ese contenido.
