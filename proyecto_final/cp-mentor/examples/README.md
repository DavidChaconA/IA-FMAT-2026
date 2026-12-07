# Base de demostración

`chroma-demo.zip` contiene una base ChromaDB preparada con 20 problemas de
Codeforces (incluido 1268/C) y 12 artículos de CP-Algorithms: 260 fragmentos con
sus vectores BGE ya calculados. `manifest.json` enumera los documentos y la revisión
de CP-Algorithms. No contiene claves, conversaciones ni apuntes personales.

Desde la raíz del proyecto:

```bash
python -m zipfile -e examples/chroma-demo.zip data
```

En `.env`, configura `CHROMA_PATH=data/chroma-demo` y una clave de LLM. Inicia la
API y la interfaz como indica el README principal. No ejecutes el indexador para
esta muestra. No vuelvas a extraer el ZIP sobre una base en uso o modificada.

Puedes preguntar por búsqueda binaria, Dijkstra, Fenwick, mochila 0/1, BFS, DFS,
segment trees, conjuntos disjuntos, máximo común divisor o heavy-light decomposition.
La muestra no cubre todo el corpus. Las preguntas fuera de estos documentos pueden
producir abstención. BGE todavía se necesita para vectorizar cada consulta y se
descarga en el primer uso; el chat sigue necesitando una API key y conexión.

## Procedencia

- Codeforces: subconjunto de [open-r1/codeforces](https://huggingface.co/datasets/open-r1/codeforces), procedente del dataset de entrada incluido en el proyecto. Los textos conservan los enlaces a los problemas originales.
- CP-Algorithms: artículos de sus [colaboradores](https://github.com/cp-algorithms/cp-algorithms), bajo **CC BY-SA 4.0**. Se incluye la licencia en `CP-ALGORITHMS-LICENSE.txt`; conserva esta atribución al redistribuir. Adaptación realizada: división por secciones y fragmentación con solapamiento para recuperación; los fragmentos mantienen sus URLs de origen.

El ZIP es una copia de distribución. La aplicación trabaja sobre la carpeta
extraída en `data/`, ignorada por Git, para no modificar el archivo versionado.
Usa las versiones de `requirements.txt`, especialmente ChromaDB.
