import datetime
import enum

from django.conf import settings
from django.db import models

from accounts.models import Company
from accounts.models import Freelancer
from contracts.models import Contract
from contracts.models import TimesheetEntry

# Task B implements the monthly billing run: one Invoice per
# Company × Freelancer × month, idempotent, delivered via email.
# The Invoice model (and any line-item model) belongs in this file.


class _ChoicesMixin:
    @classmethod
    def choices(cls) -> list[tuple[str, str]]:
        return [(key.name, key.value) for key in cls]


class BillingRunStatus(_ChoicesMixin, enum.StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class BillingRun(models.Model):
    """Represents an instance of requesting billing to be executed for a given company/freelancer/month triple."""
    id = models.BigAutoField(primary_key=True)
    month = models.DateField(db_comment="First calendar day of the month being billed")
    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="billing_runs",
        db_comment="Company for which this billing run was requested",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="billing_runs",
        db_comment="User who requested this billing run",
    )
    status = models.CharField(
        max_length=10,
        choices=BillingRunStatus.choices(),
        default=BillingRunStatus.PENDING.value,
        db_comment="Invoice-generation status of this billing run",
    )
    invoice_count = models.PositiveIntegerField(
        default=0,
        db_comment="Number of new invoices created by this billing run",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_comment="Timestamp when this billing run was created")
    completed_at = models.DateTimeField(
        null=True,
        blank=True,
        db_comment="Timestamp when invoice generation completed successfully, if completed",
    )

    @property
    def invoices_generated(self):
        return self.invoice_count

    def save(self, *args, **kwargs):
        if isinstance(self.month, datetime.datetime):
            self.month = self.month.date()
        if self.month:
            self.month = self.month.replace(day=1)
        super().save(*args, **kwargs)


class InvoiceDeliveryStatus(_ChoicesMixin, enum.StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class Invoice(models.Model):
    """Represents a financial invoice document to be generated and sent to a contracting company for freelancer time."""
    id = models.BigAutoField(primary_key=True)
    company = models.ForeignKey(
        Company,
        on_delete=models.PROTECT,
        related_name="invoices",
        db_comment="Company that will receive this invoice",
    )
    freelancer = models.ForeignKey(
        Freelancer,
        on_delete=models.PROTECT,
        related_name="invoices",
        db_comment="Freelancer whose work is billed on this invoice",
    )
    month = models.DateField(db_comment="First calendar day of the month covered by this invoice")
    billing_run = models.ForeignKey(
        BillingRun,
        on_delete=models.PROTECT,
        related_name="invoices",
        db_comment="Billing run that created this invoice",
    )
    total = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        db_comment="Invoice total in the relevant currency's major units",
    )
    delivery_status = models.CharField(
        max_length=10,
        choices=InvoiceDeliveryStatus.choices(),
        default=InvoiceDeliveryStatus.PENDING.value,
        db_comment="Email delivery status for this invoice",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_comment="Timestamp when this invoice was created")
    updated_at = models.DateTimeField(auto_now=True, db_comment="Timestamp when this invoice was last updated")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("company", "freelancer", "month"),
                name="billing_unique_invoice_company_freelancer_month",
            ),
            models.CheckConstraint(check=models.Q(total__gte=0), name="billing_invoice_total_nonnegative"),
        ]

    def save(self, *args, **kwargs):
        if isinstance(self.month, datetime.datetime):
            self.month = self.month.date()
        if self.month:
            self.month = self.month.replace(day=1)
        if self.pk:
            previous = Invoice.objects.only("total").get(pk=self.pk)
            if previous.total != 0 and previous.total != self.total:
                raise ValueError("Invoice totals are immutable after creation.")
        super().save(*args, **kwargs)


class InvoiceLineItem(models.Model):
    """Represents a single line item on an invoice."""
    id = models.BigAutoField(primary_key=True)
    invoice = models.ForeignKey(
        Invoice,
        on_delete=models.CASCADE,
        related_name="line_items",
        db_comment="Parent invoice that contains this line item",
    )
    contract = models.ForeignKey(
        Contract,
        on_delete=models.PROTECT,
        related_name="invoice_line_items",
        db_comment="Contract supplying the rate used for this billed entry",
    )
    timesheet_entry = models.OneToOneField(
        TimesheetEntry,
        on_delete=models.PROTECT,
        related_name="billing_line_item",
        db_comment="Timesheet entry represented by this billed line item",
    )
    date = models.DateField(db_comment="The billed timesheet entry's work date")
    hours = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        db_comment="Snapshot of the billable hours recorded on the timesheet entry",
    )
    daily_rate = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        db_comment="The contract's daily rate used to calculate this line item",
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        db_comment="Calculated billed amount for this line item in the relevant currency's major units",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(check=models.Q(hours__gte=0), name="billing_line_hours_nonnegative"),
            models.CheckConstraint(check=models.Q(daily_rate__gte=0), name="billing_line_rate_nonnegative"),
            models.CheckConstraint(check=models.Q(amount__gte=0), name="billing_line_amount_nonnegative"),
        ]
