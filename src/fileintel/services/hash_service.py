from __future__ import annotations

import hashlib
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path

from fileintel.infra.progress import ProgressReporter

_LARGE_FILE_THRESHOLD_BYTES = 500 * 1024 * 1024


class HashService:
    def __init__(self, max_workers: int | None = None, partial_bytes: int = 1024 * 1024) -> None:
        self.max_workers = max_workers
        self.partial_bytes = partial_bytes

    def hash_partial_rows(
        self,
        rows: list[tuple[int, str, int]],
        *,
        progress: ProgressReporter | None = None,
    ) -> list[tuple[str | None, int]]:
        total = len(rows)
        counter = progress.counter("hash-partial") if progress else None

        def worker(row: tuple[int, str, int]) -> tuple[str | None, int]:
            file_id, path_str, _size = row
            file_path = Path(path_str)
            if progress and getattr(progress, "verbose", False):
                progress.log_file("hash-partial", file_path)
            result = self._safe_hash(file_path, partial=True)
            if counter:
                counter.increment()
            return result, file_id

        results: list[tuple[str | None, int]] = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = [pool.submit(worker, row) for row in rows]
            for future in self._iter_completed(futures, progress=progress):
                results.append(future.result())

        if progress:
            progress.update("hash-partial", count=total, total=total)
            progress.refresh(force=True)
        return results

    def hash_full_rows(
        self,
        rows: list[tuple[int, str]],
        *,
        progress: ProgressReporter | None = None,
    ) -> list[tuple[str | None, int]]:
        total = len(rows)
        counter = progress.counter("hash-full") if progress else None

        def worker(row: tuple[int, str]) -> tuple[str | None, int]:
            file_id, path_str = row
            file_path = Path(path_str)
            large_token: str | None = None

            if progress and getattr(progress, "verbose", False):
                progress.log_file("hash-full", file_path)

            if progress:
                size_bytes = _safe_file_size(file_path)
                if size_bytes is not None and size_bytes > _LARGE_FILE_THRESHOLD_BYTES:
                    large_token = progress.start_large_file(file_path, size_bytes)
            try:
                result = self._safe_hash(file_path, partial=False)
            finally:
                if progress and large_token is not None:
                    progress.end_large_file(large_token)
            if counter:
                counter.increment()
            return result, file_id

        results: list[tuple[str | None, int]] = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = [pool.submit(worker, row) for row in rows]
            for future in self._iter_completed(futures, progress=progress):
                results.append(future.result())

        if progress:
            progress.update("hash-full", count=total, total=total)
            progress.refresh(force=True)
        return results

    def _iter_completed(
        self,
        futures: list[Future[tuple[str | None, int]]],
        *,
        progress: ProgressReporter | None,
    ) -> list[Future[tuple[str | None, int]]]:
        pending: set[Future[tuple[str | None, int]]] = set(futures)
        completed: list[Future[tuple[str | None, int]]] = []
        while pending:
            done, pending = wait(pending, timeout=0.4, return_when=FIRST_COMPLETED)
            if progress:
                progress.refresh(force=False)
            for future in done:
                completed.append(future)
        return completed

    def _safe_hash(self, path: Path, partial: bool) -> str | None:
        try:
            if partial:
                return self.partial_hash(path)
            return self.full_hash(path)
        except OSError:
            return None

    def partial_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as file_handle:
            digest.update(file_handle.read(self.partial_bytes))
        return digest.hexdigest()

    def full_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as file_handle:
            while True:
                chunk = file_handle.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()


def _safe_file_size(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None
