# Billing Model Decisions

## Scope

These decisions define the Django data model for monthly billing.

## Entity-Relationship Diagram

The billing entities below are new. `Company`, `Freelancer`, `User`, `Contract`, and `TimesheetEntry` are existing
entities referenced by the billing models.

```mermaid
erDiagram
    Company ||--o{ BillingRun : has
    User ||--o{ BillingRun : creates
    Company ||--o{ Invoice : billed_for
    Freelancer ||--o{ Invoice : receives
    BillingRun ||--o{ Invoice : creates
    Invoice ||--|{ InvoiceLineItem : contains
    Contract ||--o{ InvoiceLineItem : gives_daily_rate
    TimesheetEntry ||--o| InvoiceLineItem : billed_as
    Company ||--o{ Contract : owns
    Freelancer ||--o{ Contract : works_under
    Contract ||--o{ TimesheetEntry : records

    Company {
        bigint id PK
        string name
        string billing_email
    }
    User {
        bigint id PK
    }
    Freelancer {
        bigint id PK
        string name
        bigint user_id FK
    }
    Contract {
        bigint id PK
        bigint company_id FK
        bigint freelancer_id FK
        decimal daily_rate
    }
    TimesheetEntry {
        bigint id PK
        bigint contract_id FK
        date date
        decimal hours
        string status
    }
    BillingRun {
        bigint id PK
        date month
        bigint company_id FK
        bigint created_by_id FK
        string status
        integer invoice_count
        datetime created_at
        datetime completed_at
    }
    Invoice {
        bigint id PK
        bigint company_id FK
        bigint freelancer_id FK
        date month
        bigint billing_run_id FK
        decimal total
        string delivery_status
        datetime created_at
        datetime updated_at
    }
    InvoiceLineItem {
        bigint id PK
        bigint invoice_id FK
        bigint contract_id FK
        bigint timesheet_entry_id FK,UK
        date date
        decimal hours
        decimal daily_rate
        decimal amount
    }
```

* The unique constraint on `Invoice` is `(company_id, freelancer_id, month)`.
* The unique line-item source relationship is represented by `timesheet_entry_id` being both a foreign key and unique.
* Every invoice has one required `billing_run` identifying the run that created it.
  * A run may result in zero invoices when no new timesheet entries are available to bill for.
  * Reruns remain separate audit records and don't become parents of pre-existing invoices.
* Every valid invoice must have at least one line item.
  * Invoice and line-item rows must be created atomically so no empty invoice is committed.

## BillingRun

- Represents one requested monthly billing operation for one company.
- Fields:
  - `month`: `DateField` normalized to the first calendar day of the month.
  - `company`: foreign key to `accounts.Company` with `PROTECT` deletion behavior.
  - `created_by`: foreign key to Django's user model with `PROTECT` deletion behavior.
  - `status`: choice field; generation statuses are `pending`, `completed`, and `failed`. `running` is optional only
    while the transaction is active and does not need to be persisted unless useful for observability.
  - `invoice_count` / `invoices_generated`: count of newly created invoices by this run.
  - `created_at`: immutable creation timestamp.
  - `completed_at`: nullable completion timestamp (i.e. when status transitions to `completed`).
- Run status describes database generation only, not email delivery.
- A rerun is an audit record; it must not create duplicate invoices or duplicate line items.

## Invoice

- Represents exactly one company/freelancer/month billing unit.
- Fields:
  - `company`: foreign key to `accounts.Company`, with `PROTECT` deletion behavior.
  - `freelancer`: foreign key to `accounts.Freelancer`, with `PROTECT` deletion behavior.
  - `month`: `DateField` normalized to the first calendar day of the month.
  - `billing_run`: required foreign key to `BillingRun` identifying the run that created this invoice; use `PROTECT` to preserve lineage.
  - `total`: stored `DecimalField(max_digits=12, decimal_places=2)` snapshot. I'm assuming inclusive of all taxes for
    this exercise for simplicity.
  - `delivery_status`: choice field with `pending`, `sent`, and `failed`; default `pending`.
  - `created_at` and `updated_at` timestamps.
- Uniqueness constraint is `(company, freelancer, month)`.
- `total` is immutable after creation; correction requires a separate design, rather than editing an existing billed unit.
- The invoice has no separate draft/issued/paid/void lifecycle status. Delivery status is the only persisted status.
- Deletion of a company or freelancer is protected.
- **In prod, you'd also want to store tax details:** for example, a JSONB array storing tuples of
  `(tax rate, taxable amount, tax amount)` as a snapshot of tax details at time of invoicing. These amounts would be
  aggregated from each line item's own similar tax rate/taxable amount/tax amount tuples.

## InvoiceLineItem

- Represents one billed timesheet entry within an invoice.
- Fields:
  - `invoice`: foreign key to `Invoice` with `CASCADE` deletion behavior.
  - `contract`: foreign key to `contracts.Contract` with `PROTECT` deletion behavior.
  - `timesheet_entry`: one-to-one foreign key to `contracts.TimesheetEntry` with `PROTECT` deletion behavior.
  - `date`: `DateField` snapshot of the timesheet date.
  - `hours`: `DecimalField(max_digits=5, decimal_places=2)` snapshot.
  - `daily_rate`: `DecimalField(max_digits=8, decimal_places=2)` snapshot.
  - `amount`: `DecimalField(max_digits=12, decimal_places=2)` stored calculated amount. Assumed inclusive of taxes for
    this exercise.
- The one-to-one relationship prevents one timesheet entry from being billed more than once.
- `PROTECT` prevents deletion of a billed timesheet or contract.
- Snapshot fields preserve the billed date, hours, and rate even if source data later changes.
- **In prod, you'd also want to store tax details:** you'd want to snapshot applicable tuples (for example with a JSONB
  column, as mentioned in `Invoice`) of `(tax rate, taxable amount, tax amount) on each line item (in case more than one
  tax rate applied for a given line item). Helps preserve tax calcs even if tax rules change later/invoice needs
  regenerating.

## Decimal and Amount Rules

- Keep Django `DecimalField` values - floats can lead to calculation errors.
- Existing source fields (`daily_rate`) and `hours`) kept as-is for this exercise.
- Line amount is pro rata based on assumed 8-hour day:
  `amount = (daily_rate * hours / 8).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`.
- Invoice total assumed to be gross (inclusive of any taxes such as VAT).
  - Total on invoice is the sum of its respective line item `amount` values, quantised to 2 decimal places.
- DB check constraints should enforce non-negative or positive values appropriate for relevant fields:
  - `hours` >= 0
  - `daily_rate` >= 0
  - `InvoiceLineItem`->`amount` >= 0
  - `Invoice`->`total` >= 0

## Idempotency and Transaction Rules

- Billing is grouped by company and freelancer for approved timesheet entries in the selected calendar month.
- Approved entries are selected and locked inside one database transaction.
- Invoice creation uses `get_or_create` with the `(company, freelancer, month)` uniqueness constraint.
- If an invoice for the same unit already exists, the rerun does not add line items or change totals.
- `invoices_generated` counts only invoices created by the current run. It is zero for a fully repeated run.
- A run that successfully commits invoice data is `completed` even if a later email attempt fails.
  - One could argue to avoid moving invoice to `completed` while emails remain unsent. In a prod system, you may want to
    have a separate data model to represent the communication document (e.g. email/e-invoice) derived from a given
    `Invoice` record in the DB.
- Email delivery happens after transaction commit and is tracked separately on each invoice.

## Delivery and Failure Behaviour

- Delivery status starts as `pending` and then moves to `sent` or `failed` after an SMTP attempt.
- Email failure is not surfaced as a billing-run database failure and must not roll back committed invoice data.
- The API may report success for invoice generation while invoices have `delivery_status="failed"`; explicit delivery
  detail could be added to serializers later.
- Retry behaviour is manual until a scheduled or modelled retry mechanism is added.
- In a real prod system:
  - I'd aim to have a dedicated data model to represent the communication being sent, distinct from the `Invoice`.
  - These data models could act as the source of an event/trigger for a dedicated communications handling service able
    to deal with different channels (email, e-invoice, SMS and so on).
  - Have a batch job or otherwise completely decoupled process scan for emails that need to be sent, rather than send as
    part of a sync API request (as in this exercise).

## Trade-offs

- Storing both invoice totals and line amounts improves auditability but requires application code and constraints to
  keep the aggregate consistent.
- One-to-one timesheet linkage gives strong no-double-billing guarantees, at the cost of protecting historical rows
  from deletion.
  - In a real prod system, you'd probably want to implement soft deletes to more gracefully handle deletion attempts.
    - I'm not going to attempt to extend the models in this exercise with that concept :-)
- Using the first of the month provides clean calendar-month filtering and constraints while preserving the API's
  `YYYY-MM` representation (though is not quite ideal from problem domain modelling perspective).
- Using a daily rate and pro rata by 8 hours makes the model compatible with the existing decimal fields, but this
  assumes all working days are 8 hours.
  - Presumably in a prod system you'd want this to be configurable based on full-time equivalent values in the DB.
    - Initial thoughts on this: configure per-company day hour-length as starting point, given 8 hour/7.5 hour days
      aren't uncommon.
- Making reruns no-ops prevents changing or adding to an already-issued monthly invoice, at the cost of requiring a
  future correction or reconciliation workflow for late approved entries.
  - Invoices should be treated as immutable because they're financial records;
  - Credit notes/extra invoices would be the correct way to reverse/supplement billing charges that are initially wrong.
