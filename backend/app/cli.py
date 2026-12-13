import json

import typer

app = typer.Typer(help="Local LLM Wiki", no_args_is_help=True)
SOURCES = ["confluence", "jira", "servicenow", "teams"]


@app.command("db-init")
def db_init():
    """Create tables/indexes (idempotent)."""
    from .db import init_db
    init_db()
    typer.echo("database ready")


@app.command()
def check():
    """Verify DB, Confluence, Jira, ServiceNow and Claude credentials (prints no secrets)."""
    from .doctor import run_checks
    failed = 0
    for name, ok, msg in run_checks():
        typer.secho(f"{'OK  ' if ok else 'FAIL'} {name:<11} {msg}", fg="green" if ok else "red")
        failed += not ok
    raise typer.Exit(1 if failed else 0)


@app.command()
def sync(source: str = typer.Argument("all", help=f"all | {' | '.join(SOURCES)}"),
         full: bool = typer.Option(False, help="ignore the saved cursor and re-read everything")):
    """Pull raw documents from sources into Postgres."""
    from .config import sources_config
    from .ingest import sync as do_sync
    names = SOURCES if source == "all" else [source]
    for name in names:
        if not sources_config().get(name, {}).get("enabled", True):
            typer.echo(f"{name}: disabled, skipping")
            continue
        typer.echo(f"{name}: syncing ...")
        try:
            typer.echo(f"{name}: {do_sync(name, full=full, echo=typer.echo)}")
        except Exception as exc:
            typer.secho(f"{name}: FAILED - {exc}", fg="red")


@app.command()
def compile(limit: int = typer.Option(20, help="max documents to compile in this run"),
            source: str = typer.Option(None, help="only this source"),
            retry_failed: bool = typer.Option(False, help="also retry documents that failed before")):
    """Compile pending raw documents into wiki pages with Claude."""
    from .compiler import compile_pending
    n = compile_pending(limit=limit, source=source, retry_failed=retry_failed, echo=typer.echo)
    typer.echo(f"compiled {n} document(s)")


@app.command()
def ask(question: str):
    """Ask the wiki a question."""
    from .qa import ask as do_ask
    out = do_ask(question)
    typer.echo(out["answer"])
    typer.echo("\nPages: " + ", ".join(p["slug"] for p in out["pages"]))


@app.command()
def lint():
    """Health check: orphans, missing pages, failed/pending documents."""
    from .maintenance import lint as do_lint
    typer.echo(json.dumps(do_lint(), indent=2, default=str, ensure_ascii=False))


@app.command()
def export():
    """Export the wiki to ./wiki as markdown (open it with Obsidian if you like)."""
    from .maintenance import export_markdown
    typer.echo(f"exported {export_markdown()} page(s) to wiki/")


@app.command()
def schedule(interval: int = typer.Option(3600, help="seconds between runs"),
             compile_limit: int = typer.Option(20, help="max documents compiled per run")):
    """Run sync (all sources) + compile + export forever, every INTERVAL seconds."""
    import time
    from datetime import datetime
    while True:
        typer.echo(f"=== run started {datetime.now():%Y-%m-%d %H:%M:%S} ===")
        try:
            sync("all", full=False)
            compile(limit=compile_limit, source=None, retry_failed=False)
            export()
        except Exception as exc:  # never let one bad run kill the scheduler
            typer.secho(f"run failed: {exc}", fg="red")
        typer.echo(f"=== next run in {interval}s ===")
        time.sleep(interval)


@app.command()
def serve(host: str = "127.0.0.1", port: int = 8000, reload: bool = False):
    """Run the API server."""
    import uvicorn
    uvicorn.run("app.api:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    app()
