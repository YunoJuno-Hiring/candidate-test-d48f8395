from rest_framework import serializers

from accounts.serializers import CompanySerializer
from accounts.serializers import FreelancerSerializer

from .models import Invoice
from .models import InvoiceLineItem


class InvoiceLineItemSerializer(serializers.ModelSerializer):
    timesheet_entry_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = InvoiceLineItem
        fields = [
            "id",
            "timesheet_entry_id",
            "contract",
            "date",
            "hours",
            "daily_rate",
            "amount",
        ]


class InvoiceListSerializer(serializers.ModelSerializer):
    company = CompanySerializer(read_only=True)
    freelancer = FreelancerSerializer(read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id",
            "month",
            "company",
            "freelancer",
            "total",
            "delivery_status",
            "created_at",
            "updated_at",
        ]


class InvoiceDetailSerializer(InvoiceListSerializer):
    line_items = InvoiceLineItemSerializer(many=True, read_only=True)

    class Meta(InvoiceListSerializer.Meta):
        fields = InvoiceListSerializer.Meta.fields + ["line_items"]
