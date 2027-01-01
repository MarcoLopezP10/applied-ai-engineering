# Log semanal

Cada domingo, 15 minutos. La entrada más reciente va arriba. Plan completo en [`applied-ai-engineering-roadmap.md`](applied-ai-engineering-roadmap.md).

---

## Semana 14 · 25–31 ene 2027 (hecha el 1 ene)
- Horas: técnico _ h · algoritmos _ h · carrera _ h
- Hecho:
    - Troceado por frases (`split_sentences`) elegible con `CHUNK_STRATEGY`, y cliente de chat propio (`CHAT_BASE_URL`) para probar otro proveedor. El juez y los embeddings siguen en Gemini
    - El eval mide latencia p50/p95 (solo la respuesta, sin el juez), tokens facturados y coste por pregunta con precios reales por modelo
    - 4 runs con el mismo golden set y el mismo juez: A caracteres (p50 0,87 s, 0,00045 $), A2 repetición de A (mismas notas, p50 +4 %), B frases (p50 0,81 s, 0,00041 $), C frases con `gemini-3.5-flash-lite` (p50 3,50 s, p95 6,84 s, 0,00051 $). Corrección 2,92 y fidelidad 1,00 en los cuatro
    - Decisión: frases y `gemini-3.1-flash-lite`, ahora por defecto. Misma calidad, 9 % menos tokens que por caracteres, y 4 veces más rápido y un 20 % más barato que 3.5-flash-lite
    - Cada documento guarda su troceado y el eval se niega a medir una base mezclada
    - 248 tests en DocuChat
- Algoritmos (acumulado): _
- Candidaturas (acumulado): _ · Contactos (acumulado): _
- Checkpoint de enero (fin de S14: evals, Langfuse y experimento; 20 problemas, 7 candidaturas y 4 contactos): técnico hecho · problemas _ / 20 · candidaturas _ / 7 · contactos _ / 4
- Qué falló y qué cambio la semana que viene:
    - Ningún modelo más barato disponible: `gemini-2.5-flash-lite` da 404 a usuarios nuevos, Gemma 4 mete su razonamiento en la respuesta y tarda 43 s, y `gemini-flash-lite-latest` es un alias que puede cambiar
    - `gemini-3.1-flash-lite` se retira como pronto el 7 may 2027: repetir el run C antes
    - En Gemma, `completion_tokens` no cuenta el razonamiento (5 de 702): la salida se calcula como total menos entrada
    - Con 25 preguntas normales, una pregunta son 4 puntos: todas las configuraciones empatan en calidad

---

## Semana 13 · 18–24 ene 2027 (hecha el 31 dic)
- Horas: técnico _ h · algoritmos _ h · carrera _ h
- Hecho:
    - Langfuse (SDK 5.4) en DocuChat: cada `/ask` es una traza con `answer` → `search` → `embed` y la llamada al LLM con prompt, modelo, tokens y coste. Sin keys el tracing se apaga y todo funciona igual
    - Golden set como dataset `docuchat-golden` (30 items con id fijo) y run `v1-base` con los scores de cada pregunta: hit@5 1,00, corrección 2,92, fidelidad 1,00, 0 errores, 3 min 25 s. Mismas cifras que el eval local
    - Cifras sacadas de 33 trazas: 1,0 s por pregunta, el paso más lento es el LLM (0,63 s, 63 %), 1.496 tokens de entrada y 44 de salida, 0,00044 $ por pregunta con precios de pago (0 $ en el plan gratis)
    - 194 tests en DocuChat
- Algoritmos (acumulado): _
- Candidaturas (acumulado): _ · Contactos (acumulado): _
- Qué falló y qué cambio la semana que viene:
    - La guía es del SDK v3: en la v5 la variable es `LANGFUSE_BASE_URL`, `item.run()` ya no existe (ahora es `run_experiment`) y la concurrencia por defecto es 50, demasiado para el plan gratis (usamos 1)
    - Una User API key no vale para el SDK (404 "Project not found"): hace falta una key de proyecto (service account)
    - Gemini no devuelve tokens en los embeddings, así que el coste es solo el de la llamada al LLM

---

## Semana 12 · 11–17 ene 2027 (hecha el 28 dic)
- Horas: técnico _ h · algoritmos _ h · carrera _ h
- Hecho:
    - Juez LLM en `evals/judge.py`: corrección de 1 a 3 frente a la respuesta esperada y fidelidad (afirmaciones respaldadas por los fragmentos). La salida se valida con Pydantic y, si falla, se reintenta una vez pasando el error
    - Juez comprobado antes de usarlo: coincide en 39 de 39 casos con notas puestas a mano (25 respuestas reales y 14 escritas para ser malas, a medias o no fieles)
    - Eval con 6 métricas: hit@5 1,00, cita la página 1,00, responde 1,00, se abstiene en trampas 1,00, corrección media 2,92 (24 × 3 y 1 × 1) y fidelidad media 1,00
    - El juez pilla el fallo que las métricas por página no veían (el generador de RAG: fiel pero incorrecta). 5 casos al azar revisados a mano: 5 de 5 de acuerdo
    - 167 tests en DocuChat
- Algoritmos (acumulado): _
- Candidaturas (acumulado): _ · Contactos (acumulado): _
- Qué falló y qué cambio la semana que viene:
    - El juez de la guía (`gemini-3.8-flash`) daba timeout. Los modelos flash gratuitos admiten 20 peticiones al día (`gemini-3-flash-preview` se quedó sin cuota a mitad del control) y los Pro, 0. El juez es `gemini-3.5-flash-lite`, fijo y distinto del modelo que responde
    - El SDK solo decía "Error code: 429". Ahora el resultado dice qué cuota se acabó y su límite
    - Todos los casos del control son claros: falta probar el juez en respuestas dudosas. Y la fidelidad sale 1,00 porque este modelo copia los fragmentos casi literalmente

---

## Semana 11 · 4–10 ene 2027 (hecha el 27 dic)
- Horas: técnico _ h · algoritmos _ h · carrera _ h
- Hecho:
    - DocuChat `POST /ask`: el LLM responde solo con los 5 fragmentos numerados y cita `[n]`; si no está, responde `NOT_FOUND` y la API dice "I can't find this in the documents."
    - 10 preguntas a mano: 8/8 correctas con la página correcta y 2/2 trampas en las que se abstiene
    - Golden set de 30 preguntas sobre 3 papers (5 trampas) y eval v0: hit@5 25/25, cita la página 25/25, responde 25/25, se abstiene en 5/5 trampas
    - Revisión a mano: 18 respuestas completas, 6 a las que les falta un detalle y 1 que no responde (el generador de RAG) aunque las métricas la dan por buena
    - 137 tests en DocuChat
- Algoritmos (acumulado): _
- Candidaturas (acumulado): _ · Contactos (acumulado): _
- Qué falló y qué cambio la semana que viene:
    - `gemini-3.8-flash` estuvo caído (503 y timeouts). Un `/ask` atascado tardaba ~7 min en dar error; ahora hay un timeout de 30 s por intento y no se empieza ningún reintento pasados 90 s (~2 min como máximo)
    - La cuota gratuita de `gemini-3.6-flash` es de 20 peticiones al día: no da para un eval de 30. El eval se hizo con `gemini-3.1-flash-lite` y el resultado guarda el modelo
    - El 100 % dice que el golden set es fácil, no que el sistema sea bueno. Las métricas por página no miden si la respuesta es correcta: eso es la semana 12

---

## Semana 10 · 28 dic 2026 – 3 ene 2027 (hecha el 23 dic)
- Horas: técnico _ h · algoritmos _ h · carrera _ h
- Hecho:
    - DocuChat v0 (`projects/02-docuchat`): FastAPI + SQLAlchemy + pgvector. Subir, listar y borrar PDFs (los chunks se borran en cascada) y `/search` con documento, página y score
    - Probado con 3 papers de arXiv y un PDF de ejemplo: 223 chunks. 7 de 8 preguntas con la página correcta entre los 3 primeros; búsqueda en ~0,3 s
    - Índice HNSW visto en `EXPLAIN`. Con 20.000 vectores: de ~120 ms a 3–9 ms; recall@5 de 1,0 con datos agrupados y de 0,24 con vectores aleatorios
    - 79 tests (unitarios + integración contra pgvector, también en CI con un servicio de Postgres)
- Algoritmos (acumulado): _
- Candidaturas (acumulado): _ · Contactos (acumulado): _
- Qué falló y qué cambio la semana que viene:
    - El JOIN de la búsqueda con `documents` dejaba al planificador ordenar todas las filas en vez de usar HNSW (con pocas filas). Ahora los vecinos se buscan en una subconsulta y un test comprueba el plan de la consulta real
    - Un `.env` viejo en `projects/` tapaba la key del `.env` de la raíz. Ahora se cargan todos hacia arriba y gana el más cercano
    - La cuota gratuita (100 textos/min) hizo que el tercer PDF seguido necesitara los 5 reintentos. Para la semana 11: no re-embeber nada y pensar en la ingesta en segundo plano

---

## Semana 9 · 21–27 dic 2026 (hecha el 19 dic)
- Horas: técnico _ h · algoritmos _ h · carrera _ h
- Hecho:
    - API de la semana 2 en Docker: versiones fijadas, usuario no root, healthcheck; caché de capas comprobada (49 s → 4,8 s al cambiar solo el código)
    - Arreglados 2 bugs de la semana 2: PUT y DELETE de un id inexistente ahora dan 404
    - Docker Compose con API + PostgreSQL 16 con pgvector: `/db-check` da 503 con la BD parada; los datos sobreviven a `down` + `up`
    - Búsqueda por significado: 20 frases con `gemini-embedding-001` (768 d) en pgvector. Aciertos a 0,20–0,40 y fallos a 0,42–0,45 entre los 3 primeros
    - 48 tests (7 de integración contra pgvector real, cada uno en su propia base de datos temporal)
- Algoritmos (acumulado): _
- Candidaturas (acumulado): _ · Contactos (acumulado): _
- Qué falló y qué cambio la semana que viene:
    - Docker Desktop 4.0.0 ya no arrancaba en macOS 15.7; la semana se hizo con Colima. El 20 dic actualicé a Docker Desktop 4.103.0 y repetí todas las pruebas: mismo resultado
    - La capa gratuita de embeddings permite 100 textos por minuto: en DocuChat, guardar los embeddings y no recalcularlos en cada ejecución

---

## Semana 8 · 14–20 dic 2026
- Exam week, no code

---

## Semana 7 · 7–13 dic 2026
- Horas: técnico _ h · algoritmos _ h · carrera _ h
- Hecho:
    - CLI AI Assistant terminado: historial persistente con `--reset`, recorte seguro (sin partir rondas de herramientas), configuración validada con `pydantic-settings`
    - 41 tests sin API en CI; latencia medida (1,5 s sin herramientas, ~3 s con una ronda)
    - Pendiente: GIF de demo
- Algoritmos (acumulado): _
- Candidaturas (acumulado): _ · Contactos (acumulado): _
- Qué falló y qué cambio la semana que viene:

---

## Semana 6 · 30 nov – 6 dic 2026 (hecha el 9 dic)
- Horas: técnico _ h · algoritmos _ h · carrera _ h
- Hecho:
    - CLI AI Assistant: bucle de tool calling con 2 herramientas (`current_time`, `read_file` con guardrail de carpeta), modelos de respaldo y streaming
    - 21 tests con un LLM simulado (sin key ni red) y CI en GitHub Actions para `projects/`
    - Fallo real con Gemini: hay que devolver el `thought_signature` de cada tool call (si no, 400) y en streaming manda `index=None`; arreglado con tests de regresión
- Algoritmos (acumulado): _
- Candidaturas (acumulado): _ · Contactos (acumulado): _
- Qué falló y qué cambio la semana que viene:

---

## Semana 5 · 23–29 nov 2026
- Horas: más de las previstas (3,5 h técnico · 1 h algoritmos · 1 h carrera); no las medí
- Hecho:
    - Test de tareas por puesto: AI Engineer 5/5 · FDE 5/6 · ML Engineer 4/6 · Software Engineer 3/5
    - Nuevo plan semana a semana (Applied AI Engineering Roadmap)
    - Code Analyzer: salida validada con Pydantic + reintento con el error, y fallback de modelos cuando Gemini da 503/429
    - Comparación de temperaturas 0.2 vs 0.8 en 3 archivos: los bugs reales salen con las dos; las invenciones aparecen en lo que añade alrededor
    - Prompt library con 5 técnicas: few-shot fija el formato; JSON es la que más cambia el resultado
    - Carrera: 2 peticiones de feedback, 1 candidatura pendiente revisada y 2 ofertas apuntadas para la semana 6
- Algoritmos (acumulado): 2 (Contains Duplicate, Valid Anagram)
- Candidaturas (acumulado): 0 · Contactos (acumulado): 0
- Qué falló y qué cambio la semana que viene:
    - Gemini (`gemini-3.8-flash`) estuvo caído casi toda la semana (503/429). Cada ejecución la respondió un modelo de respaldo distinto y eso ensució la comparación de temperaturas. Para comparar, fijar un solo modelo.
    - La semana se me fue de horas junto con el máster. Medir las horas de verdad para ver si el plan es realista.
