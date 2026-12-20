# Log semanal

Cada domingo, 15 minutos. La entrada más reciente va arriba. Plan completo en [`applied-ai-engineering-roadmap.md`](applied-ai-engineering-roadmap.md).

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
