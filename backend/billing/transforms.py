import decimal

from .dto import InvoiceEmail
from .models import Invoice


def build_invoice_email(invoice: Invoice) -> InvoiceEmail:
    billable_hours = sum(
        (line.hours for line in invoice.line_items.all()),
        decimal.Decimal("0.00"),
    )
    # Real email rendering would likely be done via a templating system like Jinja2/Django's own templating language
    line_summary = "\n".join(
        f"- {line_item.date}: {line_item.hours} hours @ {line_item.daily_rate} = {line_item.amount}"
        for line_item in invoice.line_items.all()
    )
    message = (
        f"Invoice ID: {invoice.id}\n"
        f"Billing month: {invoice.month.strftime('%Y-%m')}\n"
        f"Company: {invoice.company.name}\n"
        f"Freelancer: {invoice.freelancer.name}\n"
        f"Billable hours: {billable_hours}\n"
        f"Total: {invoice.total}\n\n"
        f"Line items:\n{line_summary}"
    )
    return InvoiceEmail(
        subject=f"Invoice {invoice.id} - {invoice.month.strftime('%Y-%m')}",
        message=message,
        to_recipients=[invoice.freelancer.user.email, invoice.company.billing_email],
    )
