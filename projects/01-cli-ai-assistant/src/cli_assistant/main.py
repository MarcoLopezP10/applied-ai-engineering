"""Terminal AI assistant: `uv run assistant chat`."""

from typing import Annotated

import typer
from pydantic import ValidationError
from rich.console import Console

from cli_assistant import history as hist
from cli_assistant.agent import ToolCall, respond
from cli_assistant.config import Settings, get_settings

app = typer.Typer(help="Terminal AI assistant with tools.", no_args_is_help=True)
console = Console()

SYSTEM_PROMPT = (
    "You are a helpful, concise assistant for an engineering student. "
    "Answer in the user's language. Use the tools when you need them and never "
    "make up the content of a file."
)
EXIT_WORDS = {"exit", "quit", "salir"}


def show_tool(call: ToolCall) -> None:
    console.print(f"\n[dim]→ {call.name}({call.arguments})[/dim]")


def load_settings() -> Settings:
    """Fail at startup with a clear message, not with an odd error mid-conversation."""
    try:
        return get_settings()
    except ValidationError as error:
        missing = ", ".join(str(e["loc"][0]).upper() for e in error.errors())
        console.print(
            f"[red]Invalid or missing configuration: {missing}.[/red]\n"
            "Add GOOGLE_API_KEY to the .env file at the repo root (see .env.example)."
        )
        raise typer.Exit(code=1) from None


@app.callback()
def cli() -> None:
    """Terminal AI assistant with tools."""


@app.command()
def chat(
    stream: Annotated[bool, typer.Option(help="Show the answer while it is generated.")] = True,
    reset: Annotated[bool, typer.Option("--reset", help="Start a new conversation.")] = False,
) -> None:
    """Chat with the assistant. The conversation is kept between sessions."""
    settings = load_settings()
    if reset:
        hist.clear(settings.history_path)
    history = hist.load(settings.history_path, SYSTEM_PROMPT)

    resumed = len(history) - 1
    note = f" · resuming {resumed} messages (--reset to start over)" if resumed else ""
    console.print(f"[bold green]Assistant[/bold green] · type 'exit' to quit{note}\n")

    while True:
        try:
            question = console.input("[bold]You:[/bold] ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question.lower() in EXIT_WORDS:
            break
        if not question:
            continue

        # Keep the context bounded; the cut never splits a tool round
        history = hist.trim(history, settings.max_history_messages)
        turn_start = len(history)
        history.append({"role": "user", "content": question})
        console.print("[bold blue]Assistant:[/bold blue] ", end="")
        try:
            respond(
                history,
                stream=stream,
                on_text=lambda text: console.print(text, end="", markup=False),
                on_tool=show_tool,
            )
        except RuntimeError as error:  # every model failed
            # Drop the question and any half-finished tool round, so the history stays valid
            del history[turn_start:]
            console.print(f"\n[red]{error}[/red]")
        hist.save(settings.history_path, history)
        console.print("\n")


if __name__ == "__main__":
    app()
