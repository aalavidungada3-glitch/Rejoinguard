# Person 3: applications, plug-and-play and evaluation

Your part proves the middleware is universal, and measures whether it helps.

| File | What it does |
|---|---|
| `policies/counter.py`, `policies/unique.py` | The two reusable rules |
| `adapters/base.py` | The safe commit steps shared by every application |
| `adapters/textile.py`, `adapters/booking.py` | Adapters written by hand |
| `adapters/http_remote.py`, `http_server.py` | **New.** Runs an adapter as a separate service |
| `adapters/certify.py`, `scripts/certify.py` | **New.** Tests a remote adapter from outside before it may be used |
| `adapters/manifest.py` | **New.** Connects an application from a YAML file |
| `apps/pharmacy/` | **New.** An application with no Python code |
| `adapters/access.py`, `apps/access/schema.sql` | **New.** The administrator application. Its database repeats the rules |
| `apps/demo/index.html` | Demo page with two laptops, a reviewer and attacks |
| `eval/baselines.py`, `eval/run.py` | Compares six methods on the same queues |
| `eval/attacks.py` | **New.** Nine attacks on four systems |
| `eval/charts.py`, `eval/speed.py` | **New.** Pictures and speed |
| `bootstrap.py`, `intake/enroll.py` | Connects applications, registers devices and staff |

## Reading the experiment

`eval/results.md` holds the numbers. Report all of them, including the ones that look bad:

- RejoinGuard ends with the same commits as strict FIFO, and decides more before the review.
- Method D commits more operations in total and is often faster. Its cost is priority violations:
  a later sale takes stock that an earlier one needed.
- In random queues these violations are rare. Say so, and show when they matter.
- Method E, escrow, decides more before the review than RejoinGuard. Its cost is that many queues end
  differently from strict order. Say both.
- In `eval/attacks.md`, the last attack is where safe bypass is weak. Show it yourself before somebody asks.
- The queues are random numbers, not real warehouse data. That is a limit of the study.

## Be ready to answer

- **Why does the database repeat the rules?** So that a mistake in the adapter, or another program, still
  cannot break them. `test_the_database_itself_refuses_to_break_the_rules` tries it.
- **Are the first two systems in the attack experiment fair?** They are small models that show what each
  protection adds. They are not real products. Say so.

- **What must an application provide?** A PostgreSQL database, the receipts table, a version column
  and a rule that fits a template. It is low-code, not zero change.
- **Why are table names in the manifest checked so strictly?** They become part of SQL text.
- **Why certify?** An adapter that wrongly claims to be safe could apply work twice. See `FIXES.md`
  for what certification cannot prove.
- **What if the remote adapter does not answer?** The effect is unknown, so the engine asks again.
- **How do you know the core is universal?** `test_core_is_independent.py` fails if the core imports
  an application, and five kinds of adapter pass the same conformance tests.

Your tests: `tests/browser`, `test_operations.py`, `test_attacks.py`, `test_p3_*.py`, `test_end_to_end.py`
