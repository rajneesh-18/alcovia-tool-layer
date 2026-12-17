"""The one exception tools raise to refuse a call."""

FORBIDDEN = "forbidden"
NOT_FOUND = "not_found"
INVALID_REQUEST = "invalid_request"
NEEDS_CLARIFICATION = "needs_clarification"


class ToolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message
