from __future__ import annotations

import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from fileintel.domain.models import FileRecord


class SQLiteRepository:
    def __init__(self) -> None:
        self._temp_file = tempfile.NamedTemporaryFile(prefix="fileintel_", suffix=".db", delete=False)
        self.db_path = Path(self._temp_file.name)
        self._temp_file.close()
        self.conn = sqlite3.connect(self.db_path)
        self._configure_connection()
        self._init_schema()

    def close(self) -> None:
        self.conn.close()
        if self.db_path.exists():
            self.db_path.unlink()

    def _configure_connection(self) -> None:
        self.conn.execute("PRAGMA journal_mode = WAL;")
        self.conn.execute("PRAGMA synchronous = NORMAL;")

    def _init_schema(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY,
                path TEXT NOT NULL,
                size INTEGER NOT NULL,
                created_at DATETIME,
                modified_at DATETIME,
                accessed_at DATETIME,
                extension TEXT,
                partial_hash TEXT,
                full_hash TEXT
            );
            """
        )
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_size ON files(size);")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_partial_hash ON files(partial_hash);")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_full_hash ON files(full_hash);")
        self.conn.commit()

    def insert_records(self, records: list[FileRecord]) -> None:
        payload = [
            (
                str(record.path),
                record.size,
                record.created_at.isoformat() if record.created_at else None,
                record.modified_at.isoformat() if record.modified_at else None,
                record.accessed_at.isoformat() if record.accessed_at else None,
                record.extension,
            )
            for record in records
        ]
        self.conn.executemany(
            """
            INSERT INTO files(path, size, created_at, modified_at, accessed_at, extension)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            payload,
        )
        self.conn.commit()

    def count_files(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) FROM files;").fetchone()
        return int(row[0]) if row else 0

    def fetch_size_collision_rows(self) -> list[tuple[int, str, int]]:
        cursor = self.conn.execute(
            """
            SELECT id, path, size
            FROM files
            WHERE size IN (
                SELECT size
                FROM files
                GROUP BY size
                HAVING COUNT(*) > 1
            );
            """
        )
        return [(int(row[0]), str(row[1]), int(row[2])) for row in cursor.fetchall()]

    def fetch_partial_collision_rows(self) -> list[tuple[int, str]]:
        cursor = self.conn.execute(
            """
            SELECT id, path
            FROM files
            WHERE partial_hash IN (
                SELECT partial_hash
                FROM files
                WHERE partial_hash IS NOT NULL
                GROUP BY partial_hash
                HAVING COUNT(*) > 1
            );
            """
        )
        return [(int(row[0]), str(row[1])) for row in cursor.fetchall()]

    def update_partial_hashes(self, rows: list[tuple[str | None, int]]) -> None:
        self.conn.executemany("UPDATE files SET partial_hash=? WHERE id=?;", rows)
        self.conn.commit()

    def update_full_hashes(self, rows: list[tuple[str | None, int]]) -> None:
        self.conn.executemany("UPDATE files SET full_hash=? WHERE id=?;", rows)
        self.conn.commit()

    def duplicate_hashes(self) -> list[str]:
        cursor = self.conn.execute(
            """
            SELECT full_hash
            FROM files
            WHERE full_hash IS NOT NULL
            GROUP BY full_hash
            HAVING COUNT(*) > 1;
            """
        )
        return [str(row[0]) for row in cursor.fetchall()]

    def files_for_hash(self, full_hash: str) -> list[FileRecord]:
        cursor = self.conn.execute(
            """
            SELECT path, size, created_at, modified_at, accessed_at, extension
            FROM files
            WHERE full_hash = ?;
            """,
            (full_hash,),
        )
        rows = cursor.fetchall()
        result: list[FileRecord] = []
        for row in rows:
            created_at = _parse_dt(row[2])
            modified_at = _parse_dt(row[3])
            accessed_at = _parse_dt(row[4])
            result.append(
                FileRecord(
                    path=Path(str(row[0])),
                    size=int(row[1]),
                    created_at=created_at,
                    modified_at=modified_at,
                    accessed_at=accessed_at,
                    extension=str(row[5]),
                )
            )
        return result

    def reclaimable_bytes(self) -> int:
        row = self.conn.execute(
            """
            SELECT COALESCE(SUM((cnt - 1) * size_per_file), 0) AS reclaimable
            FROM (
                SELECT full_hash, COUNT(*) AS cnt, MIN(size) AS size_per_file
                FROM files
                WHERE full_hash IS NOT NULL
                GROUP BY full_hash
                HAVING COUNT(*) > 1
            );
            """
        ).fetchone()
        return int(row[0]) if row else 0


def _parse_dt(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value)
