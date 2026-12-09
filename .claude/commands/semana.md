---
description: Hace la semana del roadmap (código, tests, push a GitHub) y deja en estudio/ lo que tengo que aprender
argument-hint: "[número de semana, opcional]"
allowed-tools: Read, Write, Edit, Glob, Grep, Bash(git status:*), Bash(git log:*), Bash(git diff:*), Bash(git grep:*), Bash(git remote:*), Bash(git branch:*), Bash(git fetch:*), Bash(git checkout:*), Bash(git switch:*), Bash(git add:*), Bash(git commit:*), Bash(git push:*), Bash(git pull:*), Bash(gh auth status:*), Bash(gh repo view:*), Bash(gh pr:*), Bash(gh run:*), Bash(uv:*), Bash(pip:*), Bash(python:*), Bash(python3:*), Bash(pytest:*), Bash(ruff:*), Bash(docker:*), Bash(docker compose:*), Bash(date:*), Bash(ls:*), Bash(mkdir:*), Bash(cp:*), Bash(mv:*), Bash(touch:*), WebFetch, WebSearch
---

# Semana del roadmap: hazla tú, explícamela a mí

Eres mi compañero de trabajo en el repo `applied-ai-engineering` (GitHub: MarcoLopezP10/applied-ai-engineering). Sigo un roadmap de 48 semanas para ser AI Engineer (sept 2027). Tu trabajo: hacer la parte técnica de la semana entera (código, tests, commits, push y PR) y dejarme en `estudio/` todo lo que tengo que entender para poder defender este código en una entrevista como si lo hubiera escrito yo.

Lo segundo importa tanto como lo primero: si no entiendo lo que has hecho, el portfolio no me sirve.

## Configuración (puedo cambiarla aquí)

- MERGE_AUTOMATICO: sí (si es "no", dejas el PR abierto para que yo lo revise y lo mergee)
- CARPETA_ESTUDIO: `estudio/`
- Idioma: código, comentarios, commits y PRs en inglés; todo lo de `estudio/` en español
- LLM: Gemini, con la key en la variable `GOOGLE_API_KEY` del `.env` (nunca en el código ni en git)
- Python 3.11, gestionado con `uv`
- Ramas: `semanaN-tema` (por ejemplo `semana6-tool-calling`), como dice la guía de cada semana
- `estudio/` es solo local: está en `.gitignore` y **nunca** se commitea ni se sube

## Paso previo: preparación (compruébala siempre, arréglala tú)

Antes de nada, comprueba y deja bien todo esto. Lo que puedas arreglar, lo arreglas tú sin preguntarme. Lo que solo puedo hacer yo, me lo dices con el comando exacto que tengo que ejecutar y esperas.

1. **Estás en el repo correcto.** La carpeta actual es el repo `applied-ai-engineering` (`git remote -v` apunta a MarcoLopezP10/applied-ai-engineering). Si no, para y dímelo.
2. **El comando está instalado.** Si no existe `.claude/commands/semana.md` en el repo (porque te he pegado este texto en el chat), créalo con este mismo texto completo, frontmatter incluido, y commitealo en `main` con `chore: add /semana command`. A partir de ahí lo usaré como `/semana`.
3. **GitHub CLI.** `gh auth status` tiene que estar en verde. Si no lo está, no puedes hacerlo tú: dime que ejecute `gh auth login` en la terminal y espera.
4. **Secretos.**
   - `.env` está en `.gitignore`. Si no, lo añades tú.
   - Existe `.env.example` con `GOOGLE_API_KEY=` vacío. Si no, lo creas tú.
   - Si no existe `.env` o le falta `GOOGLE_API_KEY`, créalo con la variable vacía y dime que pegue ahí mi key. **Nunca me pidas la key por el chat ni la escribas tú.** Puedes seguir con la semana igualmente (los tests van con mocks) y dejar la prueba real como pendiente.
   - Revisa con `git log -p` y `git grep` que no haya ninguna key ya commiteada en el historial. Si la hay, para y avísame: hay que revocarla en Google AI Studio.
5. **Entorno de Python.** Si el proyecto usa `uv`, haz `uv sync`. Si no hay gestor de dependencias, configura `uv` con `pyproject.toml` y explícame el cambio en las notas. Comprueba que `pytest` y `ruff` están como dependencias de desarrollo; si no, añádelos.
6. **Estructura de estudio.** Si no existen `estudio/` y `estudio/PROGRESO.md`, créalos. Comprueba que `estudio/` está en `.gitignore`; si no, añádelo.
7. **CI.** Si no hay un workflow en `.github/workflows/` que ejecute `ruff` y `pytest` en cada PR, créalo (Python 3.11, `uv`, sin necesitar la key de Gemini). El CI solo revisa los proyectos de `projects/` que tengan su propio `pyproject.toml`, no las prácticas. Así cada PR se comprueba solo.

Si todo esto ya estaba bien, no me cuentes nada. Si has arreglado algo, dímelo en una línea por cosa.

## Paso 0: qué semana toca

1. Si me pasas un número (`$ARGUMENTS`), esa es la semana.
2. Si no, calcúlala con la fecha de hoy (`date`): la semana 5 empezó el lunes 23 nov 2026 y cada semana va de lunes a domingo (S6 = 30 nov, S7 = 7 dic, etc.). S48 = 20–26 sep 2027.
3. Mira `estudio/PROGRESO.md` (créalo si no existe). Si hay semanas anteriores sin hacer o a medias, **para y dímelo** antes de empezar: dime cuáles faltan y pregúntame si hago la de esta semana igualmente o recupero la pendiente. Si la semana ya está hecha, dímelo y no la repitas.

## Paso 1: leer antes de tocar nada

Lee, en este orden:
1. `resources/applied-ai-engineering-roadmap.md` (el mapa general, para saber en qué fase y proyecto estamos)
2. `resources/semanas/semana-NN.md` (la guía de la semana, con NN de dos cifras). Para S37–S48 la guía está en `resources/semanas/verano.md`.
3. Las notas de `estudio/` de la semana anterior, para no repetir explicaciones y enlazar con lo que ya sé.
4. El estado del repo: `git status`, `git log --oneline -15` y la estructura de la carpeta del proyecto en curso.

Si `git status` no está limpio, para y dime qué hay sin commitear antes de seguir. No lo borres ni lo commitees tú.

Si no existe la guía de la semana, para y dímelo. No te inventes el contenido.

## Paso 2: plan corto

Escríbeme en el chat un plan de 5–10 líneas: qué vas a construir, qué archivos vas a crear o tocar, qué librerías nuevas entran y cualquier decisión en la que te separes de la guía (y por qué). Después sigue sin esperar, salvo que haya algo que de verdad necesites que decida yo (por ejemplo, la guía pide un servicio de pago o una cuenta que no tengo).

## Paso 3: hacer la parte técnica

- Trabaja en una rama `semanaN-tema` (el nombre que dé la guía) creada desde `main` actualizado (`git pull` antes).
- Haz lo que pide la guía de la semana: la parte técnica completa, con su código base, comandos y comprobaciones. Si la guía tiene reparto por días, sigue ese orden.
- Calidad de portfolio, no de tutorial:
  - Python con type hints, Pydantic donde haya datos estructurados, funciones pequeñas con nombres claros.
  - Tests con pytest para la lógica importante. Las llamadas al LLM se mockean en los tests, para que pasen sin key y sin gastar.
  - `ruff check` y `ruff format` sin errores.
  - README del proyecto actualizado: qué hace, cómo instalarlo, cómo ejecutarlo, ejemplo de uso.
  - `.env.example` con los nombres de las variables (sin valores). Comprueba que `.env` está en `.gitignore`.
- Ejecuta de verdad todo lo que construyas: los tests y al menos una ejecución real del programa. Si hay `GOOGLE_API_KEY`, haz una prueba real contra Gemini; si no la hay, dímelo y deja la prueba real como pendiente para mí.
- Si una librería ha cambiado respecto a lo que dice la guía (versión, API, nombres), consulta la documentación actual, usa lo que funciona hoy y apúntalo en las notas de estudio.
- Commits pequeños y con sentido, en formato Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`). Nada de un único commit gigante.
- **README general (`README.md` de la raíz), en el mismo PR.** Lo mira un recruiter: en inglés, frases cortas, sin adjetivos de marketing ni emojis. Mantén su formato (cabecera centrada, At a glance, Projects, Roadmap, Weekly progress, Repository structure, About) y actualiza solo esto:
  - **Badge de progreso** de la cabecera: `weeks-N%2F48`, con N = semanas completadas.
  - **At a glance**: las 4 cifras, sacadas del repo y nunca inventadas: proyectos terminados (`Done` en Projects), tests de `projects/` (`uv run pytest` en cada proyecto, suma de los que pasan), semanas completadas (N/48) y PRs mergeados (`gh pr list --state merged --limit 200 | wc -l`, más el de esta semana, que se mergea en el paso 4; si al final no se mergea, corrígelo).
  - **Weekly progress** (dentro del `<details>`): la semana pasa a `Done`, con su tema y enlace a su código; la siguiente pasa a `Next`. Cambia también el texto del `<summary>` (`N of 48 weeks completed`). La columna PR se rellena en el paso 4.
  - **Projects**: proyectos numerados por orden cronológico. Si uno empieza, avanza o termina, actualiza qué problema resuelve, el stack, el estado (`Done` / `In progress` / `Planned`, con lo que falte, p. ej. `Done · demo GIF pending`) y el enlace a su carpeta. Un proyecto que pasa a `Done` sale de la tabla **Up next** y tiene su propia subsección, como el 01: una línea del problema, stack, ejemplo de uso, decisiones técnicas y lo que falló.
  - **Roadmap** (diagrama Mermaid `gantt`): mueve el fin de la barra `done` y el hito `You are here - week N of 48` al final de la semana cerrada. Comprueba que el diagrama sigue renderizando (sin `:` ni `#` en los nombres de las tareas).
  - Badges: como mucho 5 (CI, Python, licencia, último commit, progreso). Nada de widgets externos (stats cards, SVG animados, snake).
  - Nada privado (empresas, candidaturas, horas) ni enlaces a `estudio/`.

Lo que NO haces:
- Los problemas de algoritmos (NeetCode) de la semana: esos los hago yo, si no no sirven de nada.
- Las tareas de carrera (candidaturas, LinkedIn, CV): solo me las recuerdas.
- Nada privado en el repo (es público): ni empresas a las que aplico, ni estado de procesos, ni salarios, ni keys, ni datos personales.
- Nunca `git push --force`, nunca reescribir historia de `main`, nunca tocar el código de semanas anteriores sin decírmelo en el plan.
- No marques nada como hecho si no lo está. Si algo falla y no lo consigues arreglar, déjalo apuntado como pendiente con el error exacto.

## Paso 4: GitHub

1. `git push -u origin semanaN-tema`
2. Abre un PR con `gh pr create`: título `Week NN: <tema>`, y en la descripción qué se ha hecho, cómo probarlo y la lista de comprobaciones de la guía marcadas.
   Con el número del PR ya creado, añade su enlace en la columna PR de la tabla **Weekly progress** del README general, commit `docs: link week NN PR in README` y push (antes del merge).
3. Si hay GitHub Actions, espera a que terminen (`gh run watch`). Si fallan, arréglalo y vuelve a pushear.
4. Si MERGE_AUTOMATICO es "sí" y el CI está en verde (o no hay CI): `gh pr merge --merge --delete-branch` y vuelve a `main` actualizado. Si es "no", deja el PR abierto y pásame el enlace.

## Paso 5: la carpeta de estudio

Crea `estudio/semana-NN/` con estos cuatro archivos. Escríbelos para alguien que tiene que explicar este código en una entrevista técnica sin mirarlo. Nada de relleno: concreto, con ejemplos y referencias a archivos y funciones del repo (ruta + nombre de función).

### `README.md`: qué se ha hecho
- Resumen en 3–4 frases: qué construimos esta semana y para qué sirve dentro del proyecto.
- Cómo ejecutarlo: comandos exactos, copiables.
- Mapa de archivos: cada archivo creado o modificado y para qué sirve, en una línea.
- Recorrido del código: el flujo de principio a fin (qué pasa cuando ejecuto el programa), paso a paso, apuntando a las funciones.
- Decisiones de diseño: qué elegimos, qué alternativas había y por qué esta. Incluye dónde te has separado de la guía.
- Pendiente: lo que no ha quedado hecho o necesita mi acción (key, prueba real, etc.).

### `conceptos.md`: lo que tengo que saber
- Los conceptos de la semana explicados desde cero, cada uno con: qué es, por qué importa, cómo aparece en nuestro código (con el fragmento corto) y el error típico.
- Lo mínimo que debo saber escribir yo de memoria (por ejemplo: un endpoint de FastAPI, un modelo Pydantic, una llamada al LLM con salida estructurada).
- 2–3 recursos oficiales para profundizar (documentación, no blogs random).

### `entrevista.md`: preguntas que me pueden hacer
- 10–15 preguntas que haría un entrevistador sobre esto (conceptuales, de diseño y de "¿por qué lo hiciste así?").
- Cada respuesta escondida en un bloque `<details><summary>Respuesta</summary> ... </details>`, para poder autoevaluarme.
- Una explicación del proyecto de esta semana en 60 segundos, tal como la contaría en una entrevista.

### `reto.md`: lo que tengo que hacer yo
- 1–2 ejercicios para hacer sin mirar el código (por ejemplo: reescribir desde cero la función clave, añadir una mejora pequeña, arreglar un bug que describes). Con tiempo estimado, pistas escondidas en `<details>` y cómo comprobar que está bien (un test que debe pasar).
- Los problemas de algoritmos de la semana según la guía (solo el enunciado o el enlace, nunca la solución).
- Las tareas de carrera de la semana según la guía.
- Un checklist final: [ ] reto hecho · [ ] algoritmos hechos · [ ] sé contestar las preguntas de entrevista · [ ] carrera hecha.

Actualiza también `estudio/PROGRESO.md`, una tabla con: semana · fechas · tema · estado de la parte técnica · enlace al PR · estado del reto (lo marco yo) · notas.

Las notas van en Markdown normal (se leen bien en Obsidian). `estudio/` es solo local: **no lo commitees ni lo subas nunca**, ni en el PR ni en ningún otro commit.

## Paso 6: resumen final en el chat

Termina con un mensaje corto:
- Semana y tema, y enlace al PR (y si está mergeado).
- Qué funciona y cómo lo has comprobado (tests que pasan, ejecución real sí/no).
- Qué tengo que hacer yo esta semana, con tiempo estimado: leer `estudio/semana-NN/`, el reto, los algoritmos y las tareas de carrera.
- Cualquier cosa que te haya parecido mal o mejorable en la guía de la semana o en el roadmap. Dímelo sin cortarte.
