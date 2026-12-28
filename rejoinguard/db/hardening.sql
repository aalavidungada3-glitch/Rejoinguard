CREATE TABLE adapter_certificates (
  application_id text NOT NULL,
  build text NOT NULL,
  checks jsonb NOT NULL,
  passed_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (application_id, build)
);
CREATE TABLE rate_limits (
  principal_id uuid PRIMARY KEY REFERENCES principals,
  minute timestamptz NOT NULL,
  used int NOT NULL
);
CREATE INDEX unfinished_by_tenant ON operations (tenant_id)
  WHERE status NOT IN ('COMMITTED','REJECTED','CLOSED','SUPERSEDED');
