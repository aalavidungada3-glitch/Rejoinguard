30 runs for each attack and method. Seed 2026. Made with `python -m eval.attacks 30`.
Methods 1 and 2 are small models. Methods 3 and 4 are the real middleware on PostgreSQL.

## Attack requests that took effect (lower is better)

| Attack | 1 Signature only | 2 Signature + replay check | 3 All checks, strict order | 4 RejoinGuard |
|---|---|---|---|---|
| Forged signature | 0% | 0% | 0% | 0% |
| Request changed on its way | 0% | 0% | 0% | 0% |
| Old request sent again | 100% | 0% | 0% | 0% |
| Request removed on its way | 100% | 100% | 0% | 0% |
| Stolen laptop: beyond its permission | 100% | 100% | 0% | 0% |
| Stolen laptop: within its permission | 100% | 100% | 100% | 100% |
| Stolen laptop: waiting work after the report | 0% | 0% | 0% | 0% |
| Stolen laptop: blocks the queue | 100% | 100% | 0% | 0% |
| Stolen laptop: takes every free place | 100% | 100% | 0% | 100% |

## Honest requests done without waiting for a reviewer (higher is better)

| Attack | 1 Signature only | 2 Signature + replay check | 3 All checks, strict order | 4 RejoinGuard |
|---|---|---|---|---|
| Forged signature | 100% | 100% | 100% | 100% |
| Request changed on its way | 100% | 100% | 100% | 100% |
| Old request sent again | 100% | 100% | 100% | 100% |
| Request removed on its way | 100% | 100% | 100% | 100% |
| Stolen laptop: beyond its permission | 100% | 100% | 100% | 100% |
| Stolen laptop: within its permission | 100% | 100% | 100% | 100% |
| Stolen laptop: waiting work after the report | 100% | 100% | 100% | 100% |
| Stolen laptop: blocks the queue | 100% | 100% | 0% | 100% |
| Stolen laptop: takes every free place | 73% | 73% | 0% | 23% |

## Honest requests done after the review

| Attack | 1 Signature only | 2 Signature + replay check | 3 All checks, strict order | 4 RejoinGuard |
|---|---|---|---|---|
| Forged signature | 100% | 100% | 100% | 100% |
| Request changed on its way | 100% | 100% | 100% | 100% |
| Old request sent again | 100% | 100% | 100% | 100% |
| Request removed on its way | 100% | 100% | 100% | 100% |
| Stolen laptop: beyond its permission | 100% | 100% | 100% | 100% |
| Stolen laptop: within its permission | 100% | 100% | 100% | 100% |
| Stolen laptop: waiting work after the report | 100% | 100% | 100% | 100% |
| Stolen laptop: blocks the queue | 100% | 100% | 100% | 100% |
| Stolen laptop: takes every free place | 73% | 73% | 53% | 53% |

## How to read this

- The first two tables are measured before any reviewer acts.
- **Within its permission:** no method can tell a thief with the real key from the owner. Permissions
  limit the damage, and reporting the laptop ends it.
- **Takes every free place** is the weak point of safe bypass. It lets the thief's permitted requests
  through sooner too, while strict order makes everybody wait, the thief included. Honest requests that
  need a free place then fail. Only small permissions and a fast report help.
- **Methods 1 and 2 never wait** because they have no review step. They pay with the attacks above.
- The requests are generated, not taken from a real company.
