class ScannerExecutionError(RuntimeError):
    """Raised when a scanner cannot complete its analysis."""

    def __init__(self, scanner: str, message: str):
        self.scanner = scanner
        super().__init__(message)
