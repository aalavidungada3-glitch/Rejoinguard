# Architecture

This replaces Figure 1 of the PRD. GitHub draws the diagram below.

```mermaid
flowchart TD
  C[Offline client or SDK<br/>signs and queues] -->|signed batch| G
  subgraph RG[RejoinGuard]
    G[Trust gate<br/>login, limits, signature, chain, grants] --> S[(Submission checkpoint<br/>received and trusted)]
    G -->|too early| B[Gap buffer] --> G
    G --> P{Place}
    P -->|prerequisite or quota| W[Waiting] --> P
    P -->|queue number| E[Validators and decision engine<br/>PASS, FAIL, UNKNOWN]
    E -->|any FAIL| R[REJECTED]
    E -->|any UNKNOWN| Q[QUARANTINED] -->|evidence or change| E
    X[Key revoked] -.->|unfinished work| Q
    E -->|all PASS| I[Commit intent, saved first<br/>key checked again]
    I --> K[Commit acknowledgement]
    K --> A[(Application-commit checkpoint<br/>finished without a gap)]
    R --> A
  end
  subgraph APP[Application]
    T[Adapter: check, change, receipt<br/>one transaction] --> D[(Application data and receipts)]
  end
  I -->|apply, or cancel| T
  T -->|answer| K
  T -.->|no answer: ask again| I
```

## The two checkpoints

Both belong to one device and one epoch, and both follow the device's own sequence numbers.

| | Submission checkpoint | Application-commit checkpoint |
|---|---|---|
| Table | `submission_checkpoints` | `application_checkpoints` |
| Meaning | Received, signed correctly, no gap | Every operation up to here has its final result |
| Moves when | An operation joins the chain | No open operation is left before it |
| Used for | Accepting the next operation | Telling a device what is finished |

Commits may happen in another order, for example when a safe sale passes a held receipt. The
application-commit checkpoint does not skip the held receipt. It waits, then moves past both.
It counts final results of every kind; `committed` says how many of them changed the application.

The proof that one operation was applied is still its receipt in the application's own database.
The checkpoint is a summary of the acknowledgements, not a replacement for receipts.

## Isolation

Each service has its own database user, which can reach only its own database and only the actions
it needs. The API has no access to any application. For the demo page only, it can read the administrator
list with a user that cannot change anything. The databases share one PostgreSQL server, so
this is separation by permissions, not separate infrastructure.

## What certification means

`scripts.certify` tests how a remote adapter behaves. It is evidence, not a proof of atomicity.
It cannot see a crash between the data change and the receipt, or stop an owner who cheats on
purpose. The adapter's owner must also run `tests/test_p3_conformance.py`.
