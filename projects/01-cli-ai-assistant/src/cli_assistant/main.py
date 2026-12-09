"""Terminal AI assistant: `uv run assistant chat`."""

from typing import Annotated

import typer
from rich.console import Console

from cli_assistant.agent import ToolCall, respond
from cli_assistant.llm import MissingAPIKeyError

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


@app.callback()
def cli() -> None:
    """Terminal AI assistant with tools."""


@app.command()
def chat(
    stream: Annotated[bool, typer.Option(help="Show the answer while it is generated.")] = True,
) -> None:
    """Chat with the assistant. Type 'exit' to quit."""
    history = [{"role": "system", "content": SYSTEM_PROMPT}]
    console.print("[bold green]Assistant[/bold green] · type 'exit' to quit\n")
    while True:
        try:
            question = console.input("[bold]You:[/bold] ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question.lower() in EXIT_WORDS:
            break
        if not question:
            continue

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
        except MissingAPIKeyError as error:
            console.print(f"\n[red]{error}[/red]")
            raise typer.Exit(code=1) from error
        except RuntimeError as error:  # every model failed
            # Drop the question and any half-finished tool round, so the history stays valid
            del history[turn_start:]
            console.print(f"\n[red]{error}[/red]")
        console.print("\n")


if __name__ == "__main__":
    app()
