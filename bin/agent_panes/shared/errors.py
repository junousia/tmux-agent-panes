"""Shared failure contract for application and adapters."""


class Failure(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def require(condition, message):
    if not condition:
        raise Failure("invalid_request", message)
