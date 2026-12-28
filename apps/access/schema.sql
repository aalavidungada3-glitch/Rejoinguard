-- The privileged-access application: who is an administrator of which system.
CREATE TABLE systems (
  system_id text PRIMARY KEY,
  admin_limit int NOT NULL CHECK (admin_limit > 0),
  row_version bigint NOT NULL DEFAULT 1
);
CREATE TABLE system_admins (
  system_id text NOT NULL REFERENCES systems,
  username text NOT NULL,
  granted_by text NOT NULL,          -- the device whose signed operation did this
  granted_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (system_id, username)
);
-- code_id is the public number of a code, never the secret itself
CREATE TABLE access_codes (
  code_id text PRIMARY KEY,
  used_by text,
  used_at timestamptz,
  CHECK ((used_by IS NULL) = (used_at IS NULL))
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

INSERT INTO systems (system_id, admin_limit) VALUES ('PAYROLL', 4), ('VPN', 5);
INSERT INTO system_admins (system_id, username, granted_by) VALUES
  ('PAYROLL', 'root-admin', 'setup'), ('PAYROLL', 'field-old', 'setup'), ('VPN', 'root-admin', 'setup');
INSERT INTO access_codes (code_id) VALUES ('CODE-1001'), ('CODE-1002'), ('CODE-1003');

-- Every change raises the version, even when another program makes it.
CREATE FUNCTION bump_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.row_version = OLD.row_version THEN NEW.row_version := OLD.row_version + 1; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER bump_version BEFORE UPDATE ON systems FOR EACH ROW EXECUTE FUNCTION bump_version();

-- The last line of defence: the limit holds whatever program writes here.
CREATE FUNCTION check_admins() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target text; n int; most int;
BEGIN
  target := CASE WHEN TG_OP = 'DELETE' THEN OLD.system_id ELSE NEW.system_id END;
  UPDATE systems SET row_version = row_version + 1 WHERE system_id = target RETURNING admin_limit INTO most;
  SELECT count(*) INTO n FROM system_admins WHERE system_id = target;
  IF n > most OR n < 1 THEN
    RAISE EXCEPTION USING ERRCODE = 'check_violation',
      MESSAGE = 'system ' || target || ' would have ' || n || ' administrators';
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER check_admins AFTER INSERT OR DELETE ON system_admins
  FOR EACH ROW EXECUTE FUNCTION check_admins();
CREATE FUNCTION no_move() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'add and remove administrators, do not change them'; END $$;
CREATE TRIGGER no_move BEFORE UPDATE ON system_admins FOR EACH ROW EXECUTE FUNCTION no_move();
CREATE FUNCTION check_limit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (SELECT count(*) FROM system_admins WHERE system_id = NEW.system_id) > NEW.admin_limit THEN
    RAISE EXCEPTION USING ERRCODE = 'check_violation',
      MESSAGE = 'system ' || NEW.system_id || ' has more administrators than that';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER check_limit BEFORE UPDATE OF admin_limit ON systems FOR EACH ROW EXECUTE FUNCTION check_limit();
