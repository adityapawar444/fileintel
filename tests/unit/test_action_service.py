from __future__ import annotations

from pathlib import Path

import pytest

from fileintel.domain.errors import FileIntelError
from fileintel.services import action_service
from fileintel.services.action_service import execute_delete
from fileintel.services.action_service import execute_move
from fileintel.services.action_service import ResolvedTarget
from fileintel.services.action_service import resolve_targets


def test_resolve_group_targets_uses_delete_candidates() -> None:
    state = {
        "scan": {
            "duplicate_groups": [
                {
                    "index": 1,
                    "file_size": 100,
                    "delete_candidates": ["/tmp/a.bin", "/tmp/b.bin"],
                    "retain_path": "/tmp/keep.bin",
                }
            ]
        }
    }
    targets = resolve_targets(state, entity_type="group", identifiers=["1"])
    assert [str(target.source) for target in targets] == ["/tmp/a.bin", "/tmp/b.bin"]
    assert all(target.size == 100 for target in targets)


def test_resolve_large_targets_errors_for_invalid_range() -> None:
    state = {"large": {"items": [{"index": 1, "path": "/tmp/a.bin", "size": 10}]}}
    with pytest.raises(FileIntelError, match=r"large item 2 not found \(valid range: 1-1\)"):
        resolve_targets(state, entity_type="large", identifiers=["2"])


def test_execute_delete_dry_run_default(monkeypatch: pytest.MonkeyPatch) -> None:
    targets = resolve_targets(
        {"large": {"items": [{"index": 1, "path": "/tmp/a.bin", "size": 10}]}},
        entity_type="large",
        identifiers=["1"],
    )
    calls: list[str] = []

    def _fake_send2trash(_path: str) -> None:
        calls.append("trash")

    def _fake_remove(_path: Path) -> None:
        calls.append("remove")

    monkeypatch.setattr(action_service, "send2trash", _fake_send2trash)
    monkeypatch.setattr(action_service.os, "remove", _fake_remove)

    summary = execute_delete(targets, confirm=False)
    assert summary.dry_run is True
    assert summary.files_affected == 1
    assert summary.success_count == 0
    assert calls == []


def test_execute_delete_handles_missing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "missing.bin"
    targets = [ResolvedTarget(source=missing, size=10)]
    monkeypatch.setattr(
        action_service,
        "send2trash",
        lambda _path: (_ for _ in ()).throw(FileNotFoundError()),
    )
    summary = execute_delete(targets, confirm=True)
    assert summary.dry_run is False
    assert summary.success_count == 0
    assert len(summary.failures) == 1
    assert summary.failures[0].reason == "missing"


def test_execute_delete_default_uses_send2trash(monkeypatch: pytest.MonkeyPatch) -> None:
    targets = [ResolvedTarget(source=Path("/tmp/a.bin"), size=10)]
    calls: list[str] = []
    monkeypatch.setattr(action_service, "send2trash", lambda path: calls.append(path))
    monkeypatch.setattr(
        action_service.os,
        "remove",
        lambda _path: (_ for _ in ()).throw(AssertionError("os.remove should not be used")),
    )

    summary = execute_delete(targets, confirm=True)
    assert summary.success_count == 1
    assert calls == ["/tmp/a.bin"]


def test_execute_delete_permanent_uses_os_remove(monkeypatch: pytest.MonkeyPatch) -> None:
    targets = [ResolvedTarget(source=Path("/tmp/a.bin"), size=10)]
    calls: list[str] = []
    monkeypatch.setattr(
        action_service,
        "send2trash",
        lambda _path: (_ for _ in ()).throw(AssertionError("send2trash should not be used")),
    )
    monkeypatch.setattr(action_service.os, "remove", lambda path: calls.append(str(path)))

    summary = execute_delete(targets, confirm=True, permanent=True)
    assert summary.success_count == 1
    assert calls == ["/tmp/a.bin"]


def test_execute_delete_logs_deleted_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    targets = [ResolvedTarget(source=Path("/tmp/a.bin"), size=10)]
    log_path = tmp_path / "operation.log"
    monkeypatch.setattr(action_service, "OPERATION_LOG_PATH", log_path)
    monkeypatch.setattr(action_service, "send2trash", lambda _path: None)

    summary = execute_delete(targets, confirm=True)

    assert summary.success_count == 1
    assert log_path.read_text(encoding="utf-8").splitlines() == ["/tmp/a.bin"]


def test_execute_delete_dry_run_does_not_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    targets = [ResolvedTarget(source=Path("/tmp/a.bin"), size=10)]
    log_path = tmp_path / "operation.log"
    monkeypatch.setattr(action_service, "OPERATION_LOG_PATH", log_path)
    monkeypatch.setattr(
        action_service,
        "send2trash",
        lambda _path: (_ for _ in ()).throw(AssertionError("send2trash should not be used")),
    )

    summary = execute_delete(targets, confirm=False)

    assert summary.dry_run is True
    assert not log_path.exists()


def test_execute_move_confirm_with_conflict_suffix(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    dst_dir = tmp_path / "dst"
    src_dir.mkdir()
    dst_dir.mkdir()
    source = src_dir / "data.txt"
    source.write_text("x", encoding="utf-8")
    (dst_dir / "data.txt").write_text("existing", encoding="utf-8")

    targets = resolve_targets(
        {"large": {"items": [{"index": 1, "path": str(source), "size": 1}]}},
        entity_type="large",
        identifiers=["1"],
    )
    summary = execute_move(targets, destination=dst_dir, confirm=True)
    assert summary.success_count == 1
    assert not source.exists()
    assert (dst_dir / "data.txt").exists()
    assert (dst_dir / "data (1).txt").exists()


def test_execute_move_dry_run() -> None:
    targets = resolve_targets(
        {"orphans": {"items": [{"index": 1, "path": "/tmp/o.bin", "size": 1}]}},
        entity_type="orphan",
        identifiers=["1"],
    )
    summary = execute_move(targets, destination=Path("/tmp"), confirm=False)
    assert summary.dry_run is True
    assert summary.files_affected == 1
