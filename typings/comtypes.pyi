"""The part of comtypes 1.5 that AcoustiCurve uses. Only installed on Windows."""

def _shutdown() -> None:
    """Runs at the end of the program, on its first thread."""
