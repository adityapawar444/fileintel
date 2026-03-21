from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from fileintel.api.routers.duplicates import router as duplicates_router
from fileintel.api.routers.large import router as large_router
from fileintel.api.routers.operations import router as operations_router
from fileintel.api.routers.scan import router as scan_router

app = FastAPI(title="fileintel", version="0.1.0")


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "fileintel", "status": "running"}


app.include_router(scan_router)
app.include_router(duplicates_router)
app.include_router(large_router)
app.include_router(operations_router)


def _resolve_ui_dir() -> Path:
    if getattr(sys, "frozen", False):
        base_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
        bundled_dir = base_path / "fileintel" / "ui"
        if bundled_dir.exists():
            return bundled_dir
    return Path(__file__).resolve().parents[1] / "ui"


app.mount("/", StaticFiles(directory=str(_resolve_ui_dir()), html=True), name="ui")
