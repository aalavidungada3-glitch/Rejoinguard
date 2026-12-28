CREATE TABLE medicines (
  code text PRIMARY KEY,
  name text NOT NULL,
  units bigint NOT NULL CHECK (units >= 0),
  row_version bigint NOT NULL DEFAULT 1
);

-- Raises the version even when other programs change the row and forget to.
CREATE FUNCTION bump_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.row_version = OLD.row_version THEN NEW.row_version := OLD.row_version + 1; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER bump_version BEFORE UPDATE ON medicines FOR EACH ROW EXECUTE FUNCTION bump_version();

CREATE TABLE locker_claims (
  locker_id text PRIMARY KEY,
  taken_by text NOT NULL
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

INSERT INTO medicines (code, name, units) VALUES ('PARA-500', 'Paracetamol 500 mg', 100);
