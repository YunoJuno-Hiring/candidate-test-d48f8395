# Task B: Monthly Billing Run

## Purpose

Implement the backend for monthly invoice generation so that a company admin can run billing for approved freelancer
hours. The frontend is already wired to this backend, but the current billing endpoints return hardcoded responses.

This document is an implementation handoff. Each section below should be sufficient for a separate work session.

## Repository Context

- Backend: Django 5, Django REST Framework, Python 3.11
- Database: PostgreSQL
- Authentication: DRF token authentication
- Email: Django SMTP backend; local development uses Mailpit on port 8025
- Existing billing API paths are in `backend/billing/urls.py`
- Supporting domain models are in `backend/accounts/models.py` and `backend/contracts/models.py`

## Task Requirements

### 1. Monthly billing run

- Provide `POST /api/billing/runs/`.
- Accept a request body containing `{ "month": "YYYY-MM" }`.
- Run billing only for approved timesheet entries in the requested calendar month.
- Scope entries to the authenticated company admin's company.
- Generate invoices for billable work grouped by company and freelancer.
- Send each invoice to the company's `billing_email` and the freelancer's user email.
- Use the contract `daily_rate` with the timesheet `hours` to calculate invoice totals.
- Return a run identifier, invoice count, and completed status.

### 2. Invoice list

- Provide `GET /api/invoices/?month=YYYY-MM`.
- Return invoices for the selected month that belong to the authenticated caller's company.
- Keep the response compatible with the existing frontend: the list can initially expose invoice identifiers and later
  include summary fields.

### 3. Invoice detail

- Provide `GET /api/invoices/<id>/`.
- Return the invoice and its line items for an authorized company admin.
- Return `404` for an unknown invoice or an invoice belonging to another company.
- Ensure the frontend's existing detail rendering can display the JSON response.

### 4. Supporting data

The implementation should add appropriate billing models. The intended minimum is:

- An invoice representing one company/freelancer/month billing unit.
- Invoice line items representing the timesheet entries and/or contract-level billing units included in an invoice.
- A billing run or run identifier when useful for auditability.
- Unique constraints preventing duplicate invoices for the same company, freelancer, and month.
- Links or snapshots preserving the billed rate, hours, dates, and amounts so later contract changes do not alter invoices.

## Domain Rules

- A `Contract` belongs to one company and one freelancer and has a fixed `daily_rate`.
- A `TimesheetEntry` belongs to one contract and has a date, hours, and status.
- Only `TimesheetEntry.STATUS_APPROVED` entries are billable.
- Timesheet entries outside the selected month must not be billed.
- Timesheets from other companies must not be visible or billable.
- Entries should not be billed more than once.
- Re-running billing for the same month should not create duplicate invoices or duplicate line items.

## API and Response Shapes

### Billing run

Request:

```json
{
  "month": "2026-04"
}
```

Response:

```json
{
  "run_id": "<identifier>",
  "invoices_generated": 2,
  "status": "completed"
}
```

The frontend also tolerates additional fields.

### Invoice list

The frontend requires an `id` for each list item. Summary fields may be added, but the minimum compatibility shape is:

```json
[
  {
    "id": 1
  }
]
```

### Invoice detail

The response should contain enough information for a useful invoice view, for example:

- Invoice ID
- Month
- Company
- Freelancer
- Status or delivery status
- Line items
- Hours
- Rate
- Amount
- Total

Exact field names should remain consistent across serializers and tests.

## Data Modelling Section

Work on `backend/billing/models.py` and add migrations.

Recommended design:

- Add a `BillingRun` model to record month, company, creator, status, timestamp, and counts.
- Add an `Invoice` model with company, freelancer, month, total, delivery status, and timestamps.
- Add an `InvoiceLineItem` model with invoice, contract, date or timesheet reference, snapshot rate, snapshot hours,
  and calculated amount.
- Use decimal fields rather than floating-point values.
- Add database constraints for uniqueness and positive or valid decimal values where appropriate.
- Link each line item to its source timesheet entry and mark that entry as billed or invoice-linked.

Design the final model choices deliberately and document any trade-offs in `CANDIDATE_NOTES.md`.

## API Implementation Section

Replace the stubs in `backend/billing/views.py` and retain routes in `backend/billing/urls.py`.

Implementation requirements:

- Validate and parse `month` before querying.
- Require authentication.
- Require a `CompanyAdmin` for billing run operations.
- Determine the company from `request.user.company_admin.company`; never trust a company ID from the request body.
- Filter invoice endpoints by the authenticated admin's company.
- Use Django REST Framework serializers rather than manual response dictionaries where appropriate.
- Return DRF validation errors for invalid input and meaningful `404` responses for missing invoices.
- Return a completed run result after the database work succeeds.

Existing authentication and scoping patterns can be found in `backend/contracts/views.py`.

## Transaction and Idempotency Section

The billing operation must avoid partial or duplicate invoices.

Recommended approach:

- Open one database transaction for invoice and line-item creation.
- Lock or select the relevant approved entries inside the transaction.
- Use uniqueness constraints and `get_or_create()` or equivalent logic for repeat-safe invoice creation.
- Link each approved timesheet to an invoice line item or otherwise persist its billed state.
- Do not send email inside the database transaction.
- Commit invoice data before delivery attempts so committed invoices remain available after an email failure.
- Record email delivery state and optionally retry later.

The implementation should be able to explain what happens if the SMTP call fails after invoice rows commit.

## Email Delivery Section

There is currently no billing email template.

Use Django's SMTP backend from `django.core.mail` and send to:

- `Company.billing_email`
- `Freelancer.user.email`

A plain-text email is sufficient for this exercise. An HTML or text template may be added in
`backend/billing/templates/` if useful.

The email should include at least:

- Invoice ID
- Billing month
- Company name
- Freelancer name
- Billable hours
- Rate
- Total
- Line-item or timesheet summary

Delivery decisions should be documented:

- Whether email failure is surfaced to the API
- Whether the invoice remains committed
- Whether delivery status is persisted
- Whether retries are manual or scheduled

## Test Section

Tests should be written before implementation code.

Add backend tests under `backend/billing/tests/`.

Follow this style for test names and bodies:

- Arrange with a `# Given` comment.
- Act with a `# When` comment.
- Assert with a `# Then` comment.
- Use shared fixtures and small helper functions to keep setup modular.
- Keep source and test lines to 120 characters or fewer.
- Use type annotations for Python functions and methods.

Minimum test coverage:

1. Billing run includes approved entries and excludes non-approved entries.
2. Billing run excludes entries outside the requested month.
3. Billing run creates one invoice per freelancer.
4. Invoice totals use snapshot contract rates and timesheet hours.
5. Re-running billing is idempotent.
6. An invoice list filters by month and company.
7. An invoice detail returns authorized invoice data and line items.
8. A user without a company admin role cannot run billing.
9. A company admin cannot run billing or view invoices for another company.
10. Invalid month values return `400`.
11. Email delivery is sent to the company billing email and freelancer email.
12. Email failures leave invoice data available and delivery status is handled explicitly.

Existing test fixtures are in `backend/conftest.py` and examples are in `backend/contracts/tests/`.

## Frontend Compatibility

Do not change the frontend unless a backend response is demonstrably incompatible.

Existing frontend behavior:

- `frontend/src/api/billing.ts` posts `{ month }` to the billing run endpoint.
- `Billing.tsx` calls invoice list with `?month=YYYY-MM`.
- `InvoiceDetail.tsx` fetches the detail endpoint and renders the returned JSON.
- The list expects each invoice to provide an `id`.
- The detail page handles a `404` response as an invoice-not-found state.

## Suggested Work Sections

For separate future sessions, use these independently:

1. **Models and migrations** — add billing runs, invoices, line items, constraints, and admin registration if useful.
2. **Billing run API** — validation, company scoping, approved-entry grouping, totals, transactions, idempotency.
3. **Invoice read APIs** — month filtering, company scoping, detail serialization, 404 behavior.
4. **Email delivery** — recipient selection, content/template, delivery status, failure behavior.
5. **Test suite** — write and run the first-class unit/API coverage.
6. **Candidate notes** — document decisions, trade-offs, workflow, AI usage, and next steps.

## Definition of Done

- The three billing endpoints no longer return stub behavior.
- Approved hours for the selected month generate invoice data.
- Invoice generation is repeat-safe.
- Cross-company access is prevented.
- Invoice data is exposed through list/detail endpoints.
- Required recipient emails are sent to the company and freelancer.
- Email failure behavior is deliberate and documented.
- Automated tests cover core billing, authorization, and idempotency behavior.
- `CANDIDATE_NOTES.md` exists at the repository root and is no more than half a page to one page.
