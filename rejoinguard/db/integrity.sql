-- The application-commit checkpoint. Every operation of this device up to settled_seq has its
-- final result, and every COMMITTED one among them is confirmed by the application.
CREATE TABLE application_checkpoints (
  tenant_id text NOT NULL,
  client_id text NOT NULL,
  epoch int NOT NULL,
  settled_seq int NOT NULL,
  settled_hash text NOT NULL,
  committed int NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, client_id, epoch),
  FOREIGN KEY (tenant_id, client_id, epoch) REFERENCES submission_checkpoints
);
CREATE INDEX unfinished_by_client ON operations (tenant_id, client_id, epoch, sequence)
  WHERE status NOT IN ('COMMITTED','REJECTED','CLOSED','SUPERSEDED');

-- A final result can never change, whatever a slow or broken worker tries.
CREATE FUNCTION keep_final_status() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status IN ('COMMITTED','REJECTED','CLOSED','SUPERSEDED') AND NEW.status <> OLD.status THEN
    RAISE EXCEPTION USING MESSAGE = 'operation is already ' || OLD.status;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER keep_final_status BEFORE UPDATE OF status ON operations
  FOR EACH ROW EXECUTE FUNCTION keep_final_status();

-- History can be added to, never changed.
CREATE FUNCTION append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' can only be added to'; END $$;
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON audit_logs
  FOR EACH ROW EXECUTE FUNCTION append_only();
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON review_evidence
  FOR EACH ROW EXECUTE FUNCTION append_only();

ALTER TABLE principals ADD COLUMN expires_at timestamptz;
