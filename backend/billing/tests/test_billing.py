from concurrent.futures import ThreadPoolExecutor
import datetime
import decimal
from threading import Barrier
from unittest.mock import MagicMock
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import close_old_connections
import pytest
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.test import APIClient

from accounts.models import Company
from accounts.models import Freelancer
from billing.models import BillingRun
from billing.models import Invoice
from billing.models import InvoiceDeliveryStatus
from billing.repo import create_invoices as repo_create_invoices
from contracts.models import Contract

from .conftest import create_approved_entry
from .conftest import create_draft_entry
from .conftest import create_rejected_entry
from .conftest import create_submitted_entry


def _create_billing_run_with_invoice(
    company: Company, run_date: datetime.date, freelancer: Freelancer, invoice_amount: decimal.Decimal
) -> None:
    company_admin = company.admins.first()
    if company_admin is None:
        raise AssertionError(f"At least one admin user should be set for company with ID {company.id}")

    northstar_run = BillingRun.objects.create(month=run_date, company=company, created_by=company_admin.user)
    Invoice.objects.create(
        company=company,
        freelancer=freelancer,
        month=run_date,
        billing_run=northstar_run,
        total=invoice_amount,
    )


@pytest.mark.django_db
@patch("billing.services.send_mail", return_value=1)
def test_approved_entries_generate_one_invoice_and_exclude_non_approved(
    mock_send: MagicMock,
    admin_client: APIClient,
    active_contract: Contract,
) -> None:
    # Given there are 2 approved entries, 1 rejected, 1 submitted and 1 draft entry within the same month
    create_approved_entry(active_contract, datetime.date(2026, 4, 7))
    # (And one of the approved entries is pro rata, so we can verify that during the same test)
    create_approved_entry(active_contract, datetime.date(2026, 4, 8), hours="7.5")
    create_rejected_entry(active_contract, datetime.date(2026, 4, 9))
    create_submitted_entry(active_contract, datetime.date(2026, 4, 10))
    create_draft_entry(active_contract, datetime.date(2026, 4, 11))

    # 600 [7th of April] + 600 * (7.5/8) [8th of April] = 600 + 562.50 = 1162.50
    expected_invoice_total = decimal.Decimal("1162.5")

    # When requesting billing run for that month
    response = admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # Then one invoice is generated
    assert response.status_code == 200
    assert response.data["invoices_generated"] == 1
    invoice = Invoice.objects.get()
    assert invoice.line_items.count() == 2
    assert invoice.total == expected_invoice_total


@pytest.mark.django_db
@patch("billing.services.send_mail", return_value=1)
def test_run_excludes_entries_outside_month(
    mock_send: MagicMock,
    admin_client: APIClient,
    active_contract: Contract,
) -> None:
    # Given one approved entry in target month (April) and one not in target month (May)
    create_approved_entry(active_contract, datetime.date(2026, 4, 7))
    create_approved_entry(active_contract, datetime.date(2026, 5, 7))

    # When requesting billing run for April
    response = admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # Then there is only 1 generated invoice
    assert response.status_code == 200
    assert response.data["invoices_generated"] == 1
    assert Invoice.objects.count() == 1
    # And that invoice only contains the April timesheet's amount as a line item (and not May's)
    invoice = Invoice.objects.get()
    assert invoice.line_items.count() == 1
    assert invoice.total == decimal.Decimal("600.00")


@pytest.mark.django_db
@patch("billing.services.send_mail", return_value=1)
def test_run_creates_one_invoice_per_freelancer(
    mock_send: MagicMock,
    admin_client: APIClient,
    northstar: Company,
    active_contract: Contract,
    other_freelancer_contract: Contract,
) -> None:
    # Given we have an approved timesheet for two separate freelancers (in the same month)
    create_approved_entry(active_contract, datetime.date(2026, 4, 7))
    create_approved_entry(other_freelancer_contract, datetime.date(2026, 4, 8))

    # When we request a billing run
    response = admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # Then 2 invoices are generated
    assert response.status_code == 200
    assert response.data["invoices_generated"] == 2
    assert Invoice.objects.count() == 2
    # And each invoice's associated freelancer (and hence billed amount) corresponds to each distinct freelancer
    inv1, inv2 = Invoice.objects.order_by("total").all()
    assert inv1.total == decimal.Decimal("400.00")
    assert inv1.freelancer.id == other_freelancer_contract.freelancer.id
    assert inv2.total == decimal.Decimal("600.00")
    assert inv2.freelancer.id == active_contract.freelancer.id


@pytest.mark.django_db
@patch("billing.services.send_mail", return_value=1)
def test_invoice_uses_snapshots_and_pro_rata_total(
    mock_send: MagicMock,
    admin_client: APIClient,
    active_contract: Contract,
) -> None:
    # Given we have a partial day approved timesheet entry in April
    entry = create_approved_entry(active_contract, datetime.date(2026, 4, 7), hours="6.00")

    # When we run billing for April
    response = admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # Then the generated invoice's single line item is pro rata of the full day equivalent for the daily rate
    assert response.status_code == 200
    assert response.data["invoices_generated"] == 1
    line = Invoice.objects.get().line_items.get()
    assert line.timesheet_entry == entry
    assert line.hours == decimal.Decimal("6.00")
    assert line.daily_rate == decimal.Decimal("600.00")
    assert line.amount == decimal.Decimal("450.00")


@pytest.mark.django_db
@patch("billing.services.send_mail", return_value=1)
def test_rerun_is_idempotent(mock_send: MagicMock, admin_client: APIClient, active_contract: Contract) -> None:
    # Given we have already performed a billing run for April
    create_approved_entry(active_contract, datetime.date(2026, 4, 7))
    admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # (And therefore already have one invoice in the DB)
    assert BillingRun.objects.count() == 1
    assert Invoice.objects.count() == 1
    assert Invoice.objects.get().line_items.count() == 1
    invoice_original_billing_run_id = Invoice.objects.get().billing_run.id

    # When we attempt a run for the same month
    response = admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # Then a new billing run is created, but no invoices are reported as being generated
    assert response.status_code == 200
    assert response.data["invoices_generated"] == 0
    assert BillingRun.objects.count() == 2
    # And no new invoices exist in the DB
    assert Invoice.objects.count() == 1
    invoice_model = Invoice.objects.get()
    assert invoice_model.line_items.count() == 1
    assert invoice_model.billing_run.id == invoice_original_billing_run_id


@pytest.mark.django_db(transaction=True)
@patch("billing.services.send_mail", return_value=1)
def test_concurrent_billing_run_requests_generate_invoice_once(
    mock_send: MagicMock,
    admin_user: User,
    active_contract: Contract,
) -> None:
    # Some setup specific to this concurrency test. No point in turning into fixtures because it's not being reused.
    token, _ = Token.objects.get_or_create(user=admin_user)
    billing_start_barrier = Barrier(2)

    # Wrapper for the real repo function to create invoices
    def synchronized_create_invoices(
        start_date: datetime.date,
        end_date: datetime.date,
        company: Company,
        billing_run: BillingRun,
    ) -> list[Invoice]:
        # Ensures both endpoint requests reach the real repository operation within same timeframe
        billing_start_barrier.wait(timeout=10)
        return repo_create_invoices(start_date, end_date, company, billing_run)

    # Separate clients allow for testing distinct requests for the same billing run
    def post_billing_run() -> Response:
        close_old_connections()
        try:
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
            return client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")
        finally:
            close_old_connections()

    # Given there's a single approved timesheet entry in April
    create_approved_entry(active_contract, datetime.date(2026, 4, 7))

    # When two concurrent requests are made to run billing for April
    with (
        patch("billing.views.create_invoices", side_effect=synchronized_create_invoices),
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        futures = [executor.submit(post_billing_run) for _ in range(2)]
        responses = [future.result(timeout=20) for future in futures]

    # Then both requests succeed as completed
    assert [response.status_code for response in responses] == [200, 200]
    assert all(response.data is not None and response.data["status"] == "completed" for response in responses)
    # And only one of them created an invoice for the single approved timesheet
    assert sorted(response.data["invoices_generated"] for response in responses if response.data is not None) == [0, 1]

    # And in the DB, there are 2 distinct billing requests
    assert BillingRun.objects.count() == 2
    # And one invoice
    assert Invoice.objects.count() == 1
    invoice = Invoice.objects.get()
    # And that invoice matches the expected contract details
    assert invoice.company == active_contract.company
    assert invoice.freelancer == active_contract.freelancer
    assert invoice.month == datetime.date(2026, 4, 1)
    assert invoice.total == decimal.Decimal("600.00")
    assert invoice.line_items.count() == 1
    # And email attempt should've only been made once (for the billing run that generated the invoice)
    mock_send.assert_called_once()


@pytest.mark.django_db
def test_invoice_list_filters_month_and_company(
    admin_client: APIClient,
    northstar: Company,
    meridian: Company,
    meridian_admin_user: User,  # unused, but included for simplicity when setting up billing run + invoice for Meridian
    freelancer_user: User,
) -> None:
    # Given there are billing runs and resultant invoices for 2 separate companies in April
    _create_billing_run_with_invoice(
        northstar,
        datetime.date(2026, 4, 1),
        freelancer_user.freelancer,  # ty: ignore[missing-attribute]
        decimal.Decimal("100.00"),
    )
    _create_billing_run_with_invoice(
        meridian,
        datetime.date(2026, 4, 1),
        freelancer_user.freelancer,  # ty: ignore[missing-attribute]
        decimal.Decimal("200.00"),
    )

    # When requesting the list of invoices for April with Northstar credentials
    response = admin_client.get("/api/invoices/?month=2026-04")

    # Then Meridian's invoice does not appear in the response, only Northstar's
    assert response.status_code == 200
    assert len(response.data) == 1
    assert response.data[0]["company"]["id"] == northstar.id
    assert response.data[0]["total"] == "100.00"


@pytest.mark.django_db
def test_invoice_detail_returns_404_for_unknown_invoice(admin_client: APIClient) -> None:
    # Given an invoice ID that doesn't exist
    unknown_invoice_id = 999999

    # When attempting to get the invoice details
    response = admin_client.get(f"/api/invoices/{unknown_invoice_id}/")

    # Then the result is a not found response
    assert response.status_code == 404


@pytest.mark.django_db
@patch("billing.services.send_mail", return_value=1)
def test_invoice_detail_authorized(mock_send: MagicMock, admin_client: APIClient, active_contract: Contract) -> None:
    # **Note**: this arguably could be rolled up into one of the earlier tests that checks a happy path of generating an
    # invoice, but I decided to keep separate for simplicity and keeping the GET details endpoint checks decoupled from
    # the POST run action checks.

    # Given an invoice already exists with a single timesheet entry line item
    create_approved_entry(active_contract, datetime.date(2026, 4, 7), hours="6.00")
    admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")
    invoice = Invoice.objects.get()

    expected_invoice_total = "450.00"  # Not decimal/numeric type because we'll check the value in the response payload

    # When we try to get that specific invoice's details
    response = admin_client.get(f"/api/invoices/{invoice.id}/")

    # Then we successfully get the invoice details matching the approved timesheet
    assert response.status_code == 200
    assert response.data["id"] == invoice.id
    assert len(response.data["line_items"]) == 1
    assert response.data["total"] == response.data["line_items"][0]["amount"] == expected_invoice_total


@pytest.mark.django_db
def test_non_admin_run_forbidden(api_client: APIClient, freelancer_client: APIClient) -> None:
    # Given we have a freelancer user (i.e. non-admin, via freelancer_client)

    # When we try to run billing for April
    response = freelancer_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # Then the user is forbidden from doing so and no billing run occurs/no invoices are created
    assert response.status_code == 403
    assert BillingRun.objects.count() == 0
    assert Invoice.objects.count() == 0


@pytest.mark.django_db
def test_invalid_month_returns_400(admin_client: APIClient) -> None:
    # Given we use a date format that we don't accept
    month_request_string = "April 2026"

    # When we try to run billing
    response = admin_client.post("/api/billing/runs/", {"month": month_request_string}, format="json")

    # Then the client gets a bad request response and no billing run occurs/no invoices are created
    assert response.status_code == 400
    assert BillingRun.objects.count() == 0
    assert Invoice.objects.count() == 0


@pytest.mark.django_db
@patch("billing.services.send_mail", return_value=1)
def test_email_recipients(mock_send: MagicMock, admin_client: APIClient, active_contract: Contract) -> None:
    # Given an approved timesheet entry
    create_approved_entry(active_contract, datetime.date(2026, 4, 7))

    # When billing run is requested
    admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # Then both the contracting company's billing email and the freelancer's email addresses are the intended recipients
    recipients = mock_send.call_args.args[3]
    assert set(recipients) == {"billing@northstar.test", "freelancer@test.test"}


@pytest.mark.django_db
@patch("billing.services.send_mail", side_effect=Exception("SMTP unavailable"))
def test_email_failure_keeps_invoice_and_marks_failed(
    mock_send: MagicMock,
    admin_client: APIClient,
    active_contract: Contract,
) -> None:
    # Given an approved timesheet entry and intended failure of the SMTP client/service
    create_approved_entry(active_contract, datetime.date(2026, 4, 7))

    # When billing run is requested
    response = admin_client.post("/api/billing/runs/", {"month": "2026-04"}, format="json")

    # Then the invoice is generated, but the delivery status is marked as failed (in a real system we might want to
    # implement more nuanced handling for easy-to-identify retryable cases etc.)
    assert response.status_code == 200
    assert Invoice.objects.count() == 1
    assert Invoice.objects.get().delivery_status == InvoiceDeliveryStatus.FAILED
