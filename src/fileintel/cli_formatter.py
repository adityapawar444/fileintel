from __future__ import annotations

import os
from datetime import datetime

_SECTION_LINE = "-" * 36


def render(command: str, payload: object, *, options: dict[str, object] | None = None) -> str:
    opts = options or {}
    if command == "scan" and isinstance(payload, dict):
        return _render_scan(payload, opts)
    if command == "show" and isinstance(payload, dict):
        return _render_show(payload)
    if command == "large" and isinstance(payload, dict):
        return _render_large(payload, opts)
    if command == "orphans" and isinstance(payload, dict):
        return _render_orphans(payload, opts)
    if command == "types" and isinstance(payload, dict):
        return _render_types(payload)
    return str(payload)


def _render_scan(payload: dict[str, object], options: dict[str, object]) -> str:
    summary = payload.get("summary", {})
    duplicate_groups = payload.get("duplicate_groups", [])
    display_duplicate_groups = payload.get("display_duplicate_groups")
    if not isinstance(summary, dict) or not isinstance(duplicate_groups, list):
        return str(payload)

    sort_key = str(options.get("sort", "reclaimable"))
    limit = max(0, int(options.get("limit", 15)))
    verbose = bool(options.get("verbose", False))

    path = str(payload.get("scan_path", "-"))
    duration_seconds = int(payload.get("duration_seconds", 0))
    env_info = payload.get("environment", {})
    scanned_files = int(summary.get("scanned_files", 0))
    duplicate_count = int(summary.get("duplicate_groups", 0))
    reclaimable_bytes = int(summary.get("reclaimable_bytes", 0))

    groups = _normalize_groups(duplicate_groups)
    has_stable_indices = all(int(group.get("index", 0)) > 0 for group in groups)
    ordered = (
        sorted(groups, key=lambda row: int(row.get("index", 0)))
        if has_stable_indices
        else _sort_groups(groups, sort_key=sort_key)
    )
    if isinstance(display_duplicate_groups, list):
        shown = _normalize_groups(display_duplicate_groups)
    else:
        shown = ordered[:limit] if limit > 0 else ordered
    largest_group = max(groups, key=lambda row: row["file_size"], default=None)

    lines: list[str] = []
    lines.extend(_section("Scan Summary"))
    lines.append(f"Path: {path}")
    lines.append(f"Files scanned: {scanned_files}")
    lines.append(f"Duplicate groups: {duplicate_count}")
    lines.append(f"Total reclaimable: {_human_size(reclaimable_bytes)}")
    lines.append(f"Duration: {_format_duration(duration_seconds)}")
    if isinstance(env_info, dict):
        os_name = str(env_info.get("os_name", "unknown"))
        if bool(env_info.get("is_wsl", False)):
            lines.append(f"Environment: WSL ({os_name})")
        else:
            lines.append(f"Environment: {os_name}")
    else:
        lines.append("Environment: -")

    lines.append("")
    lines.extend(_section("Summary"))
    if largest_group is None:
        largest_text = "-"
    else:
        rep_name = _display_name(str(largest_group["retain_path"]), verbose=verbose)
        largest_text = f"{_human_size(int(largest_group['file_size']))} · {rep_name}"
    lines.append(f"Files scanned: {scanned_files}")
    lines.append(f"Duplicate groups: {duplicate_count}")
    lines.append(f"Total reclaimable: {_human_size(reclaimable_bytes)}")
    lines.append(f"Largest duplicate group: {largest_text}")

    lines.append("")
    lines.extend(_section("Top Duplicates"))
    if not shown:
        lines.append("No duplicate groups found.")
        return "\n".join(lines).rstrip()

    headers = ["Index", "Severity", "Group ID", "Reclaimable", "Files", "Size Each", "Representative"]
    rows: list[list[str]] = []
    for index, group in enumerate(shown, start=1):
        reclaimable = int(group["reclaimable"])
        display_index = int(group.get("index", index))
        rows.append(
            [
                str(display_index),
                _severity(reclaimable),
                str(display_index),
                _human_size(reclaimable),
                f"{int(group['files_count'])} files",
                _human_size(int(group["file_size"])),
                _display_name(str(group["retain_path"]), verbose=verbose),
            ]
        )
    lines.extend(_table(headers, rows, right={0, 2, 3, 4, 5}))

    total_groups = int(summary.get("duplicate_groups", len(ordered)))
    shown_groups = len(shown)
    if total_groups > shown_groups:
        lines.append("")
        lines.append(f"Showing {shown_groups} of {total_groups} results. Use --limit to expand.")

    if verbose:
        lines.append("")
        lines.extend(_section("Verbose Metadata"))
        detail_headers = ["Group ID", "Hash", "Keep Path"]
        detail_rows = [
            [str(index), str(group["full_hash"]), str(group["retain_path"])]
            for index, group in enumerate(shown, start=1)
        ]
        lines.extend(_table(detail_headers, detail_rows, right={0}))

    lines.extend(render_next_steps("scan"))

    return "\n".join(lines).rstrip()


def _render_show(payload: dict[str, object]) -> str:
    entity_type = str(payload.get("entity_type", "group"))
    rendered: str
    if entity_type == "group":
        rendered = _render_group_detail(payload)
    elif entity_type == "large":
        rendered = _render_large_detail(payload)
    elif entity_type == "orphan":
        rendered = _render_orphan_detail(payload)
    elif entity_type == "type":
        rendered = _render_type_detail(payload)
    else:
        rendered = str(payload)
    return f"{rendered}\n{_render_show_next_steps()}"


def _render_show_next_steps() -> str:
    lines = [
        "",
        *_section("Next Steps"),
        "Delete suggested files:",
        "  fileintel delete group <id>",
        "",
        "Move suggested files:",
        "  fileintel move group <id> --to <destination>",
    ]
    return "\n".join(lines).rstrip()


def _render_group_detail(payload: dict[str, object]) -> str:
    duplicate_groups = payload.get("duplicate_groups", [])
    if not isinstance(duplicate_groups, list):
        return str(payload)

    group_id = int(payload.get("group_id", 0))
    groups = _normalize_groups(duplicate_groups)
    group = next(
        (
            candidate
            for candidate in groups
            if int(candidate.get("index", 0)) == group_id
        ),
        None,
    )
    if group is None:
        groups = _sort_groups(groups, sort_key="reclaimable")
        if group_id < 1 or group_id > len(groups):
            return f"error: group {group_id} not found"
        group = groups[group_id - 1]

    keep_path = str(group["retain_path"])
    keep_name = os.path.basename(keep_path) or keep_path
    delete_candidates = [str(p) for p in group["delete_candidates"]]
    severity = _severity(int(group["reclaimable"]))

    lines: list[str] = []
    lines.extend(_section("Duplicate Group Details"))
    lines.append(f"Group ID: {group_id}")
    lines.append(f"Severity: {severity}")
    lines.append(f"Hash: {group['full_hash']}")
    lines.append(f"Files: {group['files_count']}")
    lines.append(f"Size Each: {_human_size(int(group['file_size']))}")
    lines.append(f"Total Reclaimable: {_human_size(int(group['reclaimable']))}")

    lines.append("")
    lines.extend(_section("Recommended Action"))
    lines.append("Keep:")
    lines.append(f"  {keep_name}")
    lines.append(f"  Reason: {_short_reason(str(group['reasoning']))}")
    lines.append("")
    lines.append("Suggested Remove:")
    if delete_candidates:
        for path in delete_candidates:
            lines.append(f"  {os.path.basename(path) or path}")
    else:
        lines.append("  -")

    lines.append("")
    lines.extend(_section("File Locations"))
    for index, path in enumerate([str(p) for p in group["files"]], start=1):
        lines.append(f"{index}. {path}")
    return "\n".join(lines).rstrip()


def _render_large_detail(payload: dict[str, object]) -> str:
    item = payload.get("item")
    if not isinstance(item, dict):
        return str(payload)
    index = int(payload.get("index", 0))
    file_path = str(item.get("path", "-"))
    size = int(item.get("size", 0))
    modified = _format_dt(item.get("modified_at"))
    severity = _severity(size)

    lines: list[str] = []
    lines.extend(_section("Large File Details"))
    lines.append(f"Index: {index}")
    lines.append(f"Severity: {severity}")
    lines.append(f"Size: {_human_size(size)}")
    lines.append(f"Last Modified: {modified}")
    lines.append(f"File: {file_path}")
    return "\n".join(lines).rstrip()


def _render_orphan_detail(payload: dict[str, object]) -> str:
    item = payload.get("item")
    if not isinstance(item, dict):
        return str(payload)
    index = int(payload.get("index", 0))
    file_path = str(item.get("path", "-"))
    size = int(item.get("size", 0))
    accessed = _format_dt(item.get("accessed_at"))
    modified = _format_dt(item.get("modified_at"))
    severity = _severity(size)

    lines: list[str] = []
    lines.extend(_section("Orphan File Details"))
    lines.append(f"Index: {index}")
    lines.append(f"Severity: {severity}")
    lines.append(f"Size: {_human_size(size)}")
    lines.append(f"Last Accessed: {accessed}")
    lines.append(f"Last Modified: {modified}")
    lines.append(f"File: {file_path}")
    return "\n".join(lines).rstrip()


def _render_type_detail(payload: dict[str, object]) -> str:
    bucket = payload.get("bucket")
    files = payload.get("files")
    if not isinstance(bucket, dict) or not isinstance(files, list):
        return str(payload)

    category = str(payload.get("category", bucket.get("category", "other")))
    file_count = int(bucket.get("file_count", 0))
    total_size = int(bucket.get("total_size", 0))
    percentage = float(bucket.get("percentage", 0.0))

    lines: list[str] = []
    lines.extend(_section("Type Details"))
    lines.append(f"Category: {category}")
    lines.append(f"Files: {file_count}")
    lines.append(f"Total Size: {_human_size(total_size)}")
    lines.append(f"Percentage: {percentage:.2f}%")
    lines.append("")
    lines.extend(_section("File Locations"))
    if not files:
        lines.append("No files found.")
        return "\n".join(lines).rstrip()
    for index, entry in enumerate(files, start=1):
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path", "-"))
        size = _human_size(int(entry.get("size", 0)))
        lines.append(f"{index}. {path} ({size})")
    return "\n".join(lines).rstrip()


def _render_large(payload: dict[str, object], options: dict[str, object]) -> str:
    path = str(payload.get("path", "-"))
    min_size = int(payload.get("min_size", 0))
    files_found = int(payload.get("files_found", 0))
    total_size = int(payload.get("total_size", 0))
    verbose = bool(options.get("verbose", False))
    full_items = payload.get("items", [])
    items = payload.get("display_items", full_items)
    if not isinstance(items, list):
        items = []
    if not isinstance(full_items, list):
        full_items = items

    lines: list[str] = []
    lines.extend(_section("Large Files"))
    lines.append(f"Path: {path}")
    lines.append(f"Minimum Size: {_human_size(min_size)}")
    lines.append(f"Files Found: {files_found}")
    lines.append(f"Total Size: {_human_size(total_size)}")

    lines.append("")
    lines.extend(_section("Top Large Files"))
    if not items:
        lines.append("No files matched the size threshold.")
        return "\n".join(lines).rstrip()

    headers = ["Index", "Severity", "Size", "File"]
    rows: list[list[str]] = []
    for row_index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        file_path = str(item.get("path", ""))
        stable_index = int(item.get("index", row_index))
        rows.append(
            [
                str(stable_index),
                _severity(int(item.get("size", 0))),
                _human_size(int(item.get("size", 0))),
                _display_name(file_path, verbose=verbose),
            ]
        )
    lines.extend(_table(headers, rows, right={0, 2}))
    if len(full_items) > len(items):
        lines.append("")
        lines.append(f"Showing {len(items)} of {len(full_items)} results. Use --limit to expand.")
    lines.extend(render_next_steps("large"))
    return "\n".join(lines).rstrip()


def _render_orphans(payload: dict[str, object], options: dict[str, object]) -> str:
    path = str(payload.get("path", "-"))
    unused_since = str(payload.get("unused_since", "-"))
    files_found = int(payload.get("files_found", 0))
    total_size = int(payload.get("total_size", 0))
    verbose = bool(options.get("verbose", False))
    full_items = payload.get("items", [])
    items = payload.get("display_items", full_items)
    if not isinstance(items, list):
        items = []
    if not isinstance(full_items, list):
        full_items = items

    lines: list[str] = []
    lines.extend(_section("Orphan Candidates"))
    lines.append(f"Path: {path}")
    lines.append(f"Unused Since: {unused_since}")
    lines.append(f"Files Found: {files_found}")
    lines.append(f"Total Size: {_human_size(total_size)}")

    lines.append("")
    lines.extend(_section("Top Candidates"))
    if not items:
        lines.append("No orphan candidates found.")
        return "\n".join(lines).rstrip()

    headers = ["Index", "Severity", "Size", "Last Accessed", "File"]
    rows: list[list[str]] = []
    for row_index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        file_path = str(item.get("path", ""))
        stable_index = int(item.get("index", row_index))
        rows.append(
            [
                str(stable_index),
                _severity(int(item.get("size", 0))),
                _human_size(int(item.get("size", 0))),
                _format_dt(item.get("accessed_at")),
                _display_name(file_path, verbose=verbose),
            ]
        )
    lines.extend(_table(headers, rows, right={0, 2}))
    if len(full_items) > len(items):
        lines.append("")
        lines.append(f"Showing {len(items)} of {len(full_items)} results. Use --limit to expand.")
    lines.extend(render_next_steps("orphans"))
    return "\n".join(lines).rstrip()


def _render_types(payload: dict[str, object]) -> str:
    path = str(payload.get("path", "-"))
    files_scanned = int(payload.get("files_scanned", 0))
    total_size = int(payload.get("total_size", 0))
    largest_category = payload.get("largest_category")
    full_items = payload.get("items", [])
    items = payload.get("display_items", full_items)
    if not isinstance(items, list):
        items = []
    if not isinstance(full_items, list):
        full_items = items

    lines: list[str] = []
    lines.extend(_section("File Type Distribution"))
    lines.append(f"Path: {path}")
    lines.append(f"Files Scanned: {files_scanned}")
    lines.append(f"Total Size: {_human_size(total_size)}")

    lines.append("")
    lines.extend(_section("Breakdown"))
    if not items:
        lines.append("No files found.")
        return "\n".join(lines).rstrip()

    headers = ["Index", "Category", "Files", "Size", "Percentage"]
    rows: list[list[str]] = []
    for row_index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        stable_index = int(item.get("index", row_index))
        rows.append(
            [
                str(stable_index),
                str(item.get("category", "other")),
                str(int(item.get("file_count", 0))),
                _human_size(int(item.get("total_size", 0))),
                f"{float(item.get('percentage', 0.0)):.2f}%",
            ]
        )
    lines.extend(_table(headers, rows, right={0, 2, 3, 4}))

    if isinstance(largest_category, dict):
        category = str(largest_category.get("category", "other"))
        size = int(largest_category.get("size", 0))
        lines.append("")
        lines.append(f"Largest Category: {category} ({_human_size(size)})")

    lines.append("")
    for item in items:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category", "other")).ljust(10)
        percent = float(item.get("percentage", 0.0))
        bars = max(1, int(round(percent / 2.5))) if percent > 0 else 0
        lines.append(f"{category} {'█' * bars} {percent:.0f}%")

    if len(full_items) > len(items):
        lines.append("")
        lines.append(f"Showing {len(items)} of {len(full_items)} results. Use --limit to expand.")

    lines.extend(render_next_steps("types"))

    return "\n".join(lines).rstrip()


def render_next_steps(command_type: str) -> list[str]:
    hints: dict[str, tuple[str, str]] = {
        "scan": ("fileintel show <group_id>", "fileintel show 1"),
        "large": ("fileintel show large <index>", "fileintel show large 1"),
        "orphans": ("fileintel show orphan <index>", "fileintel show orphan 1"),
        "types": ("fileintel show type <category>", "fileintel show type Images"),
    }
    labels: dict[str, str] = {
        "scan": "View details for a duplicate group:",
        "large": "View full details for a large file:",
        "orphans": "Inspect an orphan candidate:",
        "types": "Explore files in a category:",
    }
    hint = hints.get(command_type)
    label = labels.get(command_type)
    if hint is None or label is None:
        return []
    usage, example = hint
    return [
        "",
        *_section("Next Steps"),
        label,
        f"  {usage}",
        "",
        "Example:",
        f"  {example}",
    ]


def _section(title: str) -> list[str]:
    return [_SECTION_LINE, title, _SECTION_LINE]


def _table(
    headers: list[str],
    rows: list[list[str]],
    *,
    right: set[int] | None = None,
) -> list[str]:
    align_right = right or set()
    widths = [len(h) for h in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))

    output: list[str] = []
    output.append(_format_row(headers, widths, align_right))
    for row in rows:
        output.append(_format_row(row, widths, align_right))
    return output


def _format_row(cells: list[str], widths: list[int], align_right: set[int]) -> str:
    parts: list[str] = []
    for index, cell in enumerate(cells):
        width = widths[index]
        if index in align_right:
            parts.append(cell.rjust(width))
        else:
            parts.append(cell.ljust(width))
    return "  ".join(parts).rstrip()


def _normalize_groups(groups: list[object]) -> list[dict[str, object]]:
    normalized: list[dict[str, object]] = []
    for group in groups:
        if not isinstance(group, dict):
            continue
        files = group.get("files")
        candidates = group.get("delete_candidates")
        files_list = [str(value) for value in files] if isinstance(files, list) else []
        delete_candidates = (
            [str(value) for value in candidates] if isinstance(candidates, list) else []
        )
        file_size = int(group.get("file_size", 0))
        files_count = len(files_list)
        candidate_count = len(delete_candidates) if delete_candidates else max(0, files_count - 1)
        reclaimable = file_size * candidate_count
        retain_path = str(group.get("retain_path", "")) or (files_list[0] if files_list else "-")
        normalized.append(
            {
                "index": int(group.get("index", 0)),
                "full_hash": str(group.get("full_hash", "")),
                "file_size": file_size,
                "files": files_list,
                "files_count": files_count,
                "retain_path": retain_path,
                "delete_candidates": delete_candidates,
                "reclaimable": reclaimable,
                "reasoning": str(group.get("reasoning", "")),
            }
        )
    return normalized


def _sort_groups(groups: list[dict[str, object]], *, sort_key: str) -> list[dict[str, object]]:
    ordered = list(groups)
    if sort_key == "size":
        ordered.sort(key=lambda row: (int(row["file_size"]), int(row["reclaimable"])), reverse=True)
    elif sort_key == "count":
        ordered.sort(
            key=lambda row: (int(row["files_count"]), int(row["reclaimable"])),
            reverse=True,
        )
    else:
        ordered.sort(key=lambda row: (int(row["reclaimable"]), int(row["file_size"])), reverse=True)
    return ordered


def _display_name(path: str, *, verbose: bool) -> str:
    if verbose:
        return path
    name = os.path.basename(path)
    return name if name else path


def _severity(size_bytes: int) -> str:
    if size_bytes >= 1024**3:
        return "CRITICAL"
    if size_bytes >= 500 * 1024**2:
        return "HIGH"
    if size_bytes >= 100 * 1024**2:
        return "MEDIUM"
    return "LOW"


def _human_size(size_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    value = float(size_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{size_bytes} B"


def _format_duration(total_seconds: int) -> str:
    if total_seconds <= 0:
        return "0s"
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {seconds}s"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def _format_dt(value: object) -> str:
    if value is None:
        return "-"
    text = str(value)
    try:
        dt = datetime.fromisoformat(text)
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return text


def _short_reason(reasoning: str) -> str:
    reason = reasoning.lower()
    if "folder priority" in reason:
        return "Folder priority"
    if "most recent access" in reason:
        return "Most recent access"
    if "most recent modification" in reason:
        return "Most recent modification"
    if "oldest creation" in reason:
        return "Oldest creation"
    return "Policy preference"
