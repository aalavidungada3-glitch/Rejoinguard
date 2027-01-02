# Verification report

- Date: 2027-01-02 12:41 UTC
- Computer: Windows-11-10.0.26300-SP0, Python 3.12.7, Node.js v24.11.1
- Commit: b5caeb3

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
p1:
........................................................................ [ 24%]
........................................................................ [ 48%]
........................................................................ [ 72%]
........................................................................ [ 96%]
.........                                                                [100%]
============================== warnings summary ===============================
.venv\Lib\site-packages\starlette\testclient.py:45
  C:\Users\punni\Downloads\rejoinguard-ml\.venv\Lib\site-packages\starlette\testclient.py:45: DeprecationWarning: The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead.
    _PortalFactoryType = Callable[[], AbstractContextManager[anyio.abc.BlockingPortal]]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
297 passed, 1 warning in 248.05s (0:04:08)
p2:
........................................................................ [ 17%]
........................................................................ [ 35%]
........................................................................ [ 52%]
........................................................................ [ 70%]
........................................................................ [ 87%]
..................................................                       [100%]
============================== warnings summary ===============================
.venv\Lib\site-packages\starlette\testclient.py:45
  C:\Users\punni\Downloads\rejoinguard-ml\.venv\Lib\site-packages\starlette\testclient.py:45: DeprecationWarning: The anyio.abc.BlockingPortal alias is deprecated, use anyio.from_thread.BlockingPortal instead.
    _PortalFactoryType = Callable[[], AbstractContextManager[anyio.abc.BlockingPortal]]

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
410 passed, 1 warning in 290.31s (0:04:50)
Total: 707 passed
```

## Complete system (Docker)

```text
1. SERVER-07B1A4 may have 3 administrators and has 1. Two requests made offline arrive in the wrong order
   'remove asha' arrives first : BUFFERED_GAP
   'add asha' arrives          : COMMITTED (OK)
   'remove asha' now           : COMMITTED (OK)
2. A held request does not block the valid work of others
   laptop a asks for 5 places  : QUARANTINED (REVIEW_REQUIRED)
   laptop b adds ravi          : COMMITTED (OK)
3. A one-time code is used on two offline laptops
   device-780029               : COMMITTED (OK)
   device-739b9a               : REJECTED (CODE_ALREADY_USED)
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
7. A laptop may add 3 administrators a day without a reviewer
   request 1                   : COMMITTED (OK)
   request 2                   : COMMITTED (OK)
   request 3                   : COMMITTED (OK)
   request 4                   : WAITING_DEPENDENCY (DAILY_LIMIT_REVIEW)
   another laptop              : COMMITTED (OK)
   request 4 after the review  : COMMITTED (OK)
Everything happened as expected.
```

## Web page in browsers (Playwright)

```text
........................................................................ [ 82%]
...............                                                          [100%]
87 passed in 713.42s (0:11:53)
```
