# RejoinGuard

Security middleware for work done offline. It checks every request that a device signed while it was
offline, and lets only valid ones change an application, at most once.

The main demo protects **administrator access**. Laptops without a connection sign requests such as
"give Asha admin access". When they reconnect, RejoinGuard accepts, refuses or holds each request.

## Run it

Needs Python 3.12, Node.js 22 and Docker Desktop.

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
docker compose down -v               # deletes local data from an earlier version
rm -f .env                           # Windows: del .env
python -m scripts.make_env           # creates new random passwords
docker compose up --build -d
python -m scripts.verify --demo      # runs all tests and the complete system, writes VERIFICATION.md
```

Delete the old `.env` and the old data, as shown. This version adds a database and two passwords.
If port 5432 is busy, add the line `DB_PORT=5433` to `.env`. Without Node.js, 2 tests are skipped, and without a JDK (17 or newer), 4.

| To see | Run |
|---|---|
| The web page | `python -m scripts.make_staff`, then open the link it prints |
| The same story in the terminal | `python -m scripts.demo` |
| The attack experiment (about 2 minutes on Linux, half an hour or more with Docker Desktop on Windows) | `python -m eval.attacks 30` |
| The comparison with escrow and strict order | `python -m eval.run 5000` |
| The charts | `python -m eval.charts` |
| Speed on this computer | `python -m eval.speed 1000` |
| What the risk score adds to each request | `python -m eval.speed 1000 --risk` |
| A flood from one device (about 1 minute, needs Docker) | `python -m eval.load` |
| Only the tests | `python -m pytest --ignore=tests/browser` (expect 707 passed, with the packages in `requirements-ml.txt`) |
| The tests of the web page | See below |

## Test the web page in browsers

The page needs Chrome or Edge 137, Firefox 129 or Safari 17, or newer. While Docker is running:

```bash
pip install -r requirements-browser.txt
playwright install chromium firefox webkit       # WebKit is the engine of Safari
python -m pytest tests/browser -rs               # 28 tests for each browser
```

To use the Chrome and Edge that are already installed, set `BROWSERS=chrome,msedge` first
(PowerShell: `$env:BROWSERS="chrome,msedge"`). These tests reset PAYROLL and the one-time codes.
On Windows, the tests run WebKit in Docker, because Playwright's WebKit for Windows cannot make Ed25519 keys.
The first run downloads its image (3.5 GB on disk). GitHub Actions runs all three engines after every push.

## Show it in five minutes

1. Open the web page. Set laptop A to offline, ask to raise the limit, then set it online. It is held.
2. On laptop B, give admin access to `field-ravi`. It is done at once, although A's request came first.
3. On both laptops, use `CODE-1002`. Only one works.
4. On laptop A, press both attack buttons. Both are refused or have no effect.
5. Report laptop A as stolen. Its held request now needs a second look. Reject it.
6. Show the security log, then `eval/charts/attacks.svg`.

## What it protects against

See `docs/SECURITY.md` for every attack, the defence, the test, and what is **not** covered.
See `docs/SAFE_BYPASS.md` for the main research claim and its proof.

## Who owns what

| Person | Folders and files | Guide |
|---|---|---|
| 1 | `intake/` (except `enroll.py`), `engine/trust.py`, `api/`, `sdk/`, `scripts/make_vectors.py` | `PERSON_1.md` |
| 2 | `engine/`, `worker.py`, `policies/access.py` | `PERSON_2.md` |
| 3 | other `policies/`, `adapters/`, `bootstrap.py`, `intake/enroll.py`, `apps/`, `eval/`, other `scripts/` | `PERSON_3.md` |
| All | `contracts/`, `registry.py`, `db/`, `migrations/`, `deploy/`, project files | this file |

## Daily limit

A permission can have a daily limit, next to its other limits: `{"users": "field-*", "per_day": 3}`. It counts the
requests of one device with one action on one item in 24 hours. More than that waits for a reviewer, before the queue,
so other devices are not held up. An allowed request uses up nothing. Without `per_day` there is no limit. The value 3
fits the demo and is no general advice: choose it from your own normal use.

## Risk score

Off by default, and **no trained model is included yet**, so turning it on does nothing until there is a `rejoinguard/risk/model.json`.
It compares each request with the earlier ones of the same device. Settings in `.env`, for the API and the worker:

| Setting | Meaning |
|---|---|
| `RISK_MODE` | `off`, `shadow` (scores are saved, nothing is held) or `hold` (a high score waits for a reviewer, before the queue) |
| `RISK_MODEL_SHA256` | The SHA-256 of `model.json`. If it does not match, the check is off and the log says so |

A score is computed once, when a request arrives. It can only send a request to a reviewer, who sees the reasons in words. If the
model fails, requests go on as without it, and the daily limit still applies.

## The applications

| Application | How it is connected | Code needed |
|---|---|---|
| **Administrator access** | Policy and adapter inside RejoinGuard | About 200 lines, because its rule is new |
| Textile stock | Adapter inside RejoinGuard, shared stock rule | About 25 lines |
| Booking | Separate service, called over HTTP | Adapter plus a 10-line service |
| Pharmacy | `apps/pharmacy/manifest.yaml` | None |

To add your own with YAML: create `apps/<name>/manifest.yaml`, add the `applied_operations` table from
`apps/pharmacy/schema.sql` to its database, add a version column and its trigger, and set its
database user, password and URL in `deploy/init.sql` and `docker-compose.yml`. Then restart the worker and
look for `application <name> is ready` in `docker compose logs worker`. If something is wrong with the tables,
the receipts or the permissions, it says `NOT READY` and names every problem. The other applications go on.

## Not built

- Load tests over a real network (`eval/load.py` runs on one computer)
- An operation can touch one item only
- See "What is not covered" in `docs/SECURITY.md`

## Metrics

`GET /api/v1/admin/metrics` with an administrator token gives numbers in the text format of Prometheus, for that tenant only:

| Name | Meaning |
|---|---|
| `rejoinguard_answers_total` | Answers by result (`accepted`, `held`, `refused`, `later`) and reason, since the API started |
| `rejoinguard_answer_seconds` | How long it took to check and save one request |
| `rejoinguard_operations` | Stored requests by status and reason |
| `rejoinguard_oldest_held_seconds` | Age of the oldest request that still waits |
| `rejoinguard_decided_24h`, `rejoinguard_decision_seconds_24h` | Requests decided in the last 24 hours, and the time from arrival to the final result |

Requests refused with 429 are not counted. A token made by `make_staff` ends after some hours, so a monitoring
system needs its own.

## SDKs

| Language | Folder | Needs | Keeps its data in |
|---|---|---|---|
| Python | `sdk/python` | `cryptography` | SQLite, with an encrypted key |
| TypeScript | `sdk/typescript` | Nothing | The browser's IndexedDB |
| Java 17 | `sdk/java` | Nothing | One encrypted file (`FileStore`) |

All three make the same bytes and signatures. `tests/vectors/signing.json` holds the shared examples.

## Backups

```bash
python -m scripts.backup             # saves all five databases in backups/<time>, while the system runs
python -m scripts.backup --check     # restores the newest into a temporary database and compares every table
```

To restore for real, with the same `.env`. **The first command deletes the current data:**

```bash
docker compose down -v
docker compose up -d --wait db
python -m scripts.backup --restore backups/<time>
docker compose up -d
```

With the production file, add `-f docker-compose.yml -f docker-compose.prod.yml` to each `docker compose` command.

## Before real use

1. Put the API behind a reverse proxy with HTTPS and limits per address.
2. Set `BOOKING_URL=https://...` in `.env`, and start with `docker compose -f docker-compose.yml -f docker-compose.prod.yml up --build -d`.
   This leaves out the demo page, its database access and plain HTTP to adapters.
3. Move the application databases to their own servers.
4. Run `python -m scripts.certify <name>` against a test copy of each remote adapter.
5. Run the backup above on a schedule and copy it to another computer. Add monitoring, load tests and an independent security review.

See `docs/ARCHITECTURE.md` for the diagram and `FIXES.md` for the problems found so far.
