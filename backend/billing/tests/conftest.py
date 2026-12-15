import datetime
import decimal
import functools

from django.contrib.auth.models import User
import pytest

from accounts.models import Company
from accounts.models import CompanyAdmin
from accounts.models import Freelancer
from contracts.models import Contract
from contracts.models import TimesheetEntry


@pytest.fixture
def meridian_admin_user(meridian: Company) -> User:
    user = User.objects.create_user(
        username="falken@meridian.test", email="falken@meridian.test", password="joshua"
    )
    CompanyAdmin.objects.create(user=user, company=meridian)
    return user


@pytest.fixture
def other_freelancer_user() -> User:
    user = User.objects.create_user(
        username="otherfreelancer@test.test", email="otherfreelancer@test.test", password="test123"
    )
    Freelancer.objects.create(user=user, name="Freelance McFreelanceface")
    return user


@pytest.fixture
def other_freelancer_contract(northstar: Company, other_freelancer_user: User) -> Contract:
    contract = Contract(
        company=northstar,
        freelancer=other_freelancer_user.freelancer,  # ty: ignore[missing-attribute]
        daily_rate=decimal.Decimal("400.00"),
        start_date=datetime.date(2026, 1, 1),
        end_date=datetime.date(2026, 12, 31)
    )
    contract.save()
    return contract


def _create_timesheet_entry(
    contract: Contract, date: datetime.date, status: str, hours: str = "8.00"
) -> TimesheetEntry:
    """Convenience wrapper to set up a timesheet of a given status."""
    entry = TimesheetEntry(
        contract=contract,
        date=date,
        hours=decimal.Decimal(hours),
        status=status,
    )
    entry.save()
    return entry


create_approved_entry = functools.partial(_create_timesheet_entry, status=TimesheetEntry.STATUS_APPROVED)
create_rejected_entry = functools.partial(_create_timesheet_entry, status=TimesheetEntry.STATUS_REJECTED)
create_draft_entry = functools.partial(_create_timesheet_entry, status=TimesheetEntry.STATUS_DRAFT)
create_submitted_entry = functools.partial(_create_timesheet_entry, status=TimesheetEntry.STATUS_SUBMITTED)
