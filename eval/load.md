# Load test: a flood from one device

- 2026-12-30, Windows-11-10.0.26300-SP0, 12 processors. Everything ran on this one computer, without a real network.
- One device sent 6356 requests in 30 seconds over 48 connections. Another device worked normally on the same system.

| Check | Result |
|---|---|
| Every honest request was saved and committed | PASS |
| The limits refused a part of the flood (429) | PASS |
| No server error and no lost connection | PASS |
| The flood has at most 3 undecided requests in the queue | PASS |
| At most 500 of its requests wait, and at most 1000 are early | PASS |

| Answers for the honest device | Requests | Median | 95 of 100 are faster than | Slowest |
|---|---|---|---|---|
| Before the flood | 22 | 47 ms | 68 ms | 75 ms |
| During the flood | 39 | 198 ms | 581 ms | 618 ms |

| Answers to the flood | Requests |
|---|---|
| 429 | 6271 |
| 200 | 85 |
| Inside the batches: saved, or saved before | 1828 |
| Inside the batches: BUFFER_FULL | 1 |

| What the flood left behind | Requests |
|---|---|
| BUFFERED_GAP | 25 |
| QUARANTINED | 3 |
| WAITING_DEPENDENCY | 3 |
