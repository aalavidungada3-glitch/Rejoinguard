-- Set when a reviewer asks to close an operation. The worker does the closing safely.
ALTER TABLE operations ADD COLUMN close_requested text;
CREATE INDEX waiting_operations ON operations (tenant_id, client_id, resource_key)
  WHERE status = 'WAITING_DEPENDENCY';
-- Not needed: the engine sees a policy/adapter disagreement on the operation itself.
ALTER TABLE resource_queues DROP COLUMN model_incomplete;
