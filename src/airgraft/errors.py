"""Errors with messages meant for the person running the command."""


class AirgraftError(Exception):
    """Base class. The message is shown to the user as-is."""


class SpecError(AirgraftError):
    """A spec failed schema or semantic validation. Carries every problem found."""

    def __init__(self, issues: list[str]):
        self.issues = issues
        super().__init__("\n".join(f"- {issue}" for issue in issues))


class RenderError(AirgraftError):
    pass


class BuildError(AirgraftError):
    pass


class ReleaseError(AirgraftError):
    pass


class VerifyError(AirgraftError):
    pass


class GatewayError(AirgraftError):
    pass
