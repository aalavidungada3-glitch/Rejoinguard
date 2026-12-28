# Fixes after the Days 1-10 reviews

## First review

| # | Problem | Fix | Test |
|---|---|---|---|
| 1 | Tests could not start without the `rfc8785` package | Replaced by 30 lines in `contracts/canonical.py`. Signatures are unchanged. Two unused packages were removed | `test_python_still_matches_the_shared_examples` |
| 2 | A remote adapter was trusted because of what it said about itself | It must pass 8 checks (`scripts.certify`). Only that exact build is used | `test_p3_certification.py` |
| 3 | The Python SDK stored its private key unencrypted | Encrypted with a password (scrypt and AES-256-GCM). Old files are upgraded | `test_private_key_is_encrypted` |
| 4 | The adapter secret could travel over plain HTTP | HTTPS is required, except on a private development network. Two secrets can be valid while one is replaced | `test_unsafe_addresses_are_refused` |
| 5 | No limits on request size, rate or tenant | 1 MB per request, 20,000 characters per operation, 3,000 operations or requests per user per minute, 20,000 unfinished operations per tenant | `test_p1_limits.py` |
| 6 | Installation was never tested from empty | Migrations run first, in their own step. GitHub Actions now also starts the full system and runs the demo | `clean-install` job |
| 7 | **Not in the review:** a NUL character, a very long name or a deeply nested payload crashed the request | Refused as `MALFORMED`. Both SDKs refuse them before signing | `test_hostile_content_is_refused_and_never_crashes` |
| 8 | **Not in the review:** long lines of waiting work were rechecked every round | Each line is checked once per round | `test_a_long_line_is_not_checked_again_and_again` |

## Second review

| # | Problem | Fix | Test |
|---|---|---|---|
| 9 | `cancel` did not check the adapter's build | Every request goes through one certified path, and the service requires the build | `test_a_replaced_service_cannot_pretend_to_cancel` |
| 10 | Plain HTTP was allowed to any address | Only named hosts, and only if every address is private. Checked before each request | `test_plain_http_stays_on_a_private_network` |
| 11 | Adapter answers had no size limit | 100 KB and 10 seconds for the whole answer. JSON only, no compression, no proxy | `test_p3_remote_security.py` |
| 12 | No application-commit checkpoint | `application_checkpoints`, explained in `docs/ARCHITECTURE.md` | `test_application_checkpoint_waits_for_gaps` |
| 13 | All services used the database superuser | One restricted user per service, with random passwords from `scripts.make_env` | Demo in the `clean-install` job |
| 14 | The manifest was compared with the database only once | Compared again every 30 seconds | `test_a_later_change_of_the_tables_is_noticed` |
| 15 | Package versions were not fixed | Exact versions in `requirements.txt` | `pip check` in GitHub Actions |
| 16 | GitHub Actions did not build the TypeScript SDK | It builds it, compares it with the committed build and runs its tests | `test` job |

## Found in our own audit

| # | Problem | Fix | Test |
|---|---|---|---|
| 17 | After a restart, `apply` was also sent without a certificate check | Same path as 9 | `test_first_request_after_a_restart_is_certified_too` |
| 18 | After an adapter upgrade, unfinished work could be stuck forever | A new certified build is noticed, and the work continues | `test_unfinished_work_continues_after_a_certified_upgrade` |
| 19 | A slow worker that lost its lock could change a finished operation | The code and a database trigger both refuse | `test_a_final_result_never_changes` |
| 20 | An error inside a policy blocked its item forever | The operation is quarantined, so the hold limit applies | `test_a_broken_policy_does_not_block_the_item_forever` |
| 21 | `.env` with its passwords was copied into the Docker image | Excluded. Each service receives only its own passwords | |
| 22 | Bad signatures, denied access and administrator changes were not logged | All are in `audit_logs`, which cannot be changed | `test_suspicious_requests_are_logged` |
| 23 | A stolen login token could not be stopped, and staff tokens never expired | Replace or disable a device login. Demo staff tokens last 12 hours | `test_client_login_can_be_replaced_and_stopped` |
| 24 | Unknown payload versions were accepted | Denied with `SCHEMA_UNSUPPORTED` | `test_unknown_payload_version_is_denied_not_guessed` |
| 25 | A database restart could break open connections, and nothing reported readiness | Connections are tested before use, with time limits. New `/api/v1/ready` | `test_ready` |

## Cybersecurity version

| # | Problem | Fix | Test |
|---|---|---|---|
| 26 | **Installation failed with the real database driver.** It reads `%` as a parameter, and `integrity.sql` contained two. Earlier tests used a stand-in driver that allowed them | No `%` in any SQL file | `test_no_percent_signs` |
| 27 | After a key was revoked, requests that were already accepted could still commit | They wait for a reviewer. The key is checked again when each commit starts | `test_stolen_device.py` |
| 28 | A commit without an answer was tried again even if the key had been revoked | It is cancelled instead | `test_commit_without_an_answer_when_the_key_is_revoked` |
| 29 | Stopping a stolen device took two separate steps | One request, `contain`, does both | `test_contain_a_stolen_device_and_read_the_log` |
| 30 | Requests beyond a device's permission were refused but not logged | Logged as `DENIED` | the same test |
| 31 | The demo failed after many runs, because the stock ran out | Each run creates its own items | `scripts.demo --check` |
| 32 | No comparison with escrow, and no measurement of attacks | Baseline E and `eval/attacks.py` | `test_escrow_by_hand`, `test_attacks.py` |

## Full audit of the complete project

Lines are those of the version before the fix.

| # | File and line | Problem | Fix | Test |
|---|---|---|---|---|
| 33 | `intake/admission.py` 37 | A permission with the wrong type, such as `"max_receipt": "1000"`, crashed every request of that device | Refused with `PERMISSION_INVALID` and logged | `test_a_wrong_permission_refuses_instead_of_crashing` |
| 34 | `worker.py` 16-20, `intake/admission.py` 237 | One broken device stopped the worker's housekeeping, so expired requests of **other** devices stayed open while nothing else was going on | Each device and each step on its own | `test_one_broken_device_does_not_stop_the_others` |
| 35 | `api/main.py` 150, 166-251 | The NUL character in 8 kinds of administrator and reviewer requests crashed them | Refused with 422 | `test_hostile_requests.py` |
| 36 | `api/main.py` 182 | A device could be added for an application that does not exist. All its requests then crashed | Refused with 422. If an application is switched off later, devices keep their work | `test_an_application_that_was_switched_off` |
| 37 | `apps/demo/index.html` 169, 248 | Reported as stolen in another tab, a laptop froze the whole page | It is shown as stolen, and the rest goes on | `test_a_laptop_reported_somewhere_else_...` |
| 38 | `apps/demo/index.html` 252 | After 12 hours, the page was stuck without a way to enter new tokens | The form comes back | `test_expired_staff_login_...` |
| 39 | `apps/demo/index.html` 110 | Requests of other applications were shown as "Remove admin access from undefined" | Shown with their real content and item | `test_requests_of_other_applications_...` |
| 40 | `apps/demo/index.html` 202 | Buttons were replaced every 1.5 seconds, so a click could be lost | Replaced only when something changed | `test_buttons_stay_in_place_...` |
| 41 | `apps/demo/index.html` 248, 257 | "Start with two new laptops" could show a false "server cannot be reached" | Old updates are ignored | `test_new_laptops_again_and_again` |
| 42 | `apps/demo/index.html` 151, 169, 248 | Without a server, new requests were not shown, attacks gave a wrong reason, and the warning stayed after the server was back | All three corrected | `test_server_away_and_back` |
| 43 | `apps/demo/index.html` 223 | An old browser gave a technical error | It names the versions that work | `test_an_old_browser_...` |
| 44 | `api/main.py` 54 | The browser could show the old page after an update | `Cache-Control: no-store` | `test_the_page_is_never_an_old_copy` |
| 45 | `apps/demo/index.html` 122 | Screen readers could not tell whether a laptop is online | `aria-pressed` | `test_keyboard_and_names` |
| 46 | `scripts/local.py` 18 | `localhost` makes every connection slow on many Windows computers, because IPv6 is tried first | `127.0.0.1` | |
| 47 | `scripts/demo.py` 16 | Right after `docker compose up`, the demo stopped with a connection error | It waits up to a minute, then says what to do | |
| 48 | 6 test files, `scripts/verify.py` 21, `scripts/make_env.py` 16 | Unused imports, a file opened without its encoding, Windows line endings in `.env` | Cleaned | |

## Outside review

Three findings were checked. One was wrong: the worker has had `restart: unless-stopped` in every version.

| # | File | Problem | Fix | Test |
|---|---|---|---|---|
| 49 | `docker-compose.yml` | The database, not the worker, had no restart policy | `restart: unless-stopped` | `test_every_service_comes_back_after_a_crash` |
| 50 | `adapters/manifest.py` | A receipts table with missing or short columns, extra rules, missing permissions or a weak unique index was accepted. Every commit or cancellation then failed and was repeated for ever | Trial receipts are stored, read back and undone. Columns, types and permissions of the application's tables are checked too | `test_unready_tables_are_refused`, `test_missing_permissions_are_found` |
| 51 | `bootstrap.py` | A wrong application was noticed only at its first request | The worker checks it at the start and logs `ready` or `NOT READY` | `test_the_worker_says_at_the_start_who_is_ready` |
| 52 | `bootstrap.py` | Two applications with the same name: the second silently replaced the first | Refused at the start | `test_two_applications_with_one_name` |
| 53 | `scripts/verify.py`, `.github/workflows/test.yml` | A stuck check could run for ever | Each check has a limit. It and everything it started are stopped, and the report says so | `test_a_stuck_check_is_stopped_with_everything_it_started` |

## What certification cannot prove

It tests an adapter from outside. It cannot see a crash between the data change and the receipt, or
stop an owner who cheats on purpose. The build number also comes from the adapter. Its owner must
run `tests/test_p3_conformance.py` as well.
