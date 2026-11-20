"""Exceptions raised by the service layer."""


class BusinessRuleError(Exception):
    """A business rule was violated.

    Services raise it with a user-facing message; routes catch it and flash
    the message instead of duplicating the rule check.
    """

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message
