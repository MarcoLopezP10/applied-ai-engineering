# Demo of the CLI AI Assistant (projects/01-cli-ai-assistant).
# Regenerate from the repo root, with GOOGLE_API_KEY in .env:
#   vhs docs/demo.tape && docs/trim_waits.sh docs/demo.gif
# It calls the real Gemini API, so answers and timings change on every run.
# trim_waits.sh cuts every pause (mostly waits for the API) to 1.8 s so the GIF
# stays under 30 s. The real latency is in the project README.

Output docs/demo.gif

Require uv

Set Shell "bash"
Set FontSize 22
Set Width 1440
Set Height 800
Set Padding 32
Set Theme "Catppuccin Mocha"
Set WindowBar Colorful
Set TypingSpeed 25ms
Set Framerate 24

# Setup, not recorded: install dependencies, pin the fastest model so the demo
# stays short, and use a throwaway history file so it starts clean and never
# touches ~/.cli_assistant.
Hide
Type `export HISTORY_PATH=$(mktemp -d)/history.json MODELS='["gemini-flash-lite-latest"]' && uv sync -q --project projects/01-cli-ai-assistant && clear`
Enter
Sleep 5s
Show

Type "uv run --project projects/01-cli-ai-assistant assistant chat"
Sleep 400ms
Enter
Wait+Line@30s /You:\s*$/
Sleep 600ms

# 1. A normal question, no tools.
Type "What is tool calling, in one short sentence?"
Enter
Sleep 300ms
Wait+Line@90s /You:\s*$/
Sleep 1500ms

# 2. The model decides to call read_file.
Type "Summarize README.md in 2 short bullet points"
Enter
Sleep 300ms
Wait+Line@90s /You:\s*$/
Sleep 2500ms

# 3. Path outside the working directory: the guardrail refuses it.
Type "Use read_file to open ../../.env"
Enter
Sleep 300ms
Wait+Line@90s /You:\s*$/
Sleep 3500ms

Type "exit"
Enter
Sleep 500ms
