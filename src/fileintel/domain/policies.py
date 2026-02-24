from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from fileintel.domain.models import FileRecord, Recommendation

SYSTEM_EXCLUSIONS: dict[str, list[str]] = {
    "linux": ["/proc", "/sys", "/dev", "/run"],
    "darwin": ["/System", "/private/var", "/private/tmp"],
    "windows": [r"C:\Windows", r"C:\Program Files", r"C:\Program Files (x86)"],
}

TYPE_CATEGORY_MAP: dict[str, str] = {
    ".jpg": "Images",
    ".jpeg": "Images",
    ".png": "Images",
    ".gif": "Images",
    ".bmp": "Images",
    ".mp4": "Videos",
    ".mov": "Videos",
    ".mkv": "Videos",
    ".pdf": "Documents",
    ".doc": "Documents",
    ".docx": "Documents",
    ".txt": "Documents",
    ".zip": "Archives",
    ".tar": "Archives",
    ".gz": "Archives",
    ".7z": "Archives",
    ".py": "Code",
    ".js": "Code",
    ".ts": "Code",
    ".java": "Code",
    ".go": "Code",
    ".rs": "Code",
    ".mp3": "Audio",
    ".wav": "Audio",
    ".flac": "Audio",
}


def default_system_exclusions(os_name: str) -> list[Path]:
    return [Path(p) for p in SYSTEM_EXCLUSIONS.get(os_name.lower(), [])]


def is_wsl_host_path(path: Path) -> bool:
    return str(path).startswith("/mnt/")


def is_path_excluded(path: Path, exclusions: Sequence[Path]) -> bool:
    path_resolved = path.resolve()
    for excluded in exclusions:
        try:
            excluded_resolved = excluded.resolve()
        except FileNotFoundError:
            excluded_resolved = excluded
        if path_resolved == excluded_resolved or excluded_resolved in path_resolved.parents:
            return True
    return False


def category_for_extension(extension: str) -> str:
    return TYPE_CATEGORY_MAP.get(extension.lower(), "Other")


def choose_retention_recommendation(
    files: Sequence[FileRecord], folder_priority: Sequence[Path] | None = None
) -> Recommendation:
    if not files:
        raise ValueError("duplicate group cannot be empty")

    priority = list(folder_priority or [])

    def sort_key(record: FileRecord) -> tuple[int, float, float, float, str]:
        folder_score = _folder_score(record.path, priority)
        accessed = record.accessed_at.timestamp() if record.accessed_at else 0.0
        modified = record.modified_at.timestamp() if record.modified_at else 0.0
        created = record.created_at.timestamp() if record.created_at else 0.0
        # Oldest creation time preferred for tie-break based on spec order.
        return (folder_score, accessed, modified, -created, str(record.path))

    retain = max(files, key=sort_key)
    delete_candidates = [f.path for f in files if f.path != retain.path]
    reasoning = (
        "Retained by priority order: folder priority, most recent access, "
        "most recent modification, oldest creation."
    )
    return Recommendation(retain_path=retain.path, delete_candidates=delete_candidates, reasoning=reasoning)


def _folder_score(path: Path, priority: Sequence[Path]) -> int:
    if not priority:
        return 0
    for idx, folder in enumerate(priority):
        try:
            if folder.resolve() == path.resolve().parent or folder.resolve() in path.resolve().parents:
                return len(priority) - idx
        except FileNotFoundError:
            if str(path).startswith(str(folder)):
                return len(priority) - idx
    return 0
