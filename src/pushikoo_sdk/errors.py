from .models import Error


class PluginError(Exception):
    """Only include safe, user-visible information here."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        action_url: str | None = None,
    ):
        super().__init__(message)
        self.error = Error(
            code=code, message=message, retryable=retryable, action_url=action_url
        )


class ActionRequired(PluginError):
    def __init__(
        self,
        message: str,
        action_url: str | None = None,
        *,
        retryable: bool = True,
    ):
        super().__init__(
            "action_required", message, retryable=retryable, action_url=action_url
        )
