# Verification report

- Date: 2026-12-30 15:49 UTC
- Computer: Windows-11-10.0.26300-SP0, Python 3.12.7, Node.js v24.11.1
- Commit: 3f7da73

| Check | Result |
|---|---|
| Required packages | PASS |
| Python files compile | PASS |
| Test suite (PostgreSQL) | PASS |
| Complete system (Docker) | PASS |
| Web page in browsers (Playwright) | PASS |

| Package | Version |
|---|---|
| fastapi | 0.136.1 |
| starlette | 1.0.1 |
| uvicorn | 0.54.0 |
| pydantic | 2.13.5 |
| sqlalchemy | 2.0.59 |
| alembic | 1.18.4 |
| psycopg | 3.3.4 |
| cryptography | 50.0.1 |
| httpx | 0.28.1 |
| pyyaml | 6.0.3 |
| pytest | 9.1.1 |

## Required packages

```text
all installed
```

## Python files compile

```text

```

## Test suite (PostgreSQL)

```text
........................................................................ [ 16%]
........................................................................ [ 33%]
........................................................................ [ 50%]
........................................................................ [ 66%]
........................................................................ [ 83%]
........................................................................ [100%]
============================== warnings summary ===============================
.venv\Lib\site-packages\starlette\testclient.py:45
  C:\Users\punni\Downloads\rejoinguard\.venv\Lib\site-packages\starlette\testclient.py:45: DeprecationWarning: The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead.
    _PortalFactoryType = Callable[[], AbstractContextManager[anyio.abc.BlockingPortal]]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
432 passed, 1 warning in 327.62s (0:05:27)
```

## Complete system (Docker)

```text
1. SERVER-BF9CAA may have 3 administrators and has 1. Two requests made offline arrive in the wrong order
   'remove asha' arrives first : BUFFERED_GAP
   'add asha' arrives          : COMMITTED (OK)
   'remove asha' now           : COMMITTED (OK)
2. A held request does not block the valid work of others
   laptop a asks for 5 places  : QUARANTINED (REVIEW_REQUIRED)
   laptop b adds ravi          : COMMITTED (OK)
3. A one-time code is used on two offline laptops
   device-afb7f1               : COMMITTED (OK)
   device-05101a               : REJECTED (CODE_ALREADY_USED)
4. Attacks
   forged request              : SIG_INVALID
   changed request             : IDEMPOTENCY_CONFLICT
   old request sent again      : COMMITTED is only the old answer, nothing happens twice
   removes the main admin      : REJECTED (GRANT_LIMIT_EXCEEDED)
5. Laptop a is reported stolen while its request still waits
   its login now               : 401
   its waiting request         : QUARANTINED (KEY_REVOKED_REVIEW)
   after the reviewer's answer : REJECTED (KEY_REVOKED_DECLINED)
6. The same middleware protects other applications
   warehouse: receipt of 500   : QUARANTINED (REVIEW_REQUIRED)
   warehouse: sale of 5        : COMMITTED (OK)
   warehouse: after the review : COMMITTED (OK)
   booking: the same room      : COMMITTED (OK)
   booking: the same room      : REJECTED (ALREADY_TAKEN)
   pharmacy, YAML file only    : COMMITTED (OK)
Everything happened as expected.
```

## Web page in browsers (Playwright)

```text
........................................................................ [ 92%]
......                                                                   [100%]
78 passed in 601.68s (0:10:01)
```
