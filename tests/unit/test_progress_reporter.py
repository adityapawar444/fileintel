from __future__ import annotations

from pathlib import Path

from fileintel.infra.progress import ProgressReporter


class _NonTtyStream:
    def __init__(self) -> None:
        self.output: str = ""

    def write(self, text: str) -> int:
        self.output += text
        return len(text)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


def test_phase_counter_increments_processed_count() -> None:
    stream = _NonTtyStream()
    reporter = ProgressReporter(interval_seconds=0.0, stream=stream)

    reporter.start("hash-partial", total=3)
    counter = reporter.counter("hash-partial")
    counter.increment()
    counter.increment(2)
    reporter.refresh(force=True)

    assert reporter._phases["hash-partial"].processed == 3


def test_large_file_status_is_temporary() -> None:
    stream = _NonTtyStream()
    reporter = ProgressReporter(interval_seconds=0.0, stream=stream)

    reporter.start("hash-full", total=1)
    token = reporter.start_large_file(Path("/tmp/big.bin"), size_bytes=600 * 1024 * 1024)
    assert token in reporter._active_large_files

    reporter.end_large_file(token)

    assert token not in reporter._active_large_files


def test_snapshot_contains_scan_progress_layout() -> None:
    stream = _NonTtyStream()
    reporter = ProgressReporter(interval_seconds=0.0, stream=stream)

    reporter.start("scan", total=10)
    reporter.update("scan", count=4, total=10)
    reporter.refresh(force=True)

    assert "FileIntel Scan Progress" in stream.output
    assert "Phase: Metadata Scan" in stream.output
    assert "Progress: 4 / 10" in stream.output


def test_close_clears_plain_rendered_block_for_tty() -> None:
    class _TtyStream(_NonTtyStream):
        def isatty(self) -> bool:
            return True

    stream = _TtyStream()
    reporter = ProgressReporter(interval_seconds=0.0, stream=stream)
    reporter.start("scan", total=1)
    reporter.update("scan", count=1, total=1)

    reporter.close()

    assert reporter._last_line_count == 0
