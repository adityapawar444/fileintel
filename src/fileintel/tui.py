from __future__ import annotations

import asyncio
import contextlib
import io
import os
import queue
import threading
from dataclasses import dataclass

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import Button, Checkbox, Footer, Header, Input, Log, Select, Static

from fileintel.cli import main as cli_main


@dataclass(frozen=True)
class CommandSpec:
    name: str
    requires_path: bool


COMMANDS: list[CommandSpec] = [
    CommandSpec("scan", True),
    CommandSpec("large", True),
    CommandSpec("orphans", True),
    CommandSpec("types", True),
    CommandSpec("env", False),
    CommandSpec("doctor", False),
]


class FileIntelTUI(App[None]):
    CSS = """
    Screen {
        background: #0f1419;
        color: #e6e1dc;
    }

    #app {
        height: 100%;
    }

    .panel {
        border: solid #2b3137;
        padding: 1 2;
        margin: 1 2;
        background: #151b22;
    }

    .row {
        height: auto;
        margin-bottom: 1;
    }

    .label {
        width: 24;
        color: #a7b0ba;
    }

    Input, Select {
        background: #0f1419;
        color: #e6e1dc;
        border: solid #2b3137;
    }

    Button {
        margin-right: 1;
    }

    Log {
        height: 1fr;
        background: #0b0f14;
        border: solid #2b3137;
    }
    """

    BINDINGS = [
        ("ctrl+r", "run", "Run"),
        ("ctrl+l", "clear", "Clear"),
        ("ctrl+q", "quit", "Quit"),
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        with Container(id="app"):
            with Vertical(classes="panel"):
                with Horizontal(classes="row"):
                    yield Static("Command", classes="label")
                    yield Select(
                        options=[(spec.name, spec.name) for spec in COMMANDS],
                        value="scan",
                        id="command",
                    )
                with Horizontal(classes="row"):
                    yield Static("Path", classes="label")
                    yield Input(value=".", id="path", placeholder="/path/to/scan")
                with Horizontal(classes="row"):
                    yield Static("Flags", classes="label")
                    yield Checkbox("Allow host access", id="allow_host")
                    yield Checkbox("Include system", id="include_system")
                    yield Checkbox("Follow symlinks", id="follow_symlinks")
                with Horizontal(classes="row"):
                    yield Static("Output", classes="label")
                    yield Select(
                        options=[("text", "text"), ("json", "json")],
                        value="text",
                        id="output",
                    )
                with Horizontal(classes="row"):
                    yield Static("Large/Orphans", classes="label")
                    yield Input(value="104857600", id="min_size", placeholder="min-size bytes")
                    yield Input(value="50", id="top_n", placeholder="top-n")
                with Horizontal(classes="row"):
                    yield Static("Orphans", classes="label")
                    yield Input(value="", id="not_accessed_days", placeholder="not-accessed-days")
                    yield Input(value="180", id="not_modified_days", placeholder="not-modified-days")
                with Horizontal(classes="row"):
                    yield Button("Run", id="run", variant="success")
                    yield Button("Clear", id="clear", variant="default")
            yield Log(id="log", highlight=False)
        yield Footer()

    def on_mount(self) -> None:
        self._sync_fields()
        self.query_one("#path", Input).focus()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "command":
            self._sync_fields()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "run":
            await self.action_run()
        elif event.button.id == "clear":
            self.action_clear()

    async def action_run(self) -> None:
        await self._run_command()

    def action_clear(self) -> None:
        self._log().clear()

    def _log(self) -> Log:
        return self.query_one("#log", Log)

    def _sync_fields(self) -> None:
        command = self._command_value()
        requires_path = next((spec.requires_path for spec in COMMANDS if spec.name == command), True)
        path_input = self.query_one("#path", Input)
        allow_host = self.query_one("#allow_host", Checkbox)
        include_system = self.query_one("#include_system", Checkbox)
        follow_symlinks = self.query_one("#follow_symlinks", Checkbox)
        output_select = self.query_one("#output", Select)
        min_size = self.query_one("#min_size", Input)
        top_n = self.query_one("#top_n", Input)
        not_accessed = self.query_one("#not_accessed_days", Input)
        not_modified = self.query_one("#not_modified_days", Input)

        path_input.disabled = not requires_path
        allow_host.disabled = not requires_path
        include_system.disabled = not requires_path
        output_select.disabled = not requires_path

        follow_symlinks.disabled = command != "scan"
        min_size.disabled = command not in {"large", "orphans"}
        top_n.disabled = command != "large"
        not_accessed.disabled = command != "orphans"
        not_modified.disabled = command != "orphans"

    def _command_value(self) -> str:
        select = self.query_one("#command", Select)
        return str(select.value or "scan")

    async def _run_command(self) -> None:
        argv = self._build_argv()
        if argv is None:
            return
        self._log().write(f"$ fileintel {' '.join(argv)}")
        output_queue: queue.Queue[str] = queue.Queue()
        done = threading.Event()
        exit_code_holder: list[int] = []

        thread = threading.Thread(
            target=_run_cli_stream,
            args=(argv, output_queue, done, exit_code_holder),
            daemon=True,
        )
        thread.start()

        while not done.is_set() or not output_queue.empty():
            while True:
                try:
                    line = output_queue.get_nowait()
                except queue.Empty:
                    break
                else:
                    self._log().write(line)
            await asyncio.sleep(0.1)

        exit_code = exit_code_holder[0] if exit_code_holder else 1
        self._log().write(f"Exit code: {exit_code}")

    def _build_argv(self) -> list[str] | None:
        command = self._command_value()
        argv: list[str] = [command]
        if command in {"scan", "large", "orphans", "types"}:
            path_value = self.query_one("#path", Input).value.strip()
            if not path_value:
                self._log().write("error: path is required")
                return None
            argv.append(path_value)
            if self.query_one("#allow_host", Checkbox).value:
                argv.append("--allow-host-access")
            if self.query_one("#include_system", Checkbox).value:
                argv.append("--include-system")
            output_value = self.query_one("#output", Select).value
            if output_value:
                argv.extend(["--output", str(output_value)])

            if command == "scan":
                if self.query_one("#follow_symlinks", Checkbox).value:
                    argv.append("--follow-symlinks")
            elif command == "large":
                if not _append_int_arg(self, argv, "--min-size", "#min_size"):
                    return None
                if not _append_int_arg(self, argv, "--top-n", "#top_n"):
                    return None
            elif command == "orphans":
                if not _append_int_arg(self, argv, "--not-accessed-days", "#not_accessed_days"):
                    return None
                if not _append_int_arg(self, argv, "--not-modified-days", "#not_modified_days"):
                    return None
                if not _append_int_arg(self, argv, "--min-size", "#min_size"):
                    return None
        return argv


def _append_int_arg(app: FileIntelTUI, argv: list[str], flag: str, selector: str) -> bool:
    value = app.query_one(selector, Input).value.strip()
    if not value:
        return True
    try:
        int(value)
    except ValueError:
        app._log().write(f"error: invalid integer for {flag}: {value}")
        return False
    argv.extend([flag, value])
    return True


class _QueueWriter(io.TextIOBase):
    def __init__(self, sink: queue.Queue[str]) -> None:
        self._sink = sink
        self._buffer = ""

    def write(self, text: str) -> int:
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self._sink.put(line)
        return len(text)

    def flush(self) -> None:
        if self._buffer:
            self._sink.put(self._buffer)
            self._buffer = ""


def _run_cli_stream(
    argv: list[str],
    output_queue: queue.Queue[str],
    done: threading.Event,
    exit_code_holder: list[int],
) -> None:
    stdout = _QueueWriter(output_queue)
    stderr = _QueueWriter(output_queue)
    prior_no_color = os.environ.get("NO_COLOR")
    os.environ["NO_COLOR"] = "1"
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exit_code = int(cli_main(argv))
    finally:
        stdout.flush()
        stderr.flush()
        if prior_no_color is None:
            os.environ.pop("NO_COLOR", None)
        else:
            os.environ["NO_COLOR"] = prior_no_color
        exit_code_holder.append(exit_code)
        done.set()


def main() -> int:
    FileIntelTUI().run()
    return 0
