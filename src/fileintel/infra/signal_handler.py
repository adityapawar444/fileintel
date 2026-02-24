from __future__ import annotations

import signal
from collections.abc import Callable
from types import FrameType


class InterruptHandler:
    def __init__(self) -> None:
        self.interrupted = False
        self._previous: Callable[[int, FrameType | None], None] | int | None = None

    def install(self) -> None:
        self._previous = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, self._handle_interrupt)

    def restore(self) -> None:
        if self._previous is not None:
            signal.signal(signal.SIGINT, self._previous)

    def _handle_interrupt(self, signum: int, frame: FrameType | None) -> None:
        _ = (signum, frame)
        self.interrupted = True
