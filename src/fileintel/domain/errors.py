class FileIntelError(Exception):
    """Base domain error for FileIntel."""


class ValidationError(FileIntelError):
    """Raised when user input or runtime environment is invalid."""


class EnvironmentAccessError(FileIntelError):
    """Raised when environment-specific access rules block a scan."""
