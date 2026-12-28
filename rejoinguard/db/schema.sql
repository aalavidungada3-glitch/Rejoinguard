CREATE TABLE applications (
  tenant_id text NOT NULL,
  application_id text NOT NULL,
  name text NOT NULL,
  PRIMARY KEY (tenant_id, application_id)
);

CREATE TABLE clients (
  tenant_id text NOT NULL,
  client_id text NOT NULL,
  application_id text NOT NULL,
  current_epoch int NOT NULL DEFAULT 1,
  status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','DISABLED')),
  PRIMARY KEY (tenant_id, client_id),
  FOREIGN KEY (tenant_id, application_id) REFERENCES applications
);

-- login identities; store only the SHA-256 of each token
CREATE TABLE principals (
  principal_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  role text NOT NULL CHECK (role IN ('CLIENT','REVIEWER','ADMIN')),
  client_id text,
  token_hash text NOT NULL UNIQUE,
  CHECK ((role = 'CLIENT') = (client_id IS NOT NULL)),
  FOREIGN KEY (tenant_id, client_id) REFERENCES clients
);

CREATE TABLE client_keys (
  tenant_id text NOT NULL,
  client_id text NOT NULL,
  key_id text NOT NULL,
  public_key bytea NOT NULL CHECK (octet_length(public_key) = 32),
  status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','REVOKED')),
  revoked_at timestamptz,
  PRIMARY KEY (tenant_id, client_id, key_id),
  FOREIGN KEY (tenant_id, client_id) REFERENCES clients
);

CREATE TABLE client_grants (
  grant_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  client_id text NOT NULL,
  action text NOT NULL,
  resource_type text NOT NULL,
  resource_scope text NOT NULL,
  limits jsonb NOT NULL DEFAULT '{}',
  grants_version int NOT NULL DEFAULT 1,
  FOREIGN KEY (tenant_id, client_id) REFERENCES clients
);

CREATE TABLE submission_checkpoints (
  tenant_id text NOT NULL,
  client_id text NOT NULL,
  epoch int NOT NULL,
  last_verified_seq int NOT NULL DEFAULT 0,
  last_op_hash text NOT NULL,
  closed_reason text,
  row_version int NOT NULL DEFAULT 1,
  issued_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, client_id, epoch),
  FOREIGN KEY (tenant_id, client_id) REFERENCES clients
);

CREATE TABLE resource_queues (
  resource_key text PRIMARY KEY,
  next_queue_index bigint NOT NULL DEFAULT 1,
  admission_limit int NOT NULL DEFAULT 200,
  model_incomplete boolean NOT NULL DEFAULT false
);

CREATE TABLE operations (
  operation_uid uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  application_id text NOT NULL,
  client_id text NOT NULL,
  operation_id text NOT NULL,
  epoch int NOT NULL,
  sequence int NOT NULL,
  envelope jsonb NOT NULL,
  operation_digest text NOT NULL,
  payload_hash text NOT NULL,
  prev_hash text NOT NULL,
  supersedes_operation_id text,
  resource_key text NOT NULL,
  resource_queue_index bigint,
  status text NOT NULL CHECK (status IN (
    'BUFFERED_GAP','WAITING_DEPENDENCY','VALIDATED','QUARANTINED',
    'ACCEPTED_PENDING_COMMIT','COMMITTED','REJECTED','CLOSED','SUPERSEDED')),
  reason_code text,
  queue_ready boolean NOT NULL DEFAULT false,
  needs_evaluation boolean NOT NULL DEFAULT false,
  received_at timestamptz NOT NULL DEFAULT now(),
  chain_verified_at timestamptz,
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, client_id, operation_id),
  UNIQUE (resource_key, resource_queue_index),
  FOREIGN KEY (tenant_id, client_id) REFERENCES clients,
  CHECK (resource_queue_index IS NULL OR chain_verified_at IS NOT NULL),
  CHECK (status NOT IN ('VALIDATED','QUARANTINED','ACCEPTED_PENDING_COMMIT','COMMITTED')
         OR resource_queue_index IS NOT NULL)
);
-- a row that failed before chain verification must not hold its sequence number
CREATE UNIQUE INDEX one_op_per_sequence ON operations (tenant_id, client_id, epoch, sequence)
  WHERE NOT (status = 'REJECTED' AND chain_verified_at IS NULL);
CREATE UNIQUE INDEX one_successor ON operations (tenant_id, client_id, supersedes_operation_id)
  WHERE supersedes_operation_id IS NOT NULL;
CREATE INDEX pending_by_resource ON operations (resource_key, resource_queue_index)
  WHERE status IN ('VALIDATED','QUARANTINED','ACCEPTED_PENDING_COMMIT');

CREATE TABLE operation_dependencies (
  operation_uid uuid NOT NULL REFERENCES operations,
  dep_client_id text NOT NULL,
  dep_operation_id text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('HARD','SOFT')),
  source text NOT NULL CHECK (source IN ('DECLARED','DERIVED')),
  state text NOT NULL DEFAULT 'UNRESOLVED'
    CHECK (state IN ('UNRESOLVED','SATISFIED','UNSATISFIED')),
  PRIMARY KEY (operation_uid, dep_client_id, dep_operation_id),
  CHECK (source = 'DECLARED' OR kind = 'SOFT')
);
CREATE INDEX dependents ON operation_dependencies (dep_client_id, dep_operation_id);

CREATE TABLE validation_results (
  id bigserial PRIMARY KEY,
  operation_uid uuid NOT NULL REFERENCES operations,
  validator text NOT NULL,
  outcome text NOT NULL CHECK (outcome IN ('PASS','FAIL','UNKNOWN')),
  reason_code text NOT NULL,
  policy_version text,
  snapshot_version bigint,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE quarantine_records (
  operation_uid uuid PRIMARY KEY REFERENCES operations,
  reason_code text NOT NULL,
  expires_at timestamptz NOT NULL,
  blocking_since timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE review_evidence (
  evidence_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  operation_uid uuid NOT NULL REFERENCES operations,
  reason_ref text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('CONFIRMATION','CLOSURE')),
  finding text CHECK (finding IN ('SATISFIED','NOT_SATISFIED')),
  reviewer_id uuid NOT NULL REFERENCES principals,
  justification text NOT NULL CHECK (justification <> ''),
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((kind = 'CONFIRMATION') = (finding IS NOT NULL))
);

CREATE TABLE commit_intents (
  operation_uid uuid PRIMARY KEY REFERENCES operations,
  operation_digest text NOT NULL,
  snapshot_version bigint NOT NULL,
  state text NOT NULL DEFAULT 'INTENT_CREATED'
    CHECK (state IN ('INTENT_CREATED','SENT','CONFIRMED','FAILED')),
  attempts int NOT NULL DEFAULT 0,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE commit_acknowledgements (
  operation_uid uuid PRIMARY KEY REFERENCES operations,
  operation_digest text NOT NULL,
  committed_version bigint NOT NULL,
  confirmed_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE outbox (
  id bigserial PRIMARY KEY,
  topic text NOT NULL,
  body jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  processed_at timestamptz
);
CREATE INDEX outbox_todo ON outbox (id) WHERE processed_at IS NULL;

CREATE TABLE audit_logs (
  id bigserial PRIMARY KEY,
  tenant_id text,
  actor text NOT NULL,
  action text NOT NULL,
  target text,
  outcome text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
