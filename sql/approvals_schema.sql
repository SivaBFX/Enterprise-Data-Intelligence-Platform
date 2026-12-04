-- Approval workflow governance schema (run once by a workspace/UC admin).
-- The application itself never executes DDL: it only runs parameterized
-- INSERT/MERGE against these two tables (see utils/approval_store.py).

CREATE SCHEMA IF NOT EXISTS workspace.approvals
  COMMENT 'Approval workflow shared state and audit log';

-- Mutable current state, one row per approval request (upserted via MERGE).
CREATE TABLE IF NOT EXISTS workspace.approvals.approval_requests (
  request_id       STRING NOT NULL,
  domain           STRING NOT NULL,
  status           STRING NOT NULL,          -- pending|approved|rejected|changes_requested|withdrawn|expired
  current_stage    INT    NOT NULL,           -- index into routing chain
  stage_approvals  STRING NOT NULL,           -- JSON: {stage_key: {actor_ids: [], actor_names: []}}
  stage_delegates  STRING NOT NULL,           -- JSON: {stage_key: [user_ids]}
  routing          STRING NOT NULL,           -- JSON: [{key, label, personas, quorum}]
  payload          STRING NOT NULL,           -- JSON display item (title, metrics, evidence bullets)
  submitted_by     STRING NOT NULL,           -- actor id or 'gold_monitor'
  amount           DOUBLE NOT NULL,
  created_at       STRING NOT NULL,           -- ISO 8601 UTC
  updated_at       STRING NOT NULL,
  CONSTRAINT approval_requests_pk PRIMARY KEY (request_id),
  CONSTRAINT request_status_chk CHECK (status IN
    ('pending','approved','rejected','changes_requested','withdrawn','expired'))
)
USING DELTA
COMMENT 'Shared approval request state for the governance workflow engine';

-- Append-only audit log; every decision, stage advance, delegation, and expiry.
CREATE TABLE IF NOT EXISTS workspace.approvals.approval_events (
  event_id      STRING NOT NULL,
  request_id    STRING NOT NULL,
  domain        STRING NOT NULL,
  action        STRING NOT NULL,              -- approve|reject|request_changes|resubmit|withdraw|delegate|expire|request_created
  actor_id      STRING NOT NULL,
  actor_persona STRING NOT NULL,
  actor_name    STRING NOT NULL,
  from_status   STRING NOT NULL,
  to_status     STRING NOT NULL,
  stage_key     STRING NOT NULL,
  comment       STRING NOT NULL,
  created_at    STRING NOT NULL,
  CONSTRAINT approval_events_pk PRIMARY KEY (event_id)
)
USING DELTA
COMMENT 'Immutable approval audit trail';

-- Recommended grants: app service principal needs read/write on the schema.
-- GRANT USE SCHEMA ON SCHEMA workspace.approvals TO `app-service-principal`;
-- GRANT SELECT, MODIFY ON TABLE workspace.approvals.approval_requests TO `app-service-principal`;
-- GRANT INSERT, SELECT ON TABLE workspace.approvals.approval_events TO `app-service-principal`;

-- Retention: keep the full audit history; requests are small and can be
-- time-traveled via Delta history if ever needed.
