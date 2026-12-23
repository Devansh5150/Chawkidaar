import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.console import Console
from rich.markup import escape

from chawkidaar.agents import AgentError
from chawkidaar.cli.doctor import run_doctor
from chawkidaar.cli.project import load_project_config, write_config
from chawkidaar.config import ConfigError, ProjectConfig
from chawkidaar.loops.events import EventBus, LoopEvent
from chawkidaar.loops.runner import RunError, TaskRunner
from chawkidaar.loops.runs import RunLock, RunStore
from chawkidaar.loops.verifier import Verifier
from chawkidaar.loops.watch import Watcher
from chawkidaar.loops.workspace import WorkspaceError, git
from chawkidaar.telegram import TelegramBot, TelegramError, TelegramNotifier

app = typer.Typer(
    name="chawkidaar",
    help="Gives a task to a coding agent, checks the work, and asks you first.",
    add_completion=False,
    no_args_is_help=True,
)
console = Console()

ProjectOption = Annotated[
    Path, typer.Option("--project", "-C", help="Project folder.", file_okay=False)
]
SAID = {
    "LoopStarted": "Agent is working",
    "VerificationStarted": "Running the checks",
    "VerificationPassed": "Checks passed",
    "VerificationFailed": "A check failed",
}


def stop(message: str) -> typer.Exit:
    """Print a problem and leave with an error code."""
    console.print(f"[bold yellow]{escape(message)}[/bold yellow]")
    return typer.Exit(1)


def settings(project: Path) -> ProjectConfig:
    try:
        return load_project_config(project)
    except ConfigError as err:
        raise stop(str(err)) from None


def prepare(
    project: Path, config: ProjectConfig
) -> tuple[TaskRunner, Optional[TelegramBot]]:
    """A runner that reports here, and to Telegram if that is switched on."""
    bus = EventBus()
    runner = TaskRunner(project, config, bus)

    def on_event(event: LoopEvent) -> None:
        if event.event_type in SAID:
            console.print(f"[dim]{SAID[event.event_type]}...[/dim]")

    bus.subscribe(None, on_event)
    bot = None
    if config.telegram.enabled:
        bot = TelegramBot(config.telegram)
        TelegramNotifier(bot, lambda: asdict(runner.record)).attach(bus)
    return runner, bot


def show_waiting(runner: TaskRunner) -> None:
    record = runner.record
    console.print(f"\n[bold]Ready for you:[/bold] {escape(record.task)}")
    console.print(escape(record.checks))
    for line in record.changes:
        console.print("  " + escape(line))
    console.print(f"\nLook at it in {escape(str(runner.workspace().path))}")


def show_decision(runner: TaskRunner, approved: bool) -> None:
    if approved:
        branch = runner.workspace().branch
        console.print(f"[bold green]Approved.[/bold green] It is on {branch}.")
        console.print(f"To take it into your code: git merge {branch}")
    else:
        console.print("Rejected. The copy is gone and your code was never touched.")


def wait_for_you(runner: TaskRunner, bot: Optional[TelegramBot]) -> None:
    where = "Press a button in Telegram, or use" if bot else "In another window, use"
    console.print(f"{where} 'chawkidaar approve' or 'chawkidaar reject'.")
    console.print("[dim]Ctrl+C stops waiting. The run stays where it is.[/dim]")
    try:
        answer = runner.wait(*([bot.decision] if bot else []))
    except KeyboardInterrupt:
        console.print("\nStill waiting for you. Approve or reject it any time.")
        return
    show_decision(runner, answer)


@app.command()
def init(project: ProjectOption = Path(".")):
    """Write chawkidaar.yaml, with checks that suit the project."""
    try:
        path = write_config(project.resolve())
    except FileExistsError:
        raise stop("There is already a chawkidaar.yaml here.") from None
    console.print(f"Wrote {escape(str(path))}. Look it over before the first run.")


@app.command()
def run(
    task: Annotated[str, typer.Argument(help="What the agent should do.")],
    project: ProjectOption = Path("."),
    wait: Annotated[bool, typer.Option(help="Wait for your decision.")] = True,
):
    """Give a task to the agent, check the work, and ask you."""
    project = project.resolve()
    config = settings(project)
    lock = RunLock(project)
    if not lock.acquire():
        raise stop("Another run is busy with this project.")
    try:
        runner, bot = prepare(project, config)
        try:
            if git(project, "status", "--porcelain", "--untracked-files=no"):
                console.print("[dim]The agent won't see your uncommitted work.[/dim]")
            ready = runner.run(task)
        except (AgentError, RunError, WorkspaceError) as err:
            raise stop(str(err)) from None
        except KeyboardInterrupt:
            raise stop("Stopped. Your code was not touched.") from None
        if not ready:
            console.print(escape(runner.report.failure[-3000:]))
            if runner.workspace().path.exists():
                console.print(
                    f"\nThe work so far: {escape(str(runner.workspace().path))}"
                    "\nIt goes away with 'chawkidaar reject' or the next run."
                )
            raise stop(runner.record.reason)
        show_waiting(runner)
        if wait:
            wait_for_you(runner, bot)
    finally:
        lock.release()


@app.command()
def resume(project: ProjectOption = Path(".")):
    """Go back to waiting for a decision, for example after a restart."""
    project = project.resolve()
    lock = RunLock(project)
    if not lock.acquire():
        raise stop("Another run is busy with this project.")
    try:
        runner, bot = prepare(project, settings(project))
        if not runner.record or runner.record.status != "waiting":
            raise stop("Nothing is waiting for a decision.")
        show_waiting(runner)
        wait_for_you(runner, bot)
    finally:
        lock.release()


def decide(project: Path, approved: bool) -> None:
    project = project.resolve()
    record = RunStore(project).load()
    if not record or record.status not in ("waiting", "failed", "running"):
        raise stop("Nothing is waiting for a decision.")
    lock = RunLock(project)
    if not lock.acquire():
        if record.status != "waiting":
            raise stop("The agent is still working.")
        RunStore(project).decide(record.run_id, approved)
        console.print("Passed on to the window that is waiting.")
        return
    try:
        runner, _ = prepare(project, settings(project))
        if record.status == "waiting":
            runner.finish(approved)
            show_decision(runner, approved)
        elif approved:
            raise stop("That run failed its checks, so it can't be approved.")
        else:
            runner.discard_failed()
            console.print("Cleared the failed run.")
    except (RunError, WorkspaceError) as err:
        raise stop(str(err)) from None
    finally:
        lock.release()


@app.command()
def approve(project: ProjectOption = Path(".")):
    """Keep the work, as a commit on its own branch."""
    decide(project, True)


@app.command()
def reject(project: ProjectOption = Path(".")):
    """Throw the work away."""
    decide(project, False)


@app.command()
def status(project: ProjectOption = Path(".")):
    """Show the last run."""
    record = RunStore(project.resolve()).load()
    if not record:
        console.print('No runs yet. Try: chawkidaar run "your task"')
        return
    console.print(f"[bold]{escape(record.task)}[/bold]")
    console.print(f"{record.status}, attempt {record.attempts}")
    for line in (record.checks, record.reason):
        if line:
            console.print(escape(line))


@app.command()
def start(
    project: ProjectOption = Path("."),
    every: Annotated[int, typer.Option(min=10, help="Seconds between checks.")] = 300,
    once: Annotated[bool, typer.Option("--once", help="Check once.")] = False,
):
    """Keep watch: run the checks regularly and say when they break."""
    project = project.resolve()
    config = settings(project)
    verifier = Verifier(config.verification, config.agent.timeout_seconds)
    if not verifier.checks:
        raise stop("There are no checks to run. Add them to chawkidaar.yaml.")
    bot = TelegramBot(config.telegram) if config.telegram.enabled else None

    def tell(message: str) -> None:
        console.print(escape(f"[{time.strftime('%H:%M')}] {message}"))
        if bot:
            try:
                bot.send(f"{config.project.name}: {message}")
            except TelegramError as err:
                console.print(escape(str(err)))

    watcher = Watcher(project, verifier, tell)
    try:
        while True:
            good = watcher.check()
            if once:
                raise typer.Exit(0 if good else 1)
            time.sleep(every)
    except KeyboardInterrupt:
        console.print("\nStopped watching.")


@app.command("telegram-test")
def telegram_test(project: ProjectOption = Path(".")):
    """Send a test message to your Telegram chat."""
    config = settings(project.resolve())
    if not config.telegram.enabled:
        raise stop("Telegram is off. Set CHAWKIDAAR_TELEGRAM_ENABLED=true in .env.")
    try:
        TelegramBot(config.telegram).send("Chawkidaar can reach you here.")
    except TelegramError as err:
        raise stop(str(err)) from None
    console.print("Sent. Look at Telegram.")


@app.command()
def doctor():
    """Run environment and dependency diagnostic checks."""
    run_doctor()


if __name__ == "__main__":
    # Windows consoles may not use UTF-8, and agents write what they like.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    app()
