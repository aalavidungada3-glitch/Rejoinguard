-- One risk score for each request, computed once when it arrives. Not used for any decision about its content.
CREATE TABLE risk_scores (
  operation_uid uuid PRIMARY KEY REFERENCES operations,
  model_id text NOT NULL,
  score double precision,           -- empty: it could not be computed
  threshold double precision NOT NULL,
  held boolean NOT NULL,
  features jsonb NOT NULL,          -- numbers only, no user names
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (score IS NOT NULL OR NOT held)
);
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON risk_scores
  FOR EACH ROW EXECUTE FUNCTION append_only();

-- So that the history of a device, an item or a user name is found quickly.
CREATE INDEX chain_by_client ON operations (tenant_id, client_id, chain_verified_at);
CREATE INDEX chain_by_client_item ON operations (tenant_id, client_id, resource_key, chain_verified_at);
CREATE INDEX chain_by_item ON operations (resource_key, chain_verified_at);
-- fastupdate off: otherwise new entries wait in a list, and every search must read all of it
CREATE INDEX committed_by_payload ON operations USING gin ((envelope -> 'payload') jsonb_path_ops)
  WITH (fastupdate = off) WHERE status = 'COMMITTED';
