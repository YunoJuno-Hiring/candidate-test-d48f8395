# Candidate Notes - JE

## General notes
* I chose task B because it's highly related to experience at my current employer and extremely similar to something
  I've already built that's in daily production use with hundreds of users.
  * (Downside: I was struggling not to over-engineer!)
* Current architecture assumes synchronous behaviour, but in prod systems I'd be tempted to move to an async process
  (see Next steps).
* Testing is simple rather than exhaustive: I've preferred tests that exercise more of the likely desired end to end
  behaviour over smaller individual functions/method level tests (for the most part).
  * Although LLMs could help produce many more lower level tests, it would be spammy for this exercise and would take
    considerably more time to verify.
  * Using the given/when/then approach to (hopefully) improve clarity. Also encourages the use of small DSLs to keep the
    purpose/intent clearer, IMO.
* Aimed to keep changes elsewhere (outside of `billing/`) to a minimum.

## Domain assumptions
* 1 FTE working day is 8 hours.
  * I'd presume some configurability in a prod system, at least at company level.
* Used the round half up strategy for fractional cent/penny values in any pro rata amounts.
* Ignoring taxes (such as VAT) on the rates and invoices for this task (see Next steps).
* Pre-existing comment in `billing/models.py` stated one invoice per compound key of company/month/freelancer, which
  assumes timesheets approved after a run exists won't currently be picked up based on chosen data model.
* For now, freelancers can't see invoices their hours are billed against (not explicitly mentioned in the task
  description, so decided to leave out for simplicity).

## Decisions and implementation notes

### Data models
* Tried to keep constraints enforced at DB level where possible, to avoid bad data getting into the system in the first
  place.
  * The trade off is more effort needed in the application to minimise errors reaching users/for graceful handling.
* Added `BillingRun`, `Invoice`, and `InvoiceLineItem` data models with:
  * protected billing lineage
  * an invoice uniqueness constraint based on the comment referred to above
  * simple invoice-total immutability guard (though only in `save()`, so could be bypassed by bulk updates at the
    moment and allows mutation on initial creation during same DB transaction as record creation)
  * source-timesheet uniqueness
* Invoice + line item creation committed in one DB transaction, locks timesheet rows to mitigate/remove concurrency
  issues, groups approved entries by freelancer and skips existing invoices so reruns create no duplicates or extra line
  items.
  * Trade off with current architecture is that reruns can complete with no invoices generated and late-approved entries
    wouldn't be able to be invoiced, as per earlier note in [Domain assumptions](#domain-assumptions).
  * Amounts are stored as snapshots at time of billing run.
* Decided not to include currency for simplicity (see Next steps).
* Used enums for the new status choice fields. In retrospect this was overkill: my thinking was that it would be helpful
  to refer to in tests (avoiding class level attributes on models) and used elsewhere easily. Not needed in the end.

### Patterns
* Repository pattern used for DB access (see Next steps).
* Kept views fairly light. Arguably, they could be simplified further by adding a dedicated logic layer that calls
  relevant repository/service functions.

### Emails
* To keep things simple, I've not decoupled email sending from the client sync requests for this task. In prod, I would.
* Invoice email content is kept trivial, in plain text.
* Used the simple `send_mail` Django wrapper for simplicity & time (see Next steps).
* Email send attempted only after invoices created and committed. SMTP failures mark an invoice as `failed`; they do not
  roll back invoice data or change the completed billing-run status (see Next steps).

### Miscellaneous
* I've not implemented highly robust validation; just very basic checks to save time and indicate where it's relevant.
* 403 responses sent for non-admins hitting the POST billing run and GET invoice list endpoints. But, (noted in a code
  comment) in prod we might prefer 404s: this would prevent malicious actors from discovering these endpoints exist if
  they've already gained access to a non-admin account.
* Not added logging/observability to save some time.
  * Would typically expect to log at the very least basic details about exceptions that aren't really handled gracefully
    or result in a 5xx response.
  * Similarly, probably log basic info for some operational details, like triggering the run/after creation of the
    invoices/after dispatch for distribution and so on.
* Not adding any CI test runs, given I was able to run tests locally between incremental changes.

## Workflow/AI usage
* Started by "mentally aligning" whatever the GitHub Copilot models were at the times I worked on this with my own
  thoughts and got it to dump out [a README](docs_taskb/README.md). Then in a new session built the
  [data model description](docs_taskb/billing_data_model.md) with some back and forth.
* After that, I used different sessions to build different chunks of the task (e.g. one for data model + migrations
  one for repository/DB access work). There was some overlap here when refactoring things locally.
* Used the freely available auto model selection from GitHub Copilot for this project. I saw GPT 6 Luna and MAI Code 2
  Flash available at different points (there may have been others I didn't notice at the time).
* I used OpenCode as local harness. My work experience is mainly just with Claude but they seem very similar.
* Did local code review before committing, some minor manual editing and refactoring in JetBrains' PyCharm.

## Next steps

(Some of these may take up to or more than an extra four hours each for a real prod system as they may span service
boundaries, but I think are worth noting.)

### Async processing
* Move from sync to async, using (for example) cron jobs to schedule runs on a given day of a month with a variable
  backdating range (e.g. 1st of a month for the previous month).
* Would also allow for more graceful handling retry handling for failures. For example, each step below could be an
  "atomic" unit of work able to ignore failures in earlier steps (and hence pick them up when cause is fixed):
  * Create the billing run record for a given month as pending.
  * Find all pending billing runs (or those needing retries), then try generating invoices for each.
  * Find all invoices that don't have a distribution/delivery yet (this can be its own model) or that need a retry,
    then try sending to the relevant service(s) that handle channel distribution (email/e-invoice etc.).

### Monetary improvements
* Typically, wherever you have money amounts, you'd also want to store its currency alongside.
* Taxes: model these for contracts/invoices/line items.
  * Store a snapshot of applicable tax rates at time of billing run per invoice and invoice line item.
  * Simple option is to store an array of tuples (could be a JSON column in the DB, probably not queried often) composed
    of (tax rate, taxable amount, tax amount) on both line items and invoice.
    * Enables modelling more than one tax rate per line item.
    * Invoice version would be a sum of its line items' taxable & tax amounts per tax rate.

### Testing improvements
* If the repo pattern was a `Protocol` and instance of that protocol, it's then trivial to create a test double for the
  repo, allowing direct control over fake test DB data without needing to rely on a real (test) DB. Handy when you have
  lots of tests for logic where you don't need to exercise real DB interaction.

### Emails
* An obvious follow-up is to build a "retry failed sends" capability either as an on-demand UI button, or using a cron
  job to periodically checks and retry automatically. (Related to async processing suggestion.)
* If using email, you may want to send to the contracting company's email address via the CC field rather than To field
  (using `EmailMessage` or something else more capable, such as a dedicated service to enqueue distributions to
  different channels).
* Getting together all the legally compliant invoice details in the system and rendering these correctly would be
  another key next step.
