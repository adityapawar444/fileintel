from __future__ import annotations

import pytest

from fileintel.cli import build_parser
from fileintel.cli import _build_show_payload
from fileintel.domain.errors import FileIntelError


def test_scan_parser_supports_quiet_aliases() -> None:
    parser = build_parser()

    args = parser.parse_args(["scan", ".", "--quiet"])
    assert args.quiet is True
    assert args.no_progress is False

    args = parser.parse_args(["scan", ".", "--no-progress"])
    assert args.no_progress is True
    assert args.quiet is False


def test_verbose_available_on_path_commands() -> None:
    parser = build_parser()

    args = parser.parse_args(["types", ".", "--verbose"])
    assert args.verbose is True


def test_show_parser_supports_legacy_group_usage() -> None:
    parser = build_parser()

    args = parser.parse_args(["show", "3"])
    assert args.show_arg1 == "3"
    assert args.show_arg2 is None


def test_show_parser_supports_entity_dispatch_usage() -> None:
    parser = build_parser()

    args = parser.parse_args(["show", "large", "2"])
    assert args.show_arg1 == "large"
    assert args.show_arg2 == "2"


def test_delete_parser_supports_bulk_identifiers() -> None:
    parser = build_parser()

    args = parser.parse_args(["delete", "group", "1", "2", "--confirm", "--permanent"])
    assert args.entity_type == "group"
    assert args.identifiers == ["1", "2"]
    assert args.confirm is True
    assert args.permanent is True


def test_move_parser_requires_destination() -> None:
    parser = build_parser()

    args = parser.parse_args(["move", "large", "4", "--to", "/tmp/out"])
    assert args.entity_type == "large"
    assert args.identifiers == ["4"]
    assert args.to == "/tmp/out"


def test_show_large_uses_stable_index_from_full_dataset() -> None:
    state = {
        "large": {
            "path": "/tmp",
            "items": [
                {"index": 1, "path": "/tmp/a.bin", "size": 300},
                {"index": 2, "path": "/tmp/b.bin", "size": 200},
                {"index": 3, "path": "/tmp/c.bin", "size": 100},
            ],
            "display_items": [
                {"index": 1, "path": "/tmp/a.bin", "size": 300},
                {"index": 2, "path": "/tmp/b.bin", "size": 200},
            ],
        }
    }

    payload = _build_show_payload("large", "3", state)
    assert payload["index"] == 3
    assert isinstance(payload["item"], dict)
    assert payload["item"]["path"] == "/tmp/c.bin"


def test_show_large_range_error_contains_valid_bounds() -> None:
    state = {"large": {"path": "/tmp", "items": [{"index": 1, "path": "/tmp/a.bin", "size": 300}]}}

    with pytest.raises(FileIntelError, match=r"large item 2 not found \(valid range: 1-1\)"):
        _build_show_payload("large", "2", state)
