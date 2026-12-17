import datetime
import re

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .repo import create_billing_run
from .repo import create_invoices
from .repo import get_invoice_details
from .repo import list_invoices
from .repo import mark_billing_run_complete
from .repo import mark_billing_run_failed
from .repo import mark_invoice_delivery_status
from .serializers import InvoiceDetailSerializer
from .serializers import InvoiceListSerializer
from .services import send_invoice_email
from .transforms import build_invoice_email

MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _parse_run_date(value: object) -> datetime.date | None:
    if not isinstance(value, str) or not MONTH_PATTERN.match(value):
        return None
    try:
        year, month = (int(part) for part in value.split("-"))
        return datetime.date(year, month, 1)
    except ValueError:
        return None


class BillingRunView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        if not hasattr(request.user, "company_admin"):
            # In a real system you might actually want to use 404 for this, to avoid malicious attackers who have gained
            # access to a user with non-admin permissions from even identifying the URL as being available.
            return Response(
                {"detail": "Only company admins can run billing"},
                status=status.HTTP_403_FORBIDDEN,
            )

        run_date = _parse_run_date(request.data.get("month"))
        if run_date is None:
            return Response({"month": "Use YYYY-MM format"}, status=status.HTTP_400_BAD_REQUEST)

        company = request.user.company_admin.company
        billing_run = create_billing_run(run_date, company, request.user)

        new_invoices = []

        month_end = (
            run_date.replace(year=run_date.year + 1, month=1)
            if run_date.month == 12
            else run_date.replace(month=run_date.month + 1)
        )
        try:
            new_invoices.extend(create_invoices(run_date, month_end, company, billing_run))
            mark_billing_run_complete(billing_run, len(new_invoices))

        # In a prod system we'd probably want more nuance around which exceptions should be caught and whether we could
        # recover/handle more gracefully. Here we're just returning a 500 with some simple detail - in real use we'd
        # want to make this more helpful depending on the status code. e.g. 500s would usually not include extra detail.
        except Exception:  # noqa: BLE001  # allow continued operation, but see above too
            mark_billing_run_failed(billing_run)
            return Response(
                {"detail": "Billing generation failed"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        for invoice in new_invoices:
            invoice_email = build_invoice_email(invoice)
            sent = send_invoice_email(invoice_email)
            mark_invoice_delivery_status(invoice, sent)

        return Response(
            {
                "run_id": billing_run.id,
                "invoices_generated": billing_run.invoice_count,
                "status": billing_run.status,
            }
        )


class InvoiceListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        if not hasattr(request.user, "company_admin"):
            # In a real system you might actually want to use 404 for this, to avoid malicious attackers who have gained
            # access to a user with non-admin permissions from even identifying the URL as being available.
            return Response(
                {"detail": "Only company admins can view invoices"},
                status=status.HTTP_403_FORBIDDEN,
            )

        month_date = _parse_run_date(request.query_params.get("month"))
        if month_date is None:
            return Response({"month": "Use YYYY-MM format"}, status=status.HTTP_400_BAD_REQUEST)

        invoices = list_invoices(company=request.user.company_admin.company, month_date=month_date)
        return Response(InvoiceListSerializer(invoices, many=True).data)


class InvoiceDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request: Request, pk: int) -> Response:
        if not hasattr(request.user, "company_admin"):
            return Response({"detail": "Not found"}, status=status.HTTP_404_NOT_FOUND)

        invoice = get_invoice_details(company=request.user.company_admin.company, id_=pk)
        if invoice is None:
            return Response({"detail": "Not found"}, status=status.HTTP_404_NOT_FOUND)

        return Response(InvoiceDetailSerializer(invoice).data)
