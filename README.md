# Enterprise Data Intelligence Platform

An end-to-end enterprise data intelligence platform built with Databricks: ingestion, medallion architecture, governance, analytics, AI-powered business intelligence, and a governed approval workflow, delivered as a Databricks App.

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

Databricks | Unity Catalog | Delta Lake | PySpark | SQL | Streamlit | GitHub | Python

## Project architecture

See [Solution Architecture](docs/architecture/solution_architecture.md). 

## Data pipeline

The medallion layers behind the app are built by five notebooks in
`notebooks/pipeline/` (run in order):

1. `01_Generate_Source_Data` — generates the synthetic property-management
   dataset (7 tables: 3 dimensions, 4 facts) and writes them as CSVs to a
   Unity Catalog volume.
2. `02_Bronze_Ingestion` — loads the CSVs into `workspace.bronze` Delta
   tables with row-count validation.
3. `03_Silver_Transformation` — cleaning, typing, deduplication, and
   referential-integrity joins into `workspace.silver`.
4. `04_Gold_Transformation` — builds the `workspace.gold` tables the app
   reads (property monthly, market monthly, KPI aggregates).
5. `05_Data_Quality_Monitoring` — quality checks over the gold layer.

## Approval workflow (v2 redesign)

Domain-scoped governance approvals (CapEx, Extraordinary Maintenance, Corrective
Action) with shared, persisted state and a unified reviewer inbox.

- **Persistence**: state lives in `workspace.approvals.approval_requests`
  (Delta, upserted via MERGE) with an append-only audit log in
  `workspace.approvals.approval_events` and a stage-authority delegation
  registry in `workspace.approvals.approval_delegations`. Create them by
  running `sql/approvals_schema.sql` as a UC admin (existing deployments also
  need the two one-time `ALTER TABLE` statements that add the
  `on_behalf_of_*` audit columns). All app writes are parameterized and
  allow-listed to exactly these three tables (`utils/database.run_mutation`);
  everything else stays read-only. When the warehouse is unavailable (local
  dev), the store falls back to an in-process memory backend.
- **Routing**: amount-tiered multi-stage chains with per-stage persona sets
  and quorum (e.g. CapEx ≥ $25k requires operational review then executive
  sign-off; ≥ $100k requires two distinct Portfolio Executives). Stage tiers
  are configurable per domain via the `APPROVAL_STAGE_CONFIG` environment
  variable or Streamlit secret (JSON, fail-closed validation against known
  personas); the built-in defaults preserve the legacy chains.
- **Lifecycle**: approve / reject / request changes / resubmit / withdraw
  (submitter) / delegate stage authority / automatic expiry after the 14-day
  SLA window.
- **Delegation**: any stage authority holder can delegate that authority —
  from the Approval Inbox or per request — with domain, stage, scope (all /
  market / property / single request), optional financial limit, and expiry
  (or permanent reassignment). Delegations live in the
  `approval_delegations` registry, can be revoked by their creator, and can be
  re-delegated only within the original grant's scope, limit, and expiry.
- **Inbox**: `pages/09_Approval_Inbox.py` provides four tabs — *Pending My
  Review* (with batch approval), *Delegated to Me* (acting on behalf of the
  original approver), *Delegated by Me* (create and revoke), and *Approval
  History* (submitters and reviewers see live decision timelines).
- **Guards kept from v1**: fail-closed persona/page binding, separation of
  duties (submitters cannot approve their own requests, delegations to a
  request's submitter are rejected, delegations by the submitter are
  rejected), no self-delegation, circular delegation chains rejected,
  unauthorized delegation rejected (authority is proven via personas or an
  inherited, narrower delegation), quorum counts distinct principals (a
  delegate cannot re-sign a stage their delegator already signed), mandatory
  comments for reject / request changes / resubmit, terminal state locks, and
  a hard block on AI or automated actors mutating workflow state.
- **Audit**: every action records who acted and, for delegated actions, both
  the acting delegate and the original approver (`on_behalf_of_id` /
  `on_behalf_of_name` in `approval_events`); delegation create and revoke are
  audited in the same trail.
- **Tests**: `tests/test_approvals.py` and `tests/test_delegation.py` cover
  the engine, guardrails, delegation lifecycle, expiry, revocation, quorum
  dedup, and audit fields. Run with `python -m unittest discover -t . -s tests`.

## Project status

Deployed and running as the `property-intelligence-app` Databricks App
(MEDIUM compute, Git-backed deployments from `main`). The medallion data
platform, persona-based analytics pages, and the governed approval workflow
with stage-authority delegation are live.

## Environment

Initial development uses Databricks Free Edition. Feature availability will be validated during implementation.
