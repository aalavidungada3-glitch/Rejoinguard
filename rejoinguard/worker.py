import logging
import os
import time
from rejoinguard.bootstrap import register_apps
from rejoinguard.db.engine import connect
from rejoinguard.engine.locks import lock_engine, resource_lock
from rejoinguard.engine.process import process_resource, resources_with_work
from rejoinguard.engine.settled import advance_checkpoints
from rejoinguard.intake.admission import promote_ready
from rejoinguard.intake.waiting import release_waiting

log = logging.getLogger("worker")

def run_once(db, locks) -> int:
    """One round of work. Returns how many items it looked at."""
    for step in (promote_ready, release_waiting):       # a problem in one must not stop the other
        try:
            step(db)
        except Exception:
            log.exception("waiting operations could not be moved; it will be retried")
    done = 0
    for _ in range(100):        # finishing work can free waiting operations, so look again
        keys = resources_with_work(db)
        for key in keys:
            try:
                with resource_lock(locks, key) as mine:
                    if mine:
                        process_resource(db, key)
            except Exception:
                log.exception("item %s failed; it will be retried", key)
        done += len(keys)
        if not keys or not release_waiting(db):
            break
    try:
        advance_checkpoints(db)
    except Exception:
        log.exception("checkpoints could not be moved; it will be retried")
    return done

def main():
    logging.basicConfig(level=logging.INFO)
    register_apps()
    db, locks = connect(os.environ["RG_DB"]), lock_engine(os.environ["RG_DB"])
    log.info("worker started")
    while True:
        try:
            run_once(db, locks)
        except Exception:
            log.exception("worker loop failed")
        time.sleep(1)

if __name__ == "__main__":
    main()
