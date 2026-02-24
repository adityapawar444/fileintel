import os
import subprocess
import sys
from pathlib import Path


def test_env_command_smoke() -> None:
    root = Path(__file__).resolve().parents[2]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root / "src")
    completed = subprocess.run(
        [sys.executable, "-m", "fileintel", "env"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        cwd=root,
    )
    assert completed.returncode == 0
    assert '"os_name"' in completed.stdout
