CREATE TABLE stock (
  sku text PRIMARY KEY,
  quantity bigint NOT NULL CHECK (quantity >= 0),
  row_version bigint NOT NULL DEFAULT 1
);
-- Raises the version even when other programs change the row and forget to.
CREATE FUNCTION bump_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.row_version = OLD.row_version THEN NEW.row_version := OLD.row_version + 1; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER bump_version BEFORE UPDATE ON stock FOR EACH ROW EXECUTE FUNCTION bump_version();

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
INSERT INTO stock (sku, quantity) VALUES ('SKU-A', 100), ('SKU-B', 100);
