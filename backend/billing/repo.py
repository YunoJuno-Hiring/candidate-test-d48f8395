import datetime

from django.db.models import QuerySet

from accounts.models import Company

from .models import Invoice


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
