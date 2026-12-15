-- Approval workflow governance schema (run once by a workspace/UC admin).
-- The application itself never executes DDL: it only runs parameterized
-- INSERT/MERGE against these tables (see utils/approval_store.py).
-- The idempotent ALTER statements at the bottom upgrade existing deployments.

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
  on_behalf_of_id   STRING,                   -- original approver when acting via delegation
  on_behalf_of_name STRING,
  CONSTRAINT approval_events_pk PRIMARY KEY (event_id)
)
USING DELTA
COMMENT 'Immutable approval audit trail';

-- Stage-authority delegation registry (upserted via MERGE; revocation only
-- updates revoked_at/revoked_by). expires_at NULL/'' = permanent reassignment,
-- max_amount NULL = unlimited.

CREATE TABLE IF NOT EXISTS workspace.approvals.approval_delegations (
  delegation_id  STRING NOT NULL,
  from_user_id   STRING NOT NULL,
  from_user_name STRING NOT NULL,
  to_user_id     STRING NOT NULL,
  to_user_name   STRING NOT NULL,
  domain         STRING NOT NULL,              -- concrete approval domain only
  stage_key      STRING NOT NULL,
  scope_type     STRING NOT NULL,              -- all|market|property|request
  scope_value    STRING NOT NULL,              -- '' for scope 'all'
  max_amount     DOUBLE,                        -- NULL = unlimited
  created_at     STRING NOT NULL,
  expires_at     STRING,                        -- NULL/'' = permanent reassignment
  revoked_at     STRING,                        -- ''/NULL while active
  revoked_by     STRING,
  reason         STRING,
  CONSTRAINT approval_delegations_pk PRIMARY KEY (delegation_id)
)
USING DELTA
COMMENT 'Stage approval authority delegations (time-bound, scope- and amount-limited)';

-- Transactional notification outbox: the app only enqueues rows
-- (see utils/notifications.py); a scheduled job drains them over SMTP.
CREATE TABLE IF NOT EXISTS workspace.approvals.approval_notifications_outbox (
  notification_id  STRING NOT NULL,
  category         STRING NOT NULL,              -- decision_recorded|delegation_granted|delegation_revoked
  recipient_id     STRING NOT NULL,              -- workspace user id (never a system actor)
  recipient_email  STRING,                       -- resolved at drain time via NOTIFICATIONS_USER_EMAILS when empty
  recipient_name   STRING,
  subject          STRING NOT NULL,
  body             STRING NOT NULL,
  request_id       STRING,
  domain           STRING,
  status           STRING NOT NULL,              -- pending|sent|failed
  attempts         INT,                          -- delivery attempts; failed rows can be reset to 'pending'
  last_error       STRING,
  created_at       STRING NOT NULL,
  sent_at          STRING,
  CONSTRAINT approval_notifications_outbox_pk PRIMARY KEY (notification_id)
)
USING DELTA
COMMENT 'Approval workflow email notification outbox (durable queue drained by a scheduled job)';

-- In-app notification inbox (primary, Databricks-native channel): the app
-- publishes rows here (see utils/notifications.py) and each user reads them
-- in their notification inbox. Rows are addressed to one user
-- (recipient_id) or to every holder of a persona (recipient_persona).
CREATE TABLE IF NOT EXISTS workspace.approvals.approval_notifications (
  notification_id   STRING NOT NULL,
  category          STRING NOT NULL,              -- stage_entered|decision_recorded|delegation_granted|delegation_revoked|decision_queue_proposal|decision_queue_resolution
  recipient_id      STRING,                       -- exact workspace user id (submitter or delegate)
  recipient_persona STRING,                       -- persona key: visible to every holder of the persona
  title             STRING NOT NULL,
  body             STRING NOT NULL,
  request_id        STRING,
  domain            STRING,
  link_path         STRING,                       -- in-app page to open from the notification
  dedupe_key        STRING NOT NULL,              -- idempotency key; insert MERGEs on this column
  email_status      STRING,                       -- ''/pending/sent/failed (optional email dispatch)
  attempts          INT,
  last_error        STRING,
  sent_at           STRING,
  created_at        STRING NOT NULL,
  CONSTRAINT approval_notifications_pk PRIMARY KEY (notification_id),
  CONSTRAINT approval_notifications_dedupe UNIQUE (dedupe_key)
)
USING DELTA
COMMENT 'In-app approval workflow notifications (persona- or user-addressed, deduped on dedupe_key)';

-- Per-user read receipts: persona-addressed notifications are read
-- individually by each recipient, so read state is a separate (user, row)
-- pair rather than a column on the notification row.
CREATE TABLE IF NOT EXISTS workspace.approvals.approval_notification_reads (
  user_id         STRING NOT NULL,
  notification_id STRING NOT NULL,
  read_at         STRING NOT NULL,
  CONSTRAINT approval_notification_reads_pk PRIMARY KEY (user_id, notification_id)
)
USING DELTA
COMMENT 'Per-user read receipts for in-app notifications';

-- One-time upgrade path for deployments created before delegations existed.
-- Databricks does not support ADD COLUMN IF NOT EXISTS; check the existing
-- columns first and skip these two statements if they are already present.
-- (This workspace was upgraded on 2026-12-14.)
ALTER TABLE workspace.approvals.approval_events ADD COLUMN on_behalf_of_id STRING;
ALTER TABLE workspace.approvals.approval_events ADD COLUMN on_behalf_of_name STRING;

-- Recommended grants: app service principal needs read/write on the schema.
-- GRANT USE SCHEMA ON SCHEMA workspace.approvals TO `app-service-principal`;
-- GRANT SELECT, MODIFY ON TABLE workspace.approvals.approval_requests TO `app-service-principal`;
-- GRANT INSERT, SELECT ON TABLE workspace.approvals.approval_events TO `app-service-principal`;
-- GRANT SELECT, MODIFY ON TABLE workspace.approvals.approval_delegations TO `app-service-principal`;
-- GRANT SELECT, MODIFY ON TABLE workspace.approvals.approval_notifications_outbox TO `app-service-principal`;
-- GRANT SELECT, MODIFY ON TABLE workspace.approvals.approval_notifications TO `app-service-principal`;
-- GRANT SELECT, MODIFY ON TABLE workspace.approvals.approval_notification_reads TO `app-service-principal`;

-- Retention: keep the full audit history; requests are small and can be
-- time-traveled via Delta history if ever needed.
