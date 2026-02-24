from fileintel.services.report_service import ReportService


def test_scan_text_output_summary_and_top_duplicates() -> None:
    payload = {
        "scan_path": "/tmp",
        "duration_seconds": 12,
        "environment": {"os_name": "linux", "is_wsl": False},
        "summary": {
            "scanned_files": 3,
            "duplicate_groups": 1,
            "reclaimable_bytes": 1048576,
        },
        "duplicate_groups": [
            {
                "full_hash": "f" * 64,
                "file_size": 5242880,
                "files": ["/tmp/a.bin", "/tmp/b.bin"],
                "retain_path": "/tmp/a.bin",
                "delete_candidates": ["/tmp/b.bin"],
                "reasoning": "oldest mtime",
            }
        ],
    }

    output = ReportService.render_text(
        "scan",
        payload,
        options={"sort": "reclaimable", "limit": 15},
    )

    assert "Scan Summary" in output
    assert "Total reclaimable: 1.0 MB" in output
    assert "Top Duplicates" in output
    assert "LOW" in output
    assert "5.0 MB" in output
    assert "a.bin" in output
    assert "Next Steps" in output
    assert "fileintel show <group_id>" in output


def test_show_output_appends_delete_and_move_next_steps() -> None:
    payload = {
        "entity_type": "group",
        "group_id": 1,
        "duplicate_groups": [
            {
                "index": 1,
                "full_hash": "f" * 64,
                "file_size": 1024,
                "files": ["/tmp/a.bin", "/tmp/b.bin"],
                "retain_path": "/tmp/a.bin",
                "delete_candidates": ["/tmp/b.bin"],
                "reasoning": "oldest mtime",
            }
        ],
    }
    output = ReportService.render_text("show", payload)
    assert "fileintel delete group <id>" in output
    assert "fileintel move group <id> --to <destination>" in output


def test_large_text_output_humanizes_bytes() -> None:
    payload = {
        "path": "/tmp",
        "min_size": 0,
        "files_found": 1,
        "total_size": 15728640,
        "items": [
            {
                "path": "/tmp/video.mp4",
                "size": 15728640,
                "modified_at": "2026-02-22T11:15:00+00:00",
            }
        ],
    }

    output = ReportService.render_text("large", payload)

    assert "15.0 MB" in output
    assert "video.mp4" in output
    assert "Index" in output
    assert "fileintel show large <index>" in output


def test_next_steps_not_rendered_when_no_results() -> None:
    scan_payload = {
        "scan_path": "/tmp",
        "duration_seconds": 1,
        "environment": {"os_name": "linux", "is_wsl": False},
        "summary": {
            "scanned_files": 0,
            "duplicate_groups": 0,
            "reclaimable_bytes": 0,
        },
        "duplicate_groups": [],
    }
    assert "Next Steps" not in ReportService.render_text("scan", scan_payload)

    types_payload = {
        "path": "/tmp",
        "files_scanned": 0,
        "total_size": 0,
        "items": [],
    }
    assert "Next Steps" not in ReportService.render_text("types", types_payload)


def test_next_steps_for_orphans_and_types() -> None:
    orphans_payload = {
        "path": "/tmp",
        "unused_since": "2025-01-01",
        "files_found": 1,
        "total_size": 1024,
        "items": [
            {
                "path": "/tmp/old.log",
                "size": 1024,
                "accessed_at": "2025-01-01T00:00:00+00:00",
            }
        ],
    }
    orphan_output = ReportService.render_text("orphans", orphans_payload)
    assert "Index" in orphan_output
    assert "fileintel show orphan <index>" in orphan_output

    types_payload = {
        "path": "/tmp",
        "files_scanned": 1,
        "total_size": 2048,
        "items": [
            {
                "category": "Images",
                "file_count": 1,
                "total_size": 2048,
                "percentage": 100.0,
            }
        ],
    }
    type_output = ReportService.render_text("types", types_payload)
    assert "Index" in type_output
    assert "fileintel show type <category>" in type_output


def test_truncation_message_for_limited_results() -> None:
    payload = {
        "path": "/tmp",
        "min_size": 0,
        "files_found": 17,
        "total_size": 170,
        "items": [
            {"index": i, "path": f"/tmp/file{i}.bin", "size": i, "modified_at": "2026-01-01"}
            for i in range(1, 18)
        ],
        "display_items": [
            {"index": i, "path": f"/tmp/file{i}.bin", "size": i, "modified_at": "2026-01-01"}
            for i in range(1, 16)
        ],
    }

    output = ReportService.render_text("large", payload)
    assert "Showing 15 of 17 results. Use --limit to expand." in output
