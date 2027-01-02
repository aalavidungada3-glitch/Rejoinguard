# PRD scenarios and their tests

41 of the 42 Phase 1 scenarios are covered. 31 is covered in part.
Scenarios 18 and 19 belong to Phase 2.

| Scenario | Test |
|---|---|
| 1 Valid operation commits | `test_offline_sale_commits_exactly_once` |
| 2 Invalid signature | `test_refused_envelopes_store_nothing` |
| 3 Previous hash mismatch | `test_gap_fork_replay` |
| 4, 5 Early arrival, then the missing one | `test_early_arrivals_wait_then_join_in_order` |
| 6 Missing operation is invalid | `test_invalid_missing_operation_keeps_the_next_buffered` |
| 7 to 10, 12 to 14 Stock decisions | `test_prd_scenarios` |
| 11 Prerequisite rejected | `test_rejected_prerequisite_rejects_the_whole_chain` |
| 15 Item queue is full | `test_full_queue_defers_without_losing_place` |
| 16 Flood from one client | `test_flood_from_one_client_does_not_stop_another`, `test_one_login_cannot_keep_every_connection_busy`, `tests/test_p1_limits.py`. With the complete system: `eval/load.py`, results in `eval/load.md` |
| 17 Dependency cycle | `test_cycle_between_two_devices` |
| 20 Quarantine expires | `test_expired_quarantine_closes_and_unblocks` |
| 21 Exact retry | `test_admit_then_exact_retry` |
| 22 Same ID, other content | `test_changed_retry_conflicts` |
| 23 Crash after the application commits | `test_failure_during_commit_applies_once` |
| 24 Same sequence at the same time | `test_same_operation_sent_eight_times_at_once` |
| 25 Two devices, one booking | `test_two_offline_devices_book_the_same_room` |
| 26 Unsafe order waits | `test_unsafe_order_waits` |
| 27 Data changed by another program | `test_outside_change_causes_a_fresh_decision` |
| 28 Two devices, one item | `test_two_devices_get_different_queue_places` |
| 29 Dependent arrives first | `test_prerequisite_from_another_device_arrives_later` |
| 30 Retry after the key is revoked | `test_revoked_key_but_old_retry_still_works` |
| 31 No possible outcome | **Part:** no result means QUARANTINE (`test_fail_beats_unknown_beats_pass`) |
| 32 Old version requested | `test_client_precondition` |
| 33 Sale passes a held receipt | `test_safe_sale_passes_a_held_receipt` |
| 34 Prerequisite never arrives | `test_waiting_operation_blocks_nobody_and_expires` |
| 35 Work signed again after an epoch change | `test_reissued_work_keeps_its_dependencies` |
| 36 Hold limit | `test_hold_clock_runs_only_while_blocking` |
| 37, 38 Permission and limit | `test_denied_operation_does_not_block_the_device` |
| 39 Device quota (V3.8 rule) | `test_quota_on_one_item_does_not_stall_the_device` |
| 40 Policy and application disagree | `test_disagreement_stops_trust_in_later_decisions` |
| 41 Preconditions and bypass | `test_precondition_waits_for_earlier_operations`, `test_core_refuses_even_if_the_policy_says_safe` |
| 42 Key revoked while buffered | `test_key_revoked_at_promotion` |
| 43 Other tenants look like missing data | `test_other_tenants_and_missing_ids_look_the_same` |
| 44 Reviewer evidence | `tests/test_p2_quarantine.py`, `test_reviewer_endpoints` |

## Added for the cybersecurity version

| Scenario | Test |
|---|---|
| Valid request passes a held one from another laptop | `test_valid_request_passes_a_held_one` |
| Request that needs more places waits for the approval | `test_a_request_that_needs_the_raise_waits` |
| Early requests end like strict order | `test_same_final_result_as_strict_order` |
| One-time code on two laptops | `test_two_laptops_use_the_same_code` |
| Stolen laptop stays within its permission | `test_permissions_limit_a_stolen_laptop` |
| Unfinished work of a stolen laptop | `test_unfinished_work_waits_for_a_reviewer` |
| Key revoked between decision and commit | `test_revoked_between_decision_and_commit` |
| Fourth request of a day waits for a reviewer, and blocks nobody else | `test_the_fourth_waits_outside_the_queue` |
| Requests sent at the same moment cannot pass the daily limit | `test_requests_and_worker_at_the_same_moment` |
| Waiting for a day does not make requests free | `test_waiting_for_a_day_does_not_make_requests_free` |
| Request with a high risk score waits, and blocks no other device | `test_a_high_score_waits_outside_the_queue` |
| A missing, changed or broken risk model changes nothing | `test_broken_model_changes_nothing`, `test_a_missing_or_changed_model_turns_the_check_off` |
| Holds before the queue end like strict order | `test_same_result_as_strict_order_with_holds` |
| Key revoked while a commit has no answer | `test_commit_without_an_answer_when_the_key_is_revoked` |

**PRD, Section 12.1:** the formula for the worst case ignores prerequisites, but Scenario 14 expects them to
count. The code follows Scenario 14. Correct the formula in the PRD, not the scenario.
