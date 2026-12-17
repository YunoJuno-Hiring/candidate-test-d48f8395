import datetime
import decimal

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from accounts.models import Company
from contracts.models import TimesheetEntry

from .models import BillingRun
from .models import BillingRunStatus
from .models import Invoice
from .models import InvoiceDeliveryStatus
from .models import InvoiceLineItem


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


# See CANDIDATE_NOTES.md for my assumption about 1 FTE working day = 8 hours for this exercise
_FTE_DEFAULT_HOURS: int = 8


def create_invoices(
    start_date: datetime.date, end_date: datetime.date, company: Company, billing_run: BillingRun
) -> list[Invoice]:
    """
    Creates invoices in the DB for the given company and date range.

    Returns a list of any new invoice model instances created.
    """
    new_invoices: list[Invoice] = []
    with transaction.atomic():
        billed_entry_ids = InvoiceLineItem.objects.values("timesheet_entry_id")
        timesheets = list(
            TimesheetEntry.objects.select_for_update()
            .filter(
                contract__company=company,
                status=TimesheetEntry.STATUS_APPROVED,
                date__gte=start_date,
                date__lt=end_date,
            )
            # Note that this isn't scalable: as timesheet and line item records grow, this query would have
            # ever-worsening performance. In a prod system one simple way to handle this is to have a non-standard
            # relationship between parent (timesheet) and child (line item) records: add a nullable foreign key on the
            # timesheet to the line item record.
            # This makes it trivial to select all approved (and other relevant criteria) timesheet entries that have a
            # null line item fkey that need to be considered for invoicing. This is really handy from a technical
            # operations point of view, but the trade off is that data centric people don't tend to like it, given it
            # doesn't align with conventional data modelling approaches of having the fkey on the child/derived record.
            .exclude(id__in=billed_entry_ids)
            .select_related("contract", "contract__freelancer", "contract__freelancer__user")
            .order_by("contract__freelancer_id", "date")
        )

        grouped = {}
        for timesheet in timesheets:
            freelancer_id = timesheet.contract.freelancer_id
            grouped.setdefault(freelancer_id, []).append(timesheet)

        for freelancer_entries in grouped.values():
            freelancer = freelancer_entries[0].contract.freelancer
            # See CANDIDATE_NOTES.md about this limiting assumption of only one invoice per freelancer/company/month.
            existing = Invoice.objects.filter(
                company=company,
                freelancer=freelancer,
                month=start_date,
            ).exists()
            if existing:
                continue

            invoice_defaults = {"billing_run": billing_run, "total": decimal.Decimal("0.00")}
            invoice, created = Invoice.objects.get_or_create(
                company=company,
                freelancer=freelancer,
                month=start_date,
                defaults=invoice_defaults,
            )
            if not created:
                continue

            # It's probably OK that we modify the total on the invoice record here, given we're doing it within the same
            # DB transaction as the initial invoice record creation. Would be a problem if done in two separate txns.
            total = decimal.Decimal("0.00")
            for entry in freelancer_entries:
                amount = (entry.contract.daily_rate * entry.hours / decimal.Decimal(_FTE_DEFAULT_HOURS)).quantize(
                    decimal.Decimal("0.01"), rounding=decimal.ROUND_HALF_UP
                )
                InvoiceLineItem.objects.create(
                    invoice=invoice,
                    contract=entry.contract,
                    timesheet_entry=entry,
                    date=entry.date,
                    hours=entry.hours,
                    daily_rate=entry.contract.daily_rate,
                    amount=amount,
                )
                total += amount

            invoice.total = total.quantize(decimal.Decimal("0.01"), rounding=decimal.ROUND_HALF_UP)
            invoice.save(update_fields=["total", "updated_at"])
            new_invoices.append(invoice)

    return new_invoices
