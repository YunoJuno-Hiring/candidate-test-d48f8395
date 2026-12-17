from django.core.mail import send_mail

from billing.dto import InvoiceEmail


def send_invoice_email(invoice_email: InvoiceEmail) -> bool:
    """Return True if successfully dispatched to email service, False otherwise."""
    try:
        sent = bool(send_mail(invoice_email.subject, invoice_email.message, None, invoice_email.to_recipients))
    except Exception:  # noqa: BLE001  # not critical for this exercise - see comment below
        # In a real system we'd probably want more nuance here to try and detect retryable conditions, putting it into a
        # status that allows for retries, rather than a terminal failed status. Also: logging.
        sent = False
    return sent
