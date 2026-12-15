import datetime

from django.db.models import QuerySet

from accounts.models import Company

from .models import Invoice
from .models import InvoiceDeliveryStatus


def list_invoices(company: Company, month_date: datetime.date) -> QuerySet[Invoice]:
    return (
        Invoice.objects.filter(
            company=company,
            month=month_date,
        )
        .select_related("company", "freelancer")
        .order_by("id")
    )


def get_invoice_details(company: Company, id_: int) -> Invoice | None:
    try:
        return (
            Invoice.objects.select_related("company", "freelancer", "freelancer__user")
            .prefetch_related("line_items")
            .get(pk=id_, company=company)
        )
    except Invoice.DoesNotExist:
        return None


def mark_invoice_delivery_status(invoice: Invoice, sent: bool) -> None:
    invoice.delivery_status = InvoiceDeliveryStatus.SENT if sent else InvoiceDeliveryStatus.FAILED
    invoice.save(update_fields=["delivery_status", "updated_at"])
