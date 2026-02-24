from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

try:
    from rich.console import Console
    from rich.live import Live
    from rich.panel import Panel
    from rich.table import Table

    _RICH_AVAILABLE = True
except Exception:
    _RICH_AVAILABLE = False


_PHASE_LABELS = {
    "scan": "Metadata Scan",
    "hash-partial": "Partial Hashing",
    "hash-full": "Full Hashing",
}


@dataclass
class _PhaseState:
    label: str
    started_at: float
    processed: int = 0
    total: int | None = None
    status: str | None = None
    done: bool = False


class PhaseCounter:
    """Thread-safe increment handle used by worker threads."""

    def __init__(self, reporter: ProgressReporter, phase: str) -> None:
        self._reporter = reporter
        self._phase = phase

    def increment(self, step: int = 1) -> None:
        self._reporter.increment(self._phase, step=step)


class ProgressReporter:
    def __init__(
        self,
        interval_seconds: float = 0.4,
        stream: TextIO | None = None,
        *,
        enabled: bool = True,
        verbose: bool = False,
    ) -> None:
        self.interval_seconds = interval_seconds
        self.stream = stream or sys.stderr
        self.enabled = enabled
        self.verbose = verbose

        self._lock = threading.Lock()
        self._phases: dict[str, _PhaseState] = {}
        self._phase_order: list[str] = []
        self._current_phase: str | None = None
        self._active_large_files: set[str] = set()
        self._last_render = 0.0
        self._last_line_count = 0

        self._live: Live | None = None
        self._console: Console | None = None
        self._closed = False

    def start(self, phase: str, total: int | None = None) -> None:
        now = time.monotonic()
        with self._lock:
            label = _PHASE_LABELS.get(phase, phase)
            state = self._phases.get(phase)
            if state is None:
                state = _PhaseState(label=label, started_at=now)
                self._phases[phase] = state
                self._phase_order.append(phase)
            state.started_at = now
            state.total = total
            state.processed = 0
            state.status = None
            state.done = False
            self._current_phase = phase
        self.refresh(force=True)

    def counter(self, phase: str) -> PhaseCounter:
        return PhaseCounter(self, phase)

    def increment(self, phase: str, *, step: int = 1) -> None:
        with self._lock:
            state = self._phases.get(phase)
            if state is None:
                now = time.monotonic()
                state = _PhaseState(label=_PHASE_LABELS.get(phase, phase), started_at=now)
                self._phases[phase] = state
                self._phase_order.append(phase)
            state.processed += step

    def update(self, phase: str, count: int, total: int | None = None) -> None:
        with self._lock:
            state = self._phases.get(phase)
            if state is None:
                now = time.monotonic()
                state = _PhaseState(label=_PHASE_LABELS.get(phase, phase), started_at=now)
                self._phases[phase] = state
                self._phase_order.append(phase)
            state.processed = count
            if total is not None:
                state.total = total
            self._current_phase = phase
        self.refresh(force=False)

    def done(self, phase: str, count: int | None = None, total: int | None = None) -> None:
        with self._lock:
            state = self._phases.get(phase)
            if state is None:
                now = time.monotonic()
                state = _PhaseState(label=_PHASE_LABELS.get(phase, phase), started_at=now)
                self._phases[phase] = state
                self._phase_order.append(phase)
            if total is not None:
                state.total = total
            if count is not None:
                state.processed = count
            elif state.total is not None:
                state.processed = state.total
            state.done = True
            if self._current_phase == phase:
                self._current_phase = self._next_incomplete_phase()
        self.refresh(force=True)

    def status(self, phase: str, detail: str, *, force: bool = False) -> None:
        with self._lock:
            state = self._phases.get(phase)
            if state is None:
                now = time.monotonic()
                state = _PhaseState(label=_PHASE_LABELS.get(phase, phase), started_at=now)
                self._phases[phase] = state
                self._phase_order.append(phase)
            state.status = detail
            self._current_phase = phase
        self.refresh(force=force)

    def start_large_file(self, path: Path, size_bytes: int) -> str:
        token = f"Hashing large file: {path.name} ({self._human_size(size_bytes)})"
        with self._lock:
            self._active_large_files.add(token)
        self.refresh(force=True)
        return token

    def end_large_file(self, token: str) -> None:
        with self._lock:
            self._active_large_files.discard(token)
        self.refresh(force=True)

    def log_file(self, phase: str, path: Path) -> None:
        if not self.verbose:
            return
        print(f"[{_PHASE_LABELS.get(phase, phase)}] {path}", file=self.stream)

    def refresh(self, *, force: bool = False) -> None:
        if not self.enabled:
            return

        now = time.monotonic()
        if not force and (now - self._last_render) < self.interval_seconds:
            return

        with self._lock:
            snapshot = self._snapshot_lines(now)

        if self._use_rich():
            self._render_rich(snapshot)
        else:
            self._render_plain(snapshot)
        self._last_render = now

    def close(self) -> None:
        if self._closed:
            return
        self.refresh(force=True)
        if self._live is not None:
            self._live.stop()
            self._live = None
            self._console = None
        elif self._isatty() and self._last_line_count > 0:
            self._clear_plain_block()
            self.stream.flush()
        self._closed = True

    def _snapshot_lines(self, now: float) -> list[str]:
        current_phase = self._current_phase or self._next_incomplete_phase()
        if current_phase is None and self._phase_order:
            current_phase = self._phase_order[-1]

        phase_line = "Phase: -"
        progress_line = "Progress: - / -"
        elapsed_line = "Elapsed: 00:00:00"
        speed_line = "Speed: 0 files/sec"
        status_line = ""

        if current_phase is not None:
            state = self._phases[current_phase]
            elapsed = max(0.001, now - state.started_at)
            speed = state.processed / elapsed
            total_text = str(state.total) if state.total is not None else "-"
            phase_line = f"Phase: {state.label}"
            progress_line = f"Progress: {state.processed} / {total_text}"
            elapsed_line = f"Elapsed: {self._format_elapsed(int(elapsed))}"
            speed_line = f"Speed: {speed:.0f} files/sec"
            if self._active_large_files:
                status_line = sorted(self._active_large_files)[0]
            elif state.status:
                status_line = state.status

        lines = [
            "-" * 50,
            "FileIntel Scan Progress",
            "-" * 50,
            phase_line,
            progress_line,
            elapsed_line,
            speed_line,
        ]
        if status_line:
            lines.append(status_line)
        lines.append("-" * 50)
        return lines

    def _render_rich(self, lines: list[str]) -> None:
        if self._live is None:
            self._console = Console(file=self.stream, force_terminal=True)
            self._live = Live(auto_refresh=False, transient=True, console=self._console)
            self._live.start()

        table = Table.grid(padding=(0, 1))
        for line in lines:
            table.add_row(line)
        panel = Panel(table, title="FileIntel Progress", border_style="cyan")
        self._live.update(panel, refresh=True)

    def _render_plain(self, lines: list[str]) -> None:
        if self._isatty() and self._last_line_count > 0:
            self.stream.write(f"\x1b[{self._last_line_count}F")
        width = self._terminal_width()
        for index, line in enumerate(lines):
            padded = line[: width - 1].ljust(width - 1)
            end = "\n" if index < len(lines) - 1 else ""
            self.stream.write(f"\r{padded}{end}")
        if self._last_line_count > len(lines):
            for idx in range(self._last_line_count - len(lines)):
                end = "\n" if idx < (self._last_line_count - len(lines) - 1) else ""
                self.stream.write(f"\r{' ' * (width - 1)}{end}")
            self.stream.write(f"\x1b[{self._last_line_count - len(lines)}F")
        self.stream.flush()
        self._last_line_count = len(lines)

    def _clear_plain_block(self) -> None:
        if self._last_line_count <= 0:
            return
        width = self._terminal_width()
        self.stream.write(f"\x1b[{self._last_line_count}F")
        for index in range(self._last_line_count):
            end = "\n" if index < self._last_line_count - 1 else ""
            self.stream.write(f"\r{' ' * (width - 1)}{end}")
        self.stream.write(f"\x1b[{self._last_line_count}F")
        self._last_line_count = 0

    def _next_incomplete_phase(self) -> str | None:
        for phase in self._phase_order:
            if not self._phases[phase].done:
                return phase
        return None

    def _use_rich(self) -> bool:
        return _RICH_AVAILABLE and self._isatty() and not os.environ.get("NO_COLOR")

    def _isatty(self) -> bool:
        return bool(hasattr(self.stream, "isatty") and self.stream.isatty())

    def _terminal_width(self) -> int:
        try:
            columns = os.get_terminal_size().columns
        except OSError:
            columns = 100
        return max(40, columns)

    @staticmethod
    def _human_size(size: int) -> str:
        units = ["B", "KB", "MB", "GB", "TB"]
        value = float(size)
        for unit in units:
            if value < 1024 or unit == units[-1]:
                if unit == "B":
                    return f"{int(value)} {unit}"
                return f"{value:.1f} {unit}"
            value /= 1024.0
        return f"{size} B"

    @staticmethod
    def _format_elapsed(total_seconds: int) -> str:
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
