# Person 1: trust and intake

Your part decides whether an operation can be trusted, and saves it without ever losing it.

| File | What it does |
|---|---|
| `intake/checks.py` | Strict JSON, signature check, position in the device's chain |
| `intake/auth.py` | Finds the user from a login token. Only the token's hash is stored |
| `intake/admission.py` | Admits, buffers or refuses an operation in one transaction |
| `intake/placement.py` | **New.** Queue now, wait, or fail? Checks prerequisites and quota |
| `intake/waiting.py` | **New.** The worker's sweep: releases, expires and finds cycles |
| `intake/epochs.py` | **New.** Gives a device a fresh chain after a loss or a leaked key |
| `engine/trust.py` | **New.** Holds unfinished work of a revoked key until a reviewer has looked |
| `api/limits.py` | **New.** Request size and rate limits |
| `api/main.py` | Endpoints for devices, reviewers and administrators |
| `sdk/python/offline_client.py` | Python device client |
| `sdk/typescript/src/index.ts` | **New.** The same client for browsers and Node.js |

## Follow one operation

1. `submit` parses it, and `receive` locks the device's checkpoint.
2. An exact retry gets the saved answer. An early one is saved as `BUFFERED_GAP`.
3. The next one in the chain goes to `admit`, and `find_place` chooses one of three results:
   `VALIDATED` with a queue number, `WAITING_DEPENDENCY` without one, or `REJECTED`.
4. `release_waiting` looks again every second at everything that waits.

## Be ready to answer

- **What happens when a laptop is stolen?** See "When a laptop is stolen" in `docs/SECURITY.md`. Learn the
  five steps.
- **What if the key is revoked just after the engine said yes?** `key_problem` runs again in the transaction
  that starts the commit, and locks the key's row, so one of the two must wait for the other.

- **How is the device key protected?** Python encrypts it with a password. In a browser, the key
  can be used but never read. Neither protects a device that is already controlled by an attacker.
- **Why is a waiting operation harmless to others?** It has no queue number, so it blocks nobody
  and cannot commit.
- **Why does the quota make it wait instead of refusing it?** A refusal would stop the device's
  whole chain, including work on other items.
- **How are cycles found?** Peel away everything that only leads into or out of a cycle. What
  remains is the cycle.
- **What happens to work lost with the old chain?** The device signs it again with a new ID and
  names the old one. Each old operation can be replaced once.
- **How do you know both SDKs agree?** Both must reproduce `tests/vectors/signing.json` exactly.

Your tests: `test_hostile_requests.py`, `test_stolen_device.py`, `test_p1_*.py`, `test_api.py`, `test_typescript_sdk.py`
