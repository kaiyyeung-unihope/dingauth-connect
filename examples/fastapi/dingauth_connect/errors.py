class ConnectorError(Exception):
    """Maps to {"error": {"code", "message"}}; message is shown verbatim to DingAuth administrators."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
