import datetime

from django.contrib.auth.models import User
from django.db.models import QuerySet
from django.utils import timezone

from accounts.models import Company

from .models import BillingRun
from .models import BillingRunStatus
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


def create_billing_run(run_date: datetime.date, company: Company, created_by: User) -> BillingRun:
    return BillingRun.objects.create(
        month=run_date,
        company=company,
        created_by=created_by,
        status=BillingRunStatus.PENDING,
    )


def mark_billing_run_complete(billing_run: BillingRun, new_invoice_count: int) -> None:
    billing_run.invoice_count = new_invoice_count
    billing_run.status = BillingRunStatus.COMPLETED
    billing_run.completed_at = timezone.now()
    billing_run.save(update_fields=["invoice_count", "status", "completed_at"])


def mark_billing_run_failed(billing_run: BillingRun) -> None:
    billing_run.status = BillingRunStatus.FAILED
    billing_run.save(update_fields=["status"])
