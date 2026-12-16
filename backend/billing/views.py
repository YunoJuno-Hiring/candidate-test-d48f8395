import datetime
import re

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .repo import get_invoice_details
from .repo import list_invoices
from .serializers import InvoiceDetailSerializer
from .serializers import InvoiceListSerializer

MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _parse_run_date(value: object) -> datetime.date | None:
    if not isinstance(value, str) or not MONTH_PATTERN.match(value):
        return None
    try:
        year, month = (int(part) for part in value.split("-"))
        return datetime.date(year, month, 1)
    except ValueError:
        return None


# --- Stub endpoints ---
# These exist so the wired billing UI behaves correctly. The real monthly
# billing run is part of Task B.

class BillingRunView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        return Response({
            'run_id': 'stub',
            'invoices_generated': 0,
            'status': 'completed',
        })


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
