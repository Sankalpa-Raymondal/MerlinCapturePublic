import errno


class UserError(Exception):
    """A problem the person can fix. The message is shown to them as it is."""

    def __init__(self, message, code="error"):
        super().__init__(message)
        self.code = code


def explain_os_error(e, what):
    """Plain-language message for a failed file operation."""
    if e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112):
        return f"{what} The disk is full. Free some space or choose another save folder."
    if isinstance(e, PermissionError):
        return f"{what} This computer does not allow writing there. Choose another save folder."
    if isinstance(e, FileNotFoundError):
        return f"{what} The folder cannot be found. If it is on a USB drive, check that the drive is plugged in."
    return f"{what} ({e.strerror or e})"
