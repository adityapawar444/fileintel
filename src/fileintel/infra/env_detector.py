from __future__ import annotations

import os
import platform
from pathlib import Path

from fileintel.domain.errors import EnvironmentAccessError, ValidationError
from fileintel.domain.models import EnvironmentInfo
from fileintel.domain.policies import default_system_exclusions, is_path_excluded, is_wsl_host_path


class EnvironmentDetector:
    def detect(self) -> EnvironmentInfo:
        os_name = platform.system().lower()
        is_wsl = self._is_wsl()
        exclusions = default_system_exclusions(os_name)
        return EnvironmentInfo(
            os_name=os_name,
            is_wsl=is_wsl,
            home=Path.home(),
            cwd=Path.cwd(),
            system_exclusions=exclusions,
        )

    def validate_scan_path(
        self,
        path: Path,
        *,
        allow_host_access: bool,
        include_system: bool,
    ) -> None:
        if not path.exists():
            raise ValidationError(f"path does not exist: {path}")
        if not path.is_dir():
            raise ValidationError(f"path is not a directory: {path}")

        info = self.detect()
        if info.is_wsl and is_wsl_host_path(path) and not allow_host_access:
            raise EnvironmentAccessError("WSL host path requires --allow-host-access")

        if not include_system and is_path_excluded(path, info.system_exclusions):
            raise EnvironmentAccessError("path is system-protected; use --include-system to override")

    @staticmethod
    def _is_wsl() -> bool:
        if platform.system().lower() != "linux":
            return False
        if "WSL_DISTRO_NAME" in os.environ:
            return True
        try:
            with open("/proc/version", "r", encoding="utf-8") as proc_version:
                return "microsoft" in proc_version.read().lower()
        except OSError:
            return False
