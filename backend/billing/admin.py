from django.contrib import admin

from .models import BillingRun
from .models import Invoice
from .models import InvoiceLineItem


@admin.register(BillingRun)
class BillingRunAdmin(admin.ModelAdmin):
    list_display = ("id", "month", "company", "status", "invoice_count", "created_at")
    list_filter = ("status", "month", "company")


class InvoiceLineItemInline(admin.TabularInline):
    model = InvoiceLineItem
    extra = 0


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("id", "month", "company", "freelancer", "total", "delivery_status")
    list_filter = ("delivery_status", "month", "company")
    inlines = [InvoiceLineItemInline]
