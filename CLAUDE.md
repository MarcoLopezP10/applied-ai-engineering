# Applied AI Engineering · cómo trabajar en este repo
- Es mi repo de aprendizaje. Plan: resources/applied-ai-engineering-roadmap.md.
  La guía de cada semana está en resources/semanas/semana-NN.md. La semana se
  hace con el comando `/semana` (.claude/commands/semana.md), que manda sobre
  cualquier otra instrucción de este archivo si chocan.
- Sigue la guía de la semana en curso y no adelantes semanas.
  El plan antiguo (resources/ai-engineer-roadmap-48weeks.md) es material de
  referencia técnica: úsalo cuando la semana diga "ver roadmap técnico".
- Reparto: tú escribes el código de la semana (con tests y calidad de portfolio);
  yo hago el reto de estudio. Tengo que poder defender el código en entrevistas,
  así que déjame en `estudio/` todo lo que necesito para entenderlo.
- `estudio/` es solo local: está en .gitignore y nunca se commitea ni se sube.
- Si ves algo mal o mejorable, dímelo claro aunque no te lo pida.
- Una rama por semana (semanaN-tema), commits pequeños en inglés con
  Conventional Commits (feat:, fix:, test:, docs:, refactor:, chore:) y PR al
  cerrar la semana.
- Al cerrar cada semana, el README general (raíz) se actualiza en el mismo PR,
  manteniendo su formato: badge de progreso (weeks N/48), cifras de At a glance
  (reales, nunca inventadas), Projects, hito del Roadmap y tabla Weekly
  progress (semana, tema, estado y PR). Detalles en el paso 3 de `/semana`.
- El repo es público: nada de empresas a las que aplico, estado de procesos,
  salarios, keys ni datos personales. El log solo lleva cifras.
- Python 3.11 con uv. Gemini con el SDK de OpenAI y GOOGLE_API_KEY en .env.
  Nunca subas .env.
