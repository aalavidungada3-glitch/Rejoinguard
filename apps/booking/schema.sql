CREATE TABLE bookings (
  booking_id text PRIMARY KEY,
  holder text NOT NULL
);

CREATE TABLE applied_operations (
  tenant_id text NOT NULL,
  client_id text NOT NULL,
  operation_id text NOT NULL,
  operation_digest text NOT NULL,
  payload_hash text NOT NULL,
  outcome text NOT NULL CHECK (outcome IN ('COMMITTED','CANCELLED')),
  adapter_receipt_id uuid NOT NULL DEFAULT gen_random_uuid(),
  committed_version bigint,
  committed_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, client_id, operation_id)
);
