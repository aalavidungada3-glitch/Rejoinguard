# Security

## What is protected

Who is an administrator, how many there may be, and one-time access codes. The same protection works
for the other applications.

## Who might attack

- Someone on the network who reads, changes, repeats, delays or removes messages
- Someone without a key who writes requests in another device's name
- Someone who has stolen a laptop, with its working key and login
- An owner of a laptop who tries to do more than he may

RejoinGuard's own server, its database, the reviewers and the administrators are trusted.

## Attacks and defences

| Attack | Defence | Result | Test |
|---|---|---|---|
| Forged request | Ed25519 signature | Refused | `test_bad_signature`, attack `Forged signature` |
| Request changed on its way | The signature covers every field | Refused | attack `Request changed on its way` |
| Old request sent again | Request IDs and receipts | The old answer, no second effect | `test_admit_then_exact_retry` |
| Request removed on its way | Numbered chain of hashes | Later requests wait, the loss is visible | attack `Request removed on its way` |
| More than the permission allows | Permissions for each device: action, system, users, amount | Refused and logged | `test_permissions_limit_a_stolen_laptop` |
| Raise of the admin limit | A second person must approve | Held | `test_valid_request_passes_a_held_one` |
| Removing the last administrator | Rule in the policy and in the database | Refused | `test_decisions` |
| Same one-time code twice | One queue for each code | Only the first works | `test_two_laptops_use_the_same_code` |
| Held requests that block others | Safe bypass, 3 undecided requests per device and system | Provably safe work continues | attack `Stolen laptop: blocks the queue` |
| Stolen laptop, after the report | `contain`: login stopped, keys revoked, unfinished work held | Nothing more starts to commit without a reviewer | `tests/test_stolen_device.py` |
| Stolen laptop, before the report | Daily limit for each action and system (`per_day`) | More than the limit waits for a reviewer, before the queue | `tests/test_daily_limit.py`, attack `Stolen laptop: takes every free place` |
| Unusual requests of a stolen laptop (off by default) | Risk score (`RISK_MODE=hold`) | Waits for a reviewer, before the queue. A score never approves anything | `tests/test_risk_hold.py` |
| Flooding | Limits on size, rate, open requests, queue, device and tenant | Refused or waits | `tests/test_p1_limits.py`, `tests/test_load.py`, `eval/load.md` |
| Another tenant's data | Every query is limited to the tenant | Looks like missing data | `test_other_tenants_and_missing_ids_look_the_same` |
| Changing the log | Database trigger | Refused | `test_history_cannot_be_changed` |

## When a laptop is stolen

An administrator calls `POST /api/v1/admin/clients/{name}/contain`, or presses "Report as stolen".

1. Its login stops, and all its keys are revoked, in one transaction.
2. New requests are refused.
3. Requests that are not finished get the reason `KEY_REVOKED_REVIEW`. A reviewer decides about each one.
   Allowing it means "this was sent before the theft". It does not approve what it asks for.
4. The key is checked again in the same transaction that starts each commit, so nothing can slip through
   between the decision and the commit.
5. A commit that had already been sent but has no answer is cancelled. If it had already happened, it
   stays, and the log shows it.

## What is not covered

- **A thief before the report.** With the real key, he can do what the laptop was allowed to do. Small
  permissions limit the damage. He can also use up free places, which then blocks honest requests: see
  `Stolen laptop: takes every free place` in `eval/attacks.md`. Safe bypass does not help there. A daily limit does,
  but only in part: it counts each system by itself, the first requests of each day are free, and a thief who stays
  below it is not stopped. A permission without `per_day` has no daily limit.
- **Everything that looks usual.** The risk score is off by default, and no trained model is included yet. A device with fewer than 20
  committed requests in 28 days gets no score, and a patient thief can copy the normal habits of the laptop.
- **A finished request** is not undone. The log shows which device did it.
- **A lie by an honest device.** A signature shows who asked, not whether the request is wise.
- **A hacked RejoinGuard server, database, reviewer or administrator.** One reviewer is enough to approve.
- **Encryption on the network** must come from HTTPS in front of the API.
- **The newest requests of a chain.** If the last ones are removed, no gap shows until the device sends again.

## Future work

None of this is built yet.

- **A total limit across all systems.** Today `per_day` counts each system by itself, so a thief can use the free requests
  of every system that the laptop may change.
- **A PIN before each administrator change.** A stolen laptop that is still unlocked would then not be enough.
- **A stricter limit for new laptops.** A laptop with fewer than 20 committed requests in 28 days gets no risk score, so its daily
  limit could be lower until it has a history.
- **A weekly limit.** It would slow down a thief who stays below the daily limit every day.
- **A faster risk score.** It adds 10.3 ms for 95 of 100 requests, and target M9 is less than 5 ms. Most of it is round trips to the
  database. See `eval/speed_risk.md`.
