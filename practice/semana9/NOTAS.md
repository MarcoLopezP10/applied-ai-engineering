# Week 9 notes

## Docker in five ideas

1. **Image.** A frozen recipe: a read-only file system (Python, libraries, my code) plus the command to start. Like a class.
2. **Container.** An image that is running: an isolated process with its own files and network. Like an object of that class. I can start several from one image and throw them away at any time.
3. **Volume.** A folder that Docker keeps outside the container. Deleting the container does not delete it, so the database lives there (`pgdata`). `docker compose down` keeps it; `docker compose down -v` deletes it.
4. **`db`, not `localhost`.** Inside a container, `localhost` is that same container. Compose puts the services on a private network where each one is found by its name, so the API connects to `db:5432`. From my Mac I use `localhost` and the published port.
5. **`requirements.txt` before the code.** Each Dockerfile line is a cached layer, and a change invalidates every layer after it. Dependencies change rarely and code changes often: copying `requirements.txt` and running `pip install` first means a code change only rebuilds the last layer, and `pip install` shows up as `CACHED`.

## Measured cosine distances

Model `gemini-embedding-001`, 768 dimensions, vectors normalized, 20 sentences. Lower is closer (0 = same direction).

> Measured on 19 Dec 2026 against the real Gemini API and pgvector (`uv run python practice/semana9/embeddings_demo.py "deporte con pelota" ...`). An earlier run computing `1 - a·b` with numpy gave exactly the same numbers.

| Question | 1st | 2nd | 3rd |
|---|---|---|---|
| deporte con pelota | 0.403 basketball ✅ | 0.433 **investment portfolio ❌** | 0.448 Real Madrid ✅ |
| comida típica española | 0.391 gazpacho ✅ | 0.393 paella ✅ | 0.430 rain in Spain ❌ |
| cómo no olvidar los medicamentos | 0.199 voice alarm for medication ✅ | 0.209 grandma forgets her pills ✅ | 0.434 more RAM ❌ |
| qué tiempo va a hacer | 0.281 rain tomorrow ✅ | 0.288 sunny in Madrid ✅ | 0.420 linear regression ❌ |

- **Typical hit:** 0.20-0.29 when the meaning is clear, up to about 0.40 when it is vague ("deporte con pelota", "comida típica").
- **Typical miss:** 0.42-0.55.
- **There is no universal threshold.** One miss (finance, 0.433) beat a hit (Real Madrid, 0.448).
- **The 3rd result can never be right** for 3 of the 4 questions: the corpus has only 2 sentences per topic.
- **Raw vectors are not unit length** (norm 0.574), so `embed` normalizes them, as Google's docs ask for `gemini-embedding-001` below 3072 dimensions.
- **Gemini's OpenAI-compatible endpoint sent `index: None`** for the first vector and `1` for the second. `embed` keeps the API order unless every item has an integer index.
- **Free tier limit: 100 texts per minute.** Every text in a batch counts, so one demo run (20 sentences + 4 questions) uses 24. Running it several times in a row returned `429 ... retry in 46.9s`. Gemini sends no `Retry-After` header, so the 1/2/4 s backoff gives up first: wait a minute and run again. `embed` honors `Retry-After` (capped at 60 s) for APIs that do send it.
