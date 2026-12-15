import dataclasses


@dataclasses.dataclass(frozen=True)
class InvoiceEmail:
    """Represents an email containing invoice details."""

    subject: str
    message: str
    to_recipients: list[str]
