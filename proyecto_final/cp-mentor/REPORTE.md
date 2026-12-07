# CP Mentor — reporte del proyecto

**Integrantes:** David Efrain Chacon Ambrosio y Cristhian Leonel Ramirez Couoh.

## Qué construimos

Hicimos un mentor para estudiar programación competitiva: preguntar por técnicas,
pedir pistas y consultar de dónde sale una explicación. Usamos **5,836 problemas
con editorial** del dataset `open-r1/codeforces`. Seleccionamos los que tienen
editorial porque necesitamos el razonamiento de la solución, además del enunciado,
las etiquetas y la dificultad. No incluimos una colección de códigos aceptados.
Sumamos **164 artículos de CP-Algorithms** para consultar teoría e implementaciones.

| Colección | Documentos | Fragmentos |
|---|---:|---:|
| Codeforces | 5,836 | 16,558 |
| CP-Algorithms | 164 | 1,989 |
| **Total** | **6,000** | **18,547** |

Son dos colecciones de una misma base ChromaDB. Los apuntes que se suban desde
la interfaz se indexan en colecciones adicionales y no están incluidos en estos conteos.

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

Codeforces y CP-Algorithms son colecciones dentro de la misma base persistente.
Streamlit se comunica con FastAPI; el backend coordina la recuperación y el LLM.

## Embeddings y fragmentación

Elegimos **BAAI/bge-small-en-v1.5**, ejecutado con FastEmbed, porque es un modelo
pequeño que podemos usar localmente sin pagar llamadas ni depender de cuotas de
embeddings. Genera vectores normalizados de **384 dimensiones**. Usamos el mismo
modelo para documentos y consultas. Como está orientado al inglés y nuestras
fuentes están principalmente en ese idioma, el LLM reformula la búsqueda en inglés.
No afirmamos que sea mejor que el modelo de Google: priorizamos ejecución local.

Dividimos el texto en fragmentos de hasta **450 tokens**, con hasta **60 tokens de
solapamiento**. Dejamos margen respecto al límite de 512 tokens del modelo.
La repetición conserva contexto alrededor de los cortes. Preferimos párrafos y
mantenemos bloques de código completos cuando caben; en CP-Algorithms no mezclamos
secciones. Guardamos texto, vector y metadatos de origen para recuperar y citar.

## Cómo llega una pregunta a la respuesta

FastAPI pide al LLM comprobar el tema y preparar una consulta en inglés usando
el historial reciente. Si está fuera del dominio, se rechaza. Para una consulta
general válida, la recuperación sigue este recorrido:

```mermaid
flowchart LR
    Q["Consulta preparada"] --> V["BGE<br/>vector de consulta"]
    subgraph C["Reunir candidatos"]
        CF["Codeforces<br/>hasta 30 por similitud"]
        CP["CP-Algorithms<br/>hasta 30 por similitud"]
        H["Títulos y secciones<br/>hasta 40 en total<br/>+ inicios de artículos"]
    end
    V --> CF
    V --> CP
    Q --> H
    CF --> R["Unir sin duplicados<br/>y puntuar"]
    CP --> R
    H --> R
    R --> K["Conservar<br/>hasta 32"]
    K --> S["LLM selecciona<br/>hasta 5 de esos 32"]
    S --> A["LLM redacta<br/>con esa evidencia"]
```

Son límites de la configuración por defecto, no cantidades garantizadas. Los
apuntes pueden aportar candidatos de sus propias colecciones. La búsqueda por
encabezados consulta metadatos; los candidatos añadidos también reciben una
puntuación vectorial. Si llegan cinco o menos, se omite la selección adicional.
Si se indica un ID de Codeforces, se recuperan únicamente fragmentos de ese
problema, en lugar de combinar candidatos de otros documentos. Para técnicas de
nombre no reconocido, pedimos al planificador identificar ese nombre y exigimos
que aparezca en la evidencia local; la similitud temática por sí sola no basta.

**Puntuación para ordenar = similitud del coseno + ajustes:**

| Señal | Ajuste | Para qué sirve |
|---|---:|---|
| Coincidencia de palabras en el título | Hasta +0.16 | Favorecer el tema buscado. |
| Coincidencia en la sección | Hasta +0.09 | Encontrar el apartado pertinente. |
| Consulta conceptual y fuente CP-Algorithms | +0.10 | Favorecer explicaciones de teoría. |
| Fragmento inicial, bajo la condición anterior | +0.04 | Recuperar definiciones e introducciones. |
| Sección de práctica o problemas relacionados | −0.10 | Reducir listas de ejercicios cuando buscamos explicaciones. |

Los ajustes por título y sección dependen de la proporción de coincidencias;
si falta un campo, no aporta puntos. Son reglas manuales, no probabilidades de
acierto. Los pesos y límites no están optimizados con una evaluación sistemática.
La penalización de ejercicios se aplica también cuando se piden ejercicios:
es una limitación de la regla actual.

## Búsqueda real en internet

Si falta evidencia local y el usuario activa la opción, usamos **`web_search` de
OpenAI o `google_search` de Gemini** para buscar fuentes externas. El modelo
redacta con esos resultados y extraemos las citas de los datos que devuelve el
proveedor; no basta con que escriba un enlace de memoria. La interfaz muestra
**«Fuentes: internet»**. Si no obtenemos una respuesta con fuentes, nos abstenemos.
La opción está apagada por defecto; el LLM sigue necesitando conexión aunque no
se habilite la búsqueda web.

## Respuestas y límites

Gemini u OpenAI interpretan la consulta, seleccionan evidencia cuando hace falta
y redactan en español; Chroma guarda y recupera, no genera respuestas. Los modos
**Automático, Pistas, Explicación y Solución** cambian el prompt. Solo mostramos
texto y código: no generamos imágenes ni ejecutamos las soluciones propuestas.

Rechazamos preguntas fuera del dominio y nos abstenemos si falta evidencia o las
citas no son válidas. No usamos un umbral fijo de similitud; comprobar referencias
no garantiza que cada afirmación sea correcta.

Usamos Google AI para generación con Gemini, no para embeddings. La consigna dice
«fuente posible» en un apartado, pero exige embeddings de Google en otros: nuestra
elección local es una diferencia explícita respecto a esas exigencias.
