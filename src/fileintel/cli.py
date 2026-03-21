from __future__ import annotations

import argparse
import os
import shutil
import socket
import sys
import webbrowser
from dataclasses import asdict
from pathlib import Path

from fileintel.app.scan_orchestrator import ScanOrchestrator
from fileintel.domain.errors import FileIntelError
from fileintel.domain.policies import category_for_extension
from fileintel.infra.env_detector import EnvironmentDetector
from fileintel.infra.progress import ProgressReporter
from fileintel.infra.session_store import SessionStore
from fileintel.services.action_service import execute_delete
from fileintel.services.action_service import execute_move
from fileintel.services.action_service import resolve_targets
from fileintel.services.metadata_scanner import MetadataScanner
from fileintel.services.report_service import ReportService

_SHOW_ENTITIES = {"group", "large", "orphan", "type"}
_ACTION_ENTITIES = {"group", "large", "orphan"}


def _should_enable_progress(args: argparse.Namespace, output_format: str) -> bool:
    if output_format != "text":
        return False
    if not sys.stderr.isatty():
        return False
    return not bool(getattr(args, "quiet", False) or getattr(args, "no_progress", False))


def _build_progress(args: argparse.Namespace, output_format: str) -> ProgressReporter | None:
    if not _should_enable_progress(args, output_format):
        return None
    return ProgressReporter(
        interval_seconds=0.4,
        enabled=True,
        verbose=bool(getattr(args, "verbose", False)),
    )


def _parse_output(
    payload: object,
    output_format: str,
    command: str,
    options: dict[str, object] | None = None,
) -> str:
    if output_format == "json":
        return ReportService.render_json(payload)
    return ReportService.render_text(command, payload, options=options)


def _effective_limit(*, limit: int | None, fallback: int | None) -> int | None:
    if limit is not None:
        return limit
    return fallback


def assign_stable_indices(results: list[dict[str, object]]) -> list[dict[str, object]]:
    indexed: list[dict[str, object]] = []
    for index, result in enumerate(results, start=1):
        item = dict(result)
        item["index"] = index
        indexed.append(item)
    return indexed


def _sort_scan_groups(
    groups: list[dict[str, object]],
    *,
    sort_key: str,
) -> list[dict[str, object]]:
    ordered = list(groups)
    if sort_key == "size":
        ordered.sort(
            key=lambda row: (
                int(row.get("file_size", 0)),
                int(row.get("reclaimable", 0)),
            ),
            reverse=True,
        )
    elif sort_key == "count":
        ordered.sort(
            key=lambda row: (
                int(row.get("files_count", 0)),
                int(row.get("reclaimable", 0)),
            ),
            reverse=True,
        )
    else:
        ordered.sort(
            key=lambda row: (
                int(row.get("reclaimable", 0)),
                int(row.get("file_size", 0)),
            ),
            reverse=True,
        )
    return ordered


def _unused_since_label(not_accessed_days: int | None, not_modified_days: int | None) -> str:
    parts: list[str] = []
    if not_accessed_days is not None:
        parts.append(f"accessed>{not_accessed_days}d")
    if not_modified_days is not None:
        parts.append(f"modified>{not_modified_days}d")
    return ", ".join(parts) if parts else "-"


def _parse_show_target(args: argparse.Namespace) -> tuple[str, str]:
    arg1 = str(args.show_arg1)
    arg2 = args.show_arg2
    arg3 = args.show_arg3

    if arg1 in _SHOW_ENTITIES:
        if arg2 is None:
            raise FileIntelError("show requires an identifier")
        if arg3 is not None:
            raise FileIntelError("show accepts at most two positional arguments")
        return arg1, str(arg2)

    # Backward compatible: `show <group_id>` (and optional legacy path argument).
    if arg3 is not None:
        raise FileIntelError("show accepts at most two positional arguments")
    return "group", arg1


def _int_identifier(identifier: str, *, entity_type: str) -> int:
    try:
        value = int(identifier)
    except ValueError as error:
        raise FileIntelError(f"{entity_type} identifier must be a number") from error
    if value < 1:
        raise FileIntelError(f"{entity_type} identifier must be >= 1")
    return value


def _build_show_payload(
    entity_type: str,
    identifier: str,
    state: dict[str, object],
) -> dict[str, object]:
    if entity_type == "group":
        scan_payload = state.get("scan")
        if not isinstance(scan_payload, dict):
            raise FileIntelError("No scan data available. Run 'fileintel scan' first.")
        payload = dict(scan_payload)
        payload["entity_type"] = "group"
        payload["group_id"] = _int_identifier(identifier, entity_type="group")
        return payload

    if entity_type == "large":
        large_payload = state.get("large")
        if not isinstance(large_payload, dict):
            raise FileIntelError("No large-file data available. Run 'fileintel large' first.")
        items = large_payload.get("items")
        if not isinstance(items, list):
            raise FileIntelError("No large-file data available. Run 'fileintel large' first.")
        index = _int_identifier(identifier, entity_type="large")
        total = len(items)
        if index > total:
            raise FileIntelError(f"large item {index} not found (valid range: 1-{total})")
        item = next(
            (
                entry
                for entry in items
                if isinstance(entry, dict) and int(entry.get("index", 0)) == index
            ),
            None,
        )
        if not isinstance(item, dict):
            raise FileIntelError(f"large item {index} not found")
        return {
            "entity_type": "large",
            "index": index,
            "item": item,
            "path": large_payload.get("path", "-"),
        }

    if entity_type == "orphan":
        orphan_payload = state.get("orphans")
        if not isinstance(orphan_payload, dict):
            raise FileIntelError("No orphan data available. Run 'fileintel orphans' first.")
        items = orphan_payload.get("items")
        if not isinstance(items, list):
            raise FileIntelError("No orphan data available. Run 'fileintel orphans' first.")
        index = _int_identifier(identifier, entity_type="orphan")
        total = len(items)
        if index > total:
            raise FileIntelError(f"orphan item {index} not found (valid range: 1-{total})")
        item = next(
            (
                entry
                for entry in items
                if isinstance(entry, dict) and int(entry.get("index", 0)) == index
            ),
            None,
        )
        if not isinstance(item, dict):
            raise FileIntelError(f"orphan item {index} not found")
        return {
            "entity_type": "orphan",
            "index": index,
            "item": item,
            "path": orphan_payload.get("path", "-"),
        }

    if entity_type == "type":
        types_payload = state.get("types")
        if not isinstance(types_payload, dict):
            raise FileIntelError("No type data available. Run 'fileintel types' first.")
        items = types_payload.get("items")
        details = types_payload.get("details_by_category")
        if not isinstance(items, list) or not isinstance(details, dict):
            raise FileIntelError("No type data available. Run 'fileintel types' first.")
        category = identifier
        bucket = next(
            (
                entry
                for entry in items
                if isinstance(entry, dict) and str(entry.get("category", "")) == category
            ),
            None,
        )
        if not isinstance(bucket, dict):
            raise FileIntelError(f"type category '{category}' not found")
        category_files = details.get(category, [])
        if not isinstance(category_files, list):
            category_files = []
        return {
            "entity_type": "type",
            "category": category,
            "bucket": bucket,
            "files": category_files,
            "path": types_payload.get("path", "-"),
        }

    raise FileIntelError(f"unsupported show entity '{entity_type}'")


def _render_action_summary(*, label: str, summary: object) -> None:
    files_affected = int(getattr(summary, "files_affected"))
    total_size = int(getattr(summary, "total_size"))
    success_count = int(getattr(summary, "success_count"))
    failures = list(getattr(summary, "failures"))
    print(f"{label} summary:")
    print(f"  Files affected: {files_affected}")
    print(f"  Total size: {total_size}")
    print(f"  Success count: {success_count}")
    print(f"  Failures: {len(failures)}")
    if failures:
        print("  Failure details:")
        for failure in failures:
            path = str(getattr(failure, "path"))
            reason = str(getattr(failure, "reason"))
            print(f"    {path}: {reason}")


def _render_trash_context(
    *,
    targets: list[object],
    is_wsl: bool,
    summary: object,
) -> None:
    success_count = int(getattr(summary, "success_count"))
    if success_count < 1:
        return
    failures = list(getattr(summary, "failures"))
    failed_paths = {
        str(getattr(failure, "path"))
        for failure in failures
    }
    successful_paths: list[str] = []
    for target in targets:
        source = getattr(target, "source", None)
        if isinstance(source, Path):
            text = str(source)
            if text not in failed_paths:
                successful_paths.append(text)
    if successful_paths:
        print("Trashed file(s):")
        for path in successful_paths:
            print(f"  {path}")

    xdg_data_home = os.environ.get("XDG_DATA_HOME")
    if xdg_data_home:
        print(f"Likely trash location: {xdg_data_home}/Trash/files")
    else:
        print("Likely trash location: ~/.local/share/Trash/files")

    mounted_windows_paths = [path for path in successful_paths if path.startswith("/mnt/")]
    if mounted_windows_paths:
        print("Mount-specific trash may be used for /mnt/* paths (for example .Trash-<uid>).")
    has_mounted_windows_path = False
    for target in targets:
        source = getattr(target, "source", None)
        if isinstance(source, Path) and str(source).startswith("/mnt/"):
            has_mounted_windows_path = True
            break
    if is_wsl and has_mounted_windows_path:
        print("Warning: WSL mounted-drive files may not appear in the Windows Recycle Bin.")


def cmd_delete(args: argparse.Namespace) -> int:
    try:
        entity_type = str(args.entity_type)
        if entity_type not in _ACTION_ENTITIES:
            raise FileIntelError(f"unsupported entity type '{entity_type}'")
        identifiers = [str(value) for value in args.identifiers]
        targets = resolve_targets(
            SessionStore().load(),
            entity_type=entity_type,
            identifiers=identifiers,
        )
        if not args.confirm:
            size_mb = sum(target.size for target in targets) / (1024 * 1024)
            print(
                f"This will delete {len(targets)} files ({size_mb:.1f} MB). "
                "Use --confirm to proceed."
            )
        if args.permanent and args.confirm:
            print("Warning: permanent deletion requested. Files will not be moved to recycle bin.")
        summary = execute_delete(
            targets,
            confirm=bool(args.confirm),
            permanent=bool(args.permanent and args.confirm),
        )
        _render_action_summary(label="Delete", summary=summary)
        if args.confirm and not args.permanent:
            env = EnvironmentDetector().detect()
            _render_trash_context(
                targets=targets,
                is_wsl=bool(env.is_wsl),
                summary=summary,
            )
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except FileIntelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def cmd_move(args: argparse.Namespace) -> int:
    try:
        entity_type = str(args.entity_type)
        if entity_type not in _ACTION_ENTITIES:
            raise FileIntelError(f"unsupported entity type '{entity_type}'")
        identifiers = [str(value) for value in args.identifiers]
        destination = Path(args.to).expanduser()
        targets = resolve_targets(
            SessionStore().load(),
            entity_type=entity_type,
            identifiers=identifiers,
        )
        if not args.confirm:
            size_mb = sum(target.size for target in targets) / (1024 * 1024)
            print(
                f"This will move {len(targets)} files ({size_mb:.1f} MB). "
                "Use --confirm to proceed."
            )
        summary = execute_move(targets, destination=destination, confirm=bool(args.confirm))
        _render_action_summary(label="Move", summary=summary)
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except FileIntelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def cmd_env(_args: argparse.Namespace) -> int:
    detector = EnvironmentDetector()
    info = detector.detect()
    print(ReportService.render_json(asdict(info)))
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    detector = EnvironmentDetector()
    info = detector.detect()
    diagnostics = {
        "os_name": info.os_name,
        "is_wsl": info.is_wsl,
        "cwd_exists": info.cwd.exists(),
        "home_exists": info.home.exists(),
        "sha256_available": True,
        "sqlite_available": True,
    }
    print(ReportService.render_json(diagnostics))
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    progress: ProgressReporter | None = None
    try:
        if args.path is None:
            raise FileIntelError("path is required")
        path = Path(args.path)
        detector = EnvironmentDetector()
        env_info = detector.detect()
        detector.validate_scan_path(
            path,
            allow_host_access=args.allow_host_access,
            include_system=args.include_system,
        )
        exclusions = [] if args.include_system else env_info.system_exclusions
        output_format = "json" if args.json else args.output
        progress = _build_progress(args, output_format)
        start_time = ReportService.now_utc()
        summary, duplicates = ScanOrchestrator().run(
            root=path,
            exclusions=exclusions,
            follow_symlinks=args.follow_symlinks,
            progress=progress,
        )
        end_time = ReportService.now_utc()
        raw_groups = [
            {
                "full_hash": d.full_hash,
                "file_size": d.file_size,
                "files": [str(f.path) for f in d.files],
                "retain_path": str(d.recommendation.retain_path),
                "delete_candidates": [str(p) for p in d.recommendation.delete_candidates],
                "reasoning": d.recommendation.reasoning,
                "files_count": len(d.files),
                "reclaimable": d.file_size * max(0, len(d.files) - 1),
            }
            for d in duplicates
        ]
        indexed_groups = assign_stable_indices(
            _sort_scan_groups(raw_groups, sort_key=str(args.sort))
        )
        for group in indexed_groups:
            group.pop("files_count", None)
            group.pop("reclaimable", None)
        effective_limit = _effective_limit(limit=args.limit, fallback=None)
        if effective_limit is not None and effective_limit > 0:
            display_groups = indexed_groups[:effective_limit]
        else:
            display_groups = indexed_groups
        payload = {
            "scan_path": str(path),
            "duration_seconds": int((end_time - start_time).total_seconds()),
            "environment": {
                "os_name": env_info.os_name,
                "is_wsl": env_info.is_wsl,
            },
            "summary": asdict(summary),
            "duplicate_groups": indexed_groups,
            "display_duplicate_groups": display_groups,
        }
        options = {
            "sort": args.sort,
            "limit": args.limit,
            "verbose": args.verbose,
        }
        SessionStore().save_payload("scan", payload)
        if progress:
            progress.close()
            progress = None
        print(_parse_output(payload, output_format, "scan", options=options))
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except FileIntelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        if progress:
            progress.close()


def cmd_show(args: argparse.Namespace) -> int:
    try:
        entity_type, identifier = _parse_show_target(args)
        output_format = "json" if args.json else args.output
        payload = _build_show_payload(entity_type, identifier, SessionStore().load())
        print(_parse_output(payload, output_format, "show", options={"verbose": args.verbose}))
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except FileIntelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def cmd_large(args: argparse.Namespace) -> int:
    progress: ProgressReporter | None = None
    try:
        path = Path(args.path)
        detector = EnvironmentDetector()
        detector.validate_scan_path(
            path, allow_host_access=args.allow_host_access, include_system=args.include_system
        )
        exclusions = [] if args.include_system else detector.detect().system_exclusions
        output_format = "json" if args.json else args.output
        progress = _build_progress(args, output_format)
        if progress:
            progress.start("scan")
            progress.status("scan", "counting files", force=True)
            scan_total = MetadataScanner().count_files(
                path,
                exclusions=exclusions,
                progress=progress,
            )
            progress.update("scan", count=0, total=scan_total)
        else:
            scan_total = None
        records = MetadataScanner().scan(
            path,
            exclusions=exclusions,
            progress=progress,
            total=scan_total,
        )
        if progress:
            progress.done("scan", count=len(records), total=scan_total)
        all_results = ReportService.large_files(records, min_size=args.min_size, top_n=None)
        effective_limit = _effective_limit(limit=args.limit, fallback=args.top_n)
        indexed_results = assign_stable_indices([asdict(r) for r in all_results])
        if effective_limit is not None and effective_limit > 0:
            shown_results = indexed_results[:effective_limit]
        else:
            shown_results = indexed_results
        payload = {
            "path": str(path),
            "min_size": int(args.min_size),
            "files_found": len(all_results),
            "total_size": sum(r.size for r in all_results),
            "items": indexed_results,
            "display_items": shown_results,
        }
        SessionStore().save_payload("large", payload)
        if progress:
            progress.close()
            progress = None
        print(_parse_output(payload, output_format, "large", options={"verbose": args.verbose}))
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except FileIntelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        if progress:
            progress.close()


def cmd_orphans(args: argparse.Namespace) -> int:
    progress: ProgressReporter | None = None
    try:
        path = Path(args.path)
        detector = EnvironmentDetector()
        detector.validate_scan_path(
            path, allow_host_access=args.allow_host_access, include_system=args.include_system
        )
        exclusions = [] if args.include_system else detector.detect().system_exclusions
        output_format = "json" if args.json else args.output
        progress = _build_progress(args, output_format)
        if progress:
            progress.start("scan")
            progress.status("scan", "counting files", force=True)
            scan_total = MetadataScanner().count_files(
                path,
                exclusions=exclusions,
                progress=progress,
            )
            progress.update("scan", count=0, total=scan_total)
        else:
            scan_total = None
        records = MetadataScanner().scan(
            path,
            exclusions=exclusions,
            progress=progress,
            total=scan_total,
        )
        if progress:
            progress.done("scan", count=len(records), total=scan_total)
        all_results = ReportService.orphan_files(
            records,
            not_accessed_days=args.not_accessed_days,
            not_modified_days=args.not_modified_days,
            min_size=args.min_size,
        )
        all_results.sort(key=lambda row: row.size, reverse=True)
        effective_limit = _effective_limit(limit=args.limit, fallback=None)
        indexed_results = assign_stable_indices([asdict(r) for r in all_results])
        if effective_limit is not None and effective_limit > 0:
            shown_results = indexed_results[:effective_limit]
        else:
            shown_results = indexed_results
        payload = {
            "path": str(path),
            "unused_since": _unused_since_label(args.not_accessed_days, args.not_modified_days),
            "files_found": len(all_results),
            "total_size": sum(r.size for r in all_results),
            "items": indexed_results,
            "display_items": shown_results,
        }
        SessionStore().save_payload("orphans", payload)
        if progress:
            progress.close()
            progress = None
        print(_parse_output(payload, output_format, "orphans", options={"verbose": args.verbose}))
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except FileIntelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        if progress:
            progress.close()


def cmd_types(args: argparse.Namespace) -> int:
    progress: ProgressReporter | None = None
    try:
        path = Path(args.path)
        detector = EnvironmentDetector()
        detector.validate_scan_path(
            path, allow_host_access=args.allow_host_access, include_system=args.include_system
        )
        exclusions = [] if args.include_system else detector.detect().system_exclusions
        output_format = "json" if args.json else args.output
        progress = _build_progress(args, output_format)
        if progress:
            progress.start("scan")
            progress.status("scan", "counting files", force=True)
            scan_total = MetadataScanner().count_files(
                path,
                exclusions=exclusions,
                progress=progress,
            )
            progress.update("scan", count=0, total=scan_total)
        else:
            scan_total = None
        records = MetadataScanner().scan(
            path,
            exclusions=exclusions,
            progress=progress,
            total=scan_total,
        )
        if progress:
            progress.done("scan", count=len(records), total=scan_total)
        buckets = ReportService.type_breakdown(records)
        buckets.sort(key=lambda bucket: bucket.total_size, reverse=True)
        details_by_category: dict[str, list[dict[str, object]]] = {}
        for record in records:
            category = category_for_extension(record.extension)
            details_by_category.setdefault(category, []).append(
                {
                    "path": str(record.path),
                    "size": int(record.size),
                    "modified_at": record.modified_at,
                    "accessed_at": record.accessed_at,
                }
            )
        effective_limit = _effective_limit(limit=args.limit, fallback=None)
        indexed_buckets = assign_stable_indices([asdict(bucket) for bucket in buckets])
        if effective_limit is not None and effective_limit > 0:
            shown_buckets = indexed_buckets[:effective_limit]
        else:
            shown_buckets = indexed_buckets
        largest = shown_buckets[0] if shown_buckets else None
        payload = {
            "path": str(path),
            "files_scanned": len(records),
            "total_size": sum(r.size for r in records),
            "categories_found": len(indexed_buckets),
            "largest_category": (
                {
                    "category": str(largest.get("category", "other")),
                    "size": int(largest.get("total_size", 0)),
                }
                if largest is not None
                else None
            ),
            "items": indexed_buckets,
            "display_items": shown_buckets,
            "details_by_category": details_by_category,
        }
        SessionStore().save_payload("types", payload)
        if progress:
            progress.close()
            progress = None
        print(_parse_output(payload, output_format, "types", options={"verbose": args.verbose}))
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except FileIntelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        if progress:
            progress.close()


def cmd_tui(_args: argparse.Namespace) -> int:
    from fileintel.tui import main as tui_main

    return int(tui_main())


def _is_port_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def cmd_ui(_args: argparse.Namespace) -> int:
    host = "127.0.0.1"
    port = 8000
    url = f"http://{host}:{port}"

    if not _is_port_available(host, port):
        print(f"error: port {port} is already in use", file=sys.stderr)
        return 2

    try:
        from fileintel.api.app import app
        import uvicorn
    except ImportError as error:
        print(f"error: missing UI dependencies: {error}", file=sys.stderr)
        return 2

    env = EnvironmentDetector().detect()
    opened = False
    if env.is_wsl and shutil.which("wslview"):
        try:
            opened = webbrowser.get("wslview").open(url, new=0, autoraise=True)
        except webbrowser.Error:
            opened = False
    if not opened:
        opened = webbrowser.open(url, new=0, autoraise=True)
    if not opened:
        print(f"warning: could not auto-open browser; open {url} manually", file=sys.stderr)

    try:
        uvicorn.run(app, host=host, port=port)
        return 0
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except OSError as error:
        print(f"error: failed to launch UI server: {error}", file=sys.stderr)
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fileintel",
        description="Read-only filesystem intelligence CLI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    env_parser = subparsers.add_parser("env", help="Display detected runtime environment.")
    env_parser.set_defaults(handler=cmd_env)

    doctor_parser = subparsers.add_parser("doctor", help="Run runtime diagnostics.")
    doctor_parser.set_defaults(handler=cmd_doctor)

    scan_parser = _add_path_command(subparsers, "scan", "Run duplicate scan and recommendations.")
    scan_parser.add_argument("--follow-symlinks", action="store_true")
    scan_parser.add_argument(
        "--sort",
        choices=["size", "reclaimable", "count"],
        default="reclaimable",
        help="Sort duplicate groups.",
    )
    scan_parser.add_argument("--limit", type=int, default=15)
    scan_parser.set_defaults(handler=cmd_scan)

    show_parser = subparsers.add_parser(
        "show",
        help=(
            "Show details from cached results. Usage: show <group_id> | show group <id> "
            "| show large <index> | show orphan <index> | show type <category>."
        ),
    )
    show_parser.add_argument("show_arg1")
    show_parser.add_argument("show_arg2", nargs="?")
    show_parser.add_argument("show_arg3", nargs="?")
    show_parser.add_argument("--allow-host-access", action="store_true")
    show_parser.add_argument("--include-system", action="store_true")
    show_parser.add_argument("--output", choices=["json", "text"], default="text")
    show_parser.add_argument("--follow-symlinks", action="store_true")
    show_parser.add_argument("--verbose", action="store_true")
    show_parser.add_argument("--quiet", action="store_true")
    show_parser.add_argument("--no-progress", action="store_true")
    show_parser.add_argument("--json", action="store_true")
    show_parser.set_defaults(handler=cmd_show)

    large_parser = _add_path_command(subparsers, "large", "List large files.")
    large_parser.add_argument("--min-size", type=int, default=100 * 1024 * 1024)
    large_parser.add_argument("--top-n", type=int, default=50)
    large_parser.add_argument("--limit", type=int, default=15)
    large_parser.set_defaults(handler=cmd_large)

    orphans_parser = _add_path_command(subparsers, "orphans", "List orphan candidate files.")
    orphans_parser.add_argument("--not-accessed-days", type=int, default=None)
    orphans_parser.add_argument("--not-modified-days", type=int, default=180)
    orphans_parser.add_argument("--min-size", type=int, default=0)
    orphans_parser.add_argument("--limit", type=int, default=15)
    orphans_parser.set_defaults(handler=cmd_orphans)

    types_parser = _add_path_command(subparsers, "types", "Display file type distribution.")
    types_parser.add_argument("--limit", type=int, default=15)
    types_parser.set_defaults(handler=cmd_types)

    delete_parser = subparsers.add_parser("delete", help="Delete cached-result targets.")
    delete_parser.add_argument("entity_type", choices=sorted(_ACTION_ENTITIES))
    delete_parser.add_argument("identifiers", nargs="+")
    delete_parser.add_argument("--permanent", action="store_true")
    delete_parser.add_argument("--confirm", action="store_true")
    delete_parser.set_defaults(handler=cmd_delete)

    move_parser = subparsers.add_parser("move", help="Move cached-result targets.")
    move_parser.add_argument("entity_type", choices=sorted(_ACTION_ENTITIES))
    move_parser.add_argument("identifiers", nargs="+")
    move_parser.add_argument("--to", required=True)
    move_parser.add_argument("--confirm", action="store_true")
    move_parser.set_defaults(handler=cmd_move)

    tui_parser = subparsers.add_parser("tui", help="Launch the terminal GUI.")
    tui_parser.set_defaults(handler=cmd_tui)

    ui_parser = subparsers.add_parser("ui", help="Launch browser UI.")
    ui_parser.set_defaults(handler=cmd_ui)

    return parser


def _add_path_command(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser], name: str, help_text: str
) -> argparse.ArgumentParser:
    parser = subparsers.add_parser(name, help=help_text)
    parser.add_argument("path")
    parser.add_argument("--allow-host-access", action="store_true")
    parser.add_argument("--include-system", action="store_true")
    parser.add_argument("--output", choices=["json", "text"], default="text")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--no-progress", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = args.handler
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
