from sqlalchemy import text

def advance_checkpoints(db) -> int:
    """Moves each device's application-commit checkpoint forward. It never moves back, because it
    follows the device's own sequence and final results cannot change. Commits may still happen in
    another order: the checkpoint simply waits until there is no gap. Returns how many moved."""
    with db.begin() as c:
        return c.execute(text("""
            WITH behind AS (
              SELECT s.tenant_id, s.client_id, s.epoch, coalesce(a.settled_seq, 0) AS old,
                coalesce((SELECT min(o.sequence) - 1 FROM operations o
                  WHERE o.tenant_id = s.tenant_id AND o.client_id = s.client_id AND o.epoch = s.epoch
                    AND o.chain_verified_at IS NOT NULL
                    AND o.status NOT IN ('COMMITTED','REJECTED','CLOSED','SUPERSEDED')),
                  s.last_verified_seq) AS seq
              FROM submission_checkpoints s LEFT JOIN application_checkpoints a
                ON a.tenant_id = s.tenant_id AND a.client_id = s.client_id AND a.epoch = s.epoch
              WHERE coalesce(a.settled_seq, 0) < s.last_verified_seq)
            INSERT INTO application_checkpoints AS t
              (tenant_id, client_id, epoch, settled_seq, settled_hash, committed)
            SELECT b.tenant_id, b.client_id, b.epoch, b.seq,
              (SELECT o.operation_digest FROM operations o WHERE o.tenant_id = b.tenant_id
                AND o.client_id = b.client_id AND o.epoch = b.epoch AND o.sequence = b.seq
                AND o.chain_verified_at IS NOT NULL),
              (SELECT count(*) FROM operations o JOIN commit_acknowledgements k USING (operation_uid)
                WHERE o.tenant_id = b.tenant_id AND o.client_id = b.client_id AND o.epoch = b.epoch
                AND o.sequence <= b.seq AND o.status = 'COMMITTED')
            FROM behind b WHERE b.seq > b.old
            ON CONFLICT (tenant_id, client_id, epoch) DO UPDATE SET settled_seq = excluded.settled_seq,
              settled_hash = excluded.settled_hash, committed = excluded.committed, updated_at = now()
              WHERE t.settled_seq < excluded.settled_seq""")).rowcount
