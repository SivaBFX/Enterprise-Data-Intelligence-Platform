<<<<<<< Updated upstream
# Enterprise-Data-Intelligence-Platform
End-to-end enterprise data intelligence platform built using Databricks, Unity Catalog, Delta Lake, PySpark, AI and analytics.
=======
# Enterprise Data Intelligence Platform

An end-to-end enterprise data intelligence platform built with Databricks.

## Project capabilities

- Data ingestion from files and APIs
- Medallion architecture using Delta Lake
- Data transformation with PySpark and SQL
- Data quality and governance using Unity Catalog
- Workflow orchestration
- Business analytics and dashboards
- AI-powered business intelligence
- Databricks application development

## Technology stack

Databricks | Unity Catalog | Delta Lake | PySpark | SQL | GitHub | Python

## Project architecture

See [Solution Architecture](docs/architecture/solution_architecture.md). 

## Approval workflow (v2 redesign)

Domain-scoped governance approvals (CapEx, Extraordinary Maintenance, Corrective
Action) with shared, persisted state and a unified reviewer inbox.

- **Persistence**: state lives in `workspace.approvals.approval_requests`
  (Delta, upserted via MERGE) with an append-only audit log in
  `workspace.approvals.approval_events`. Create both once by running
  `sql/approvals_schema.sql` as a UC admin. All app writes are parameterized
  and allow-listed to exactly these two tables (`utils/database.run_mutation`);
  everything else stays read-only. When the warehouse is unavailable (local
  dev), the store falls back to an in-process memory backend.
- **Routing**: amount-tiered multi-stage chains with per-stage persona sets
  and quorum (e.g. CapEx ≥ $25k requires operational review then executive
  sign-off; ≥ $100k requires two distinct Portfolio Executives).
- **Lifecycle**: approve / reject / request changes / resubmit / withdraw
  (submitter) / delegate stage authority to a named user / automatic expiry
  after the 14-day SLA window.
- **Inbox**: `pages/09_Approval_Inbox.py` aggregates every open request the
  current persona holds stage authority over, supports batch approval, and
  shows submitters live decision timelines for their requests.
- **Guards kept from v1**: fail-closed persona/page binding, separation of
  duties (submitters cannot approve their own requests), mandatory comments
  for reject / request changes / resubmit, terminal state locks, and a hard
  block on AI or automated actors mutating workflow state.

## Project status

Currently in environment setup and development foundation phase.

## Environment

Initial development uses Databricks Free Edition. Feature availability will be validated during implementation.
>>>>>>> Stashed changes
