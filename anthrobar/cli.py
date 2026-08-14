"""AnthroBar command-line interface (Typer + Rich).

Commands:
    anthrobar setup     Securely store your Anthropic API key (local only)
    anthrobar           Show today's usage (alias for `status`)
    anthrobar status    Show today's usage: tokens + estimated cost
    anthrobar history   Show usage for the last 7 days
    anthrobar reset     Delete the stored API key

This module only handles input/output. All logic lives in core.py.
"""

from __future__ import annotations

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import __version__, core, storage, utils

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    help="Track your Anthropic (Claude) API usage and estimated costs. "
    "Your key is stored locally only.",
)
console = Console()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _err(message: str) -> None:
    console.print(f"[bold red]✗[/] {message}")


def _ok(message: str) -> None:
    console.print(f"[bold green]✓[/] {message}")


def _warn(message: str) -> None:
    console.print(f"[bold yellow]![/] {message}")


def _warn_unknown_models(summary: core.UsageSummary) -> None:
    """Tell the user when the price table didn't recognize a model, so they know
    which part of the estimate to distrust."""
    unknown = summary.unknown_models
    if not unknown:
        return
    _warn(
        "No price on file for: "
        + ", ".join(unknown)
        + f"\nEstimated at the top current rate, so the real cost is likely lower. "
        f"Update PRICING in anthrobar/utils.py (last updated "
        f"{utils.PRICING_LAST_UPDATED})."
    )


def _render_summary(summary: core.UsageSummary, title: str) -> None:
    """Render a totals panel for a usage window."""
    body = Table.grid(padding=(0, 2))
    body.add_column(justify="right", style="cyan")
    body.add_column(justify="right", style="white")

    body.add_row("Input tokens", utils.fmt_int(summary.input_tokens))
    body.add_row("Output tokens", utils.fmt_int(summary.output_tokens))
    if summary.cache_read_tokens or summary.cache_write_tokens:
        body.add_row("Cache read tokens", utils.fmt_int(summary.cache_read_tokens))
        body.add_row("Cache write tokens", utils.fmt_int(summary.cache_write_tokens))
    body.add_row("[bold]Total tokens[/]", f"[bold]{utils.fmt_int(summary.total_tokens)}[/]")
    body.add_row(
        "[bold]Estimated cost[/]",
        f"[bold green]{utils.fmt_usd(summary.estimated_cost)}[/]",
    )

    console.print(Panel(body, title=title, border_style="cyan", expand=False))
    console.print(
        f"[dim]Cost is estimated from a local price table "
        f"(updated {utils.PRICING_LAST_UPDATED}). Anthropic's Console is the "
        f"source of truth.[/dim]"
    )
    _warn_unknown_models(summary)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

@app.callback(invoke_without_command=True)
def _main(
    ctx: typer.Context,
    version: bool = typer.Option(
        False, "--version", "-v", help="Show version and exit."
    ),
) -> None:
    """Running `anthrobar` with no command shows today's usage (status)."""
    if version:
        console.print(f"AnthroBar {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        status()


@app.command()
def setup() -> None:
    """Securely store your Anthropic API key on THIS machine only.

    The key is saved to your OS keyring when available, or an owner-only (0600)
    file otherwise. It is sent over the network only to Anthropic's official
    API — never to anyone else.
    """
    console.print(
        Panel(
            Text.from_markup(
                "[bold]Where your key goes:[/]\n"
                "• Stored [bold]locally only[/] (OS keyring, or a 0600 file).\n"
                "• Sent [bold]only[/] to https://api.anthropic.com.\n"
                "• Never logged, never uploaded anywhere else.\n\n"
                "[yellow]Usage & cost reporting needs an ADMIN key "
                "(sk-ant-admin…).[/]\n"
                "Create one in the Anthropic Console → Settings → Admin keys."
            ),
            title="🔒 AnthroBar setup",
            border_style="green",
        )
    )

    # hide_input=True means the key is NOT echoed to the terminal as you type.
    api_key = typer.prompt("Paste your Anthropic API key", hide_input=True).strip()

    if not utils.is_admin_key(api_key) and utils.looks_like_anthropic_key(api_key):
        _warn(
            "This looks like a standard key, not an Admin key. It will be stored, "
            "but usage reporting will fail until you use an Admin key."
        )

    with console.status("Validating key with Anthropic…", spinner="dots"):
        try:
            result = core.save_api_key(api_key, validate=True)
        except ValueError as exc:
            _err(str(exc))
            raise typer.Exit(code=1)

    _ok(f"Key stored: [bold]{result['masked']}[/]")
    if result["backend"] == storage.BACKEND_KEYRING:
        _ok("Saved to your OS keyring (encrypted at rest). ")
    else:
        _warn(
            "No OS keyring available — saved to an owner-only (0600) file:\n"
            f"    {result['fallback_path']}\n"
            "This is less secure than a system keyring."
        )
    console.print(f"[dim]{result['validation_message']}[/dim]")
    console.print("\nRun [bold]anthrobar[/] to see today's usage.")


@app.command()
def status() -> None:
    """Show TODAY's usage: tokens used and estimated cost."""
    _show_usage(days=1, title="Today's usage")


@app.command()
def history() -> None:
    """Show a usage summary for the LAST 7 DAYS, day by day."""
    try:
        summary = core.get_usage(days=7)
    except core.NoKeyError as exc:
        _err(str(exc))
        raise typer.Exit(code=1)
    except Exception as exc:  # api.AnthroBarAPIError and friends
        _err(str(exc))
        raise typer.Exit(code=1)

    if not summary.days:
        _warn("No usage recorded in the last 7 days.")
        return

    table = Table(title="Usage — last 7 days", border_style="cyan", expand=False)
    table.add_column("Day", style="cyan")
    table.add_column("Input", justify="right")
    table.add_column("Output", justify="right")
    table.add_column("Total", justify="right", style="bold")
    table.add_column("Est. cost", justify="right", style="green")

    for day in summary.days:
        table.add_row(
            day.day,
            utils.fmt_int(day.input_tokens),
            utils.fmt_int(day.output_tokens),
            utils.fmt_int(day.total_tokens),
            utils.fmt_usd(day.estimated_cost()),
        )
    table.add_section()
    table.add_row(
        "[bold]TOTAL[/]",
        utils.fmt_int(summary.input_tokens),
        utils.fmt_int(summary.output_tokens),
        f"[bold]{utils.fmt_int(summary.total_tokens)}[/]",
        f"[bold]{utils.fmt_usd(summary.estimated_cost)}[/]",
    )
    console.print(table)
    console.print(
        f"[dim]Estimated from a local price table (updated "
        f"{utils.PRICING_LAST_UPDATED}). Anthropic's Console is authoritative.[/dim]"
    )
    _warn_unknown_models(summary)


@app.command()
def reset(
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Skip the confirmation prompt."
    )
) -> None:
    """Delete the stored API key from this machine."""
    st = core.key_status()
    if not st["present"]:
        _warn("No stored key found — nothing to remove.")
        return

    if not yes:
        confirm = typer.confirm(
            f"Remove the stored key ({st['masked']}) from {st['backend']}?"
        )
        if not confirm:
            console.print("Cancelled. Your key was left in place.")
            raise typer.Exit()

    removed = core.reset_api_key()
    if removed:
        _ok("Your API key has been removed from this machine.")
    else:
        _warn("Nothing was removed (the key may have already been deleted).")


# ---------------------------------------------------------------------------
# Shared usage renderer
# ---------------------------------------------------------------------------

def _show_usage(days: int, title: str) -> None:
    try:
        summary = core.get_usage(days=days)
    except core.NoKeyError as exc:
        _err(str(exc))
        raise typer.Exit(code=1)
    except Exception as exc:  # api.AnthroBarAPIError and friends
        _err(str(exc))
        raise typer.Exit(code=1)

    if summary.total_tokens == 0:
        _warn("No usage recorded yet for this period.")
        return
    _render_summary(summary, title)


if __name__ == "__main__":  # pragma: no cover
    app()
