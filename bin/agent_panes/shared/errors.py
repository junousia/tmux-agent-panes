"""Shared failure contract for application and adapters."""


class Failure(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


class Conflict(Failure):
    """Keep the v1 busy kind while distinguishing permanent conflicts."""
    def __init__(self, message):
        super().__init__("busy", message)


def error_body(error):
    body = dict(kind=error.kind, message=str(error))
    if isinstance(error, Conflict):
        body.update(reason="conflict", retryable=False)
    return body


def require(condition, message):
    if not condition:
        raise Failure("invalid_request", message)
