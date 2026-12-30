# Bug catalog

Every bug found in the harness gets one row here and a scripted check. The check command fails when a row
names a test that does not exist. The last column has the form `tests/<file>.py::<Class>.<test>`.

| # | Bug | Found | Test |
|---|---|---|---|
| 1 | A runner error (unknown check, bad command) left the task `taken` for good | Wave 1 review | tests/test_runner_guards.py::TestRunnerErrors.test_unknown_check_sends_task_to_a_person |
| 2 | An agent run had no time limit, so a hung run kept its task `taken` | Wave 1 review | tests/test_runner_guards.py::TestRunnerErrors.test_agent_run_over_the_time_limit_fails |
| 3 | An output path outside the run folder (absolute path) could pass a check | Wave 1 review | tests/test_runner_guards.py::TestOutputsStayInside.test_absolute_output_path_is_a_failed_run |
| 4 | A link out of the run folder could pass a check | Wave 1 review | tests/test_runner_guards.py::TestOutputsStayInside.test_link_out_of_the_run_folder_fails_the_check |
| 5 | The task entered review before its work was saved, so the checker could see no work | Wave 1 review | tests/test_runner_guards.py::TestCheckerNeedsSavedWork.test_review_without_saved_work_goes_to_a_person |
| 6 | The same-output count was not reset by new output, so progress could be set aside | Wave 1 review | tests/test_runner_guards.py::TestSameOutputInARow.test_progress_between_repeats_resets_the_count |
| 7 | A run ending after a person stopped the task overwrote the stop | Wave 1 review | tests/test_runner_guards.py::TestStateGuards.test_run_ending_after_a_stop_changes_nothing |
| 8 | Any caller could set a task to done | Wave 1 review | tests/test_runner_guards.py::TestStateGuards.test_only_the_runner_or_an_owner_on_needs_person_sets_done |
| 9 | A mistyped kind quietly skipped the checker | Wave 1 review | tests/test_runner_guards.py::TestTaskFields.test_mistyped_kind_is_refused |
| 10 | A check not on the agent's list could replace a stricter one | Wave 1 review | tests/test_runner_guards.py::TestTaskFields.test_check_outside_the_agents_list_is_refused |
| 11 | A file with one bad byte was skipped by the privacy and em dash lints | Wave 1 review | tests/test_selfcheck.py::TestOtherLints.test_bad_byte_does_not_hide_a_file |
| 12 | Private data committed and later deleted was not found in history | Wave 1 review | tests/test_selfcheck.py::TestOtherLints.test_deleted_private_data_in_history_is_found |
| 13 | A probe line that reads no table (`SELECT 1`) passed the migration lint | Wave 1 review | tests/test_selfcheck.py::TestOtherLints.test_probe_must_read_a_table |
| 14 | A name like `../../x` in the company table made paths leave the company folder | Wave 1 review | tests/test_company.py::TestCompanyTable.test_agent_name_that_leaves_the_folder_is_refused |
| 15 | The SQL lint flagged `UPDATE` and `LIMIT` on different statements as one | Wave 1 build | tests/test_selfcheck.py::TestOtherLints.test_repository_is_clean |
| 16 | An installed `bin/ach` looked for the company two folders too high | Wave 2 build | tests/test_install.py::TestInstall.test_install_into_a_new_folder_and_use_it |
| 17 | A block rule on all of `state/` also blocked the run's own folder | Wave 2 role review | tests/test_generator.py::TestBlockRules.test_run_folders_are_never_blocked |
| 18 | A run started with no block rules when its generated files were missing or out of date | Wave 2 review | tests/test_generator.py::TestRunFolderUsesGeneratedFiles.test_run_refused_when_generated_files_are_missing_or_stale |
| 19 | Agents could edit the scheduler file, company scripts and the harness code | Wave 2 review | tests/test_generator.py::TestBlockRules.test_scheduler_scripts_and_harness_cannot_be_edited |
| 20 | The Agent tool or a send tool could reach an agent through a service or a helper | Wave 2 review | tests/test_generator.py::TestHeaderAndTools.test_agent_tool_through_a_service_is_refused |
| 21 | A skill folder on disk with no index row was readable by every agent | Wave 2 review | tests/test_roles.py::TestHomesJoin.test_skill_on_disk_without_an_index_row_is_refused |
| 22 | A skill path with `..` made its block rule miss | Wave 2 review | tests/test_roles.py::TestHomesJoin.test_path_with_dot_parts_is_refused |
| 23 | One skill folder under two index ids had two homes | Wave 2 review | tests/test_roles.py::TestHomesJoin.test_one_folder_under_two_ids_is_refused |
| 24 | Empty review log fields passed, because the match crossed line ends | Wave 2 review | tests/test_roles.py::TestRoleFormat.test_empty_round_fields_are_refused |
| 25 | Part headings inside a code block passed the role format check | Wave 2 review | tests/test_roles.py::TestRoleFormat.test_headings_in_a_code_block_do_not_count |
| 26 | A changed line ending or a link in `generated/` passed the drift check | Wave 2 review | tests/test_generator.py::TestDrift.test_line_endings_and_links_count_as_drift |
| 27 | A line break in a description added a field to the agent file header | Wave 2 review | tests/test_generator.py::TestHeaderAndTools.test_line_break_in_a_description_is_refused |
| 28 | A job after a failing job with a similar name was skipped by the jobs check, and an unbalanced quote crashed it | Wave 2 review | tests/test_roles.py::TestHomesJoin.test_job_list_problems_are_all_reported |
| 29 | A refused install left a half-copied `harness/` behind | Wave 2 review | tests/test_install.py::TestInstall.test_link_inside_the_folder_is_refused |
| 30 | Other leads' fact files were readable | Wave 2 review | tests/test_generator.py::TestBlockRules.test_other_leads_facts_blocked |
| 31 | A fact with no note file passed the homes check | Wave 2 review | tests/test_roles.py::TestHomesJoin.test_fact_without_a_note_is_refused |
| 32 | A tool list entry like `Read, Agent` or `Agent(x)` slipped the Agent tool past the check | Wave 2 review, pass 2 | tests/test_generator.py::TestBlockRules.test_tool_list_tricks_are_refused |
| 33 | A skill description with a line break or `\|` added text to the agent file outside the skill table | Wave 2 review, pass 2 | tests/test_roles.py::TestHomesJoin.test_desc_that_breaks_the_skill_table_is_refused |
| 34 | A fact note path with `.` parts made its block rule miss | Wave 2 review, pass 2 | tests/test_roles.py::TestHomesJoin.test_unplain_note_path_is_refused |
| 35 | A link in the skills folder reached a skill with no block rule | Wave 2 review, pass 2 | tests/test_roles.py::TestHomesJoin.test_link_in_the_skills_folder_is_refused |
| 36 | A helper named like an agent overwrote that agent's file in the run folder | Wave 2 review, pass 2 | tests/test_generator.py::TestBlockRules.test_helper_named_like_an_agent_is_refused |
| 37 | Three copies of `## Round 1` counted as three review rounds | Wave 2 review, pass 2 | tests/test_roles.py::TestRoleFormat.test_round_numbers_must_run_in_order |
| 38 | One bad crash log line stopped the failed-jobs run and replayed earlier lines | Wave 3 review | tests/test_job_failures.py::TestOtherOwners.test_one_bad_line_never_stops_or_replays_the_others |
| 39 | Failed runs filed their new tasks again on every retry; runs could file hand-offs, checker or job-failure tasks | Wave 3 review | tests/test_leads.py::TestNewTasksFromResults.test_failed_runs_file_nothing_and_project_checker_and_twin_tasks_are_refused |
| 40 | `dev-task` passed on a repo inside the run folder, or on fake or identical screenshots | Wave 3 review | tests/test_proofs.py::TestProofsFiveToSeven.test_dev_task_refuses_a_repo_in_the_run_folder_fake_or_same_screenshots |
| 41 | A chat task with no goal text crashed the router | Wave 3 review | tests/test_flow_add_ways.py::TestAddWays.test_chat_with_no_goal_or_the_job_failure_kind_is_refused_with_a_record |
| 42 | A hand-off check that raised stopped every run in the tick | Wave 3 review | tests/test_handoff.py::TestHandoff.test_a_raising_check_goes_to_a_person_and_other_runs_still_start |
| 43 | "no tests passed" in a project status file closed a hand-off | Wave 3 review | tests/test_proofs.py::TestProofsFiveToSeven.test_handoff_done_refuses_negated_lines |
| 44 | A hand-off task took any check or kind, and could stay open for good | Wave 3 build | tests/test_handoff.py::TestHandoff.test_hand_off_takes_no_other_check_or_kind |
| 45 | Tasks filed by runs could chain with no depth limit | Wave 3 review, pass 2 | tests/test_leads.py::TestNewTasksFromResults.test_tasks_filed_by_runs_stop_three_deep |
| 46 | An interrupted run-now left its task `taken` | Wave 3 review | tests/test_leads.py::TestNewTasksFromResults.test_run_now_interrupted_never_leaves_the_task_taken |
| 47 | A rotated crash log that already grew past the saved offset was read from the middle of a line | Wave 3 review, pass 2 | tests/test_job_failures.py::TestOneOpenTaskPerJob.test_rotated_log_that_already_grew_past_the_offset_is_read_from_the_start |
| 48 | Draft text could pose as the lines around it in the chat post (fake hash, fake reply line) | Wave 4 build | tests/test_approvals.py::TestFilingAndPost.test_draft_and_label_text_cannot_pose_as_post_lines |
| 49 | Control, bidi and line-separator characters in a draft could hide or rewrite what the owner saw; CRLF drafts were approved and then refused | Wave 4 review | tests/test_approvals.py::TestFilingAndPost.test_hidden_characters_and_crlf_are_refused |
| 50 | An interrupted perform left the request `performing`, off every list, with no way to settle it | Wave 4 review | tests/test_approvals.py::TestAnswers.test_interrupted_perform_is_never_repeated_and_an_owner_resolves_it |
| 51 | The same draft could be filed as several requests, so one email could go out several times | Wave 4 review | tests/test_approvals.py::TestFilingAndPost.test_the_same_draft_is_filed_once |
| 52 | A non-ASCII look-alike address or a body padded with blank lines could hide the real recipient or text | Wave 4 review | tests/test_approvals.py::TestFilingAndPost.test_unicode_address_and_padded_body_are_refused |
| 53 | A failed chat post left the request unknown to the owner | Wave 4 review | tests/test_approvals.py::TestFilingAndPost.test_failed_chat_post_keeps_the_request_and_says_so_on_the_task |
| 54 | Odd kind spellings (`Money-Out`, trailing space) could slip around the tier 3 list | Wave 4 build | tests/test_approvals.py::TestFilingAndPost.test_odd_kind_spellings_are_refused |
| 55 | A send that failed after it may have gone out was marked refused, so the same draft could be filed and sent again | Wave 4 review, pass 2 | tests/test_approvals.py::TestAnswers.test_a_failure_inside_the_program_is_outcome_unknown_not_refused |
| 56 | A post too long for a chat tool to show in full (many recipients, long lines, space padding) could be approved unseen | Wave 4 review, pass 2 | tests/test_approvals.py::TestFilingAndPost.test_oversized_posts_and_space_padding_are_refused |
| 57 | The push gate passed a tree taken after the checker ran, not the tree the maker made and the checker saw | Wave 4 review, pass 2 | tests/test_approvals.py::TestPushGate.test_a_repository_changed_during_the_review_is_refused |
| 58 | A kind blocked after a request was filed was still performed on approval | Wave 4 review, pass 2 | tests/test_approvals.py::TestAnswers.test_a_kind_blocked_after_the_request_is_not_performed |
| 59 | Linked drafts were followed, and a draft name with a NUL byte stopped every other request of the run | Wave 4 review | tests/test_approvals.py::TestFilingAndPost.test_linked_drafts_and_bad_names_are_refused_one_by_one |
| 60 | Bytecode Python wrote next to a vendored file failed the sources check as an unlisted vendored file | Wave 5 build | tests/test_selfcheck.py::TestCatalogs.test_vendored_bytecode_is_not_a_vendored_file |
| 61 | `ach notes list` worked inside a run and printed conduct notes; a deleted conduct note went to the archive every agent can read | Wave 5 review | tests/test_memory.py::TestCollectAndPull.test_conduct_notes_are_listed_and_archived_away_from_agents |
| 62 | The checker's saved prompt, with the maker's conduct notes, sat in a run folder the maker's runs could read | Wave 5 review | tests/test_memory.py::TestCollectAndPull.test_conduct_notes_reach_the_checker_never_the_maker |
| 63 | Failed-call text from one agent reached every agent's warning with terminal codes and line breaks | Wave 5 review | tests/test_tool_failures.py::TestLedger.test_recorded_text_loses_control_characters_and_is_quoted_as_a_record |
| 64 | Weekly promote moved a single note (or one review's reasons) into the shared notes; only the prompt asked for a repeat | Wave 5 review | tests/test_memory.py::TestPromote.test_a_single_note_or_one_runs_notes_never_move |
| 65 | A lesson the skill already held still used one of the 3 skills of the night | Wave 5 review | tests/test_skill_loop.py::TestNightlyLimits.test_a_skipped_lesson_uses_no_slot |
| 66 | A notes file that was not text threw away the checker's verdict; one review could fill the short notes | Wave 5 review | tests/test_memory.py::TestCollectAndPull.test_one_review_adds_at_most_three_short_notes_and_a_bad_notes_file_keeps_the_verdict |
| 67 | Two draft runs could both pass the "draft exists" test and the second overwrote the first | Wave 5 review | tests/test_skill_loop.py::TestNightlyLimits.test_a_draft_that_appears_meanwhile_is_never_overwritten |
| 68 | A model call with no init event counted as a call with no tools | Wave 5 review | tests/test_model.py::TestClaudeModel.test_a_call_with_no_init_event_is_refused |
| 69 | One failed Read warned on every later Read; a ledger entry with an odd count made the hook fail | Wave 5 review | tests/test_tool_failures.py::TestLedger.test_odd_ledger_values_never_fail_the_hook |
| 70 | Old failed-call entries were deleted instead of moved to the archive | Wave 5 review | tests/test_tool_failures.py::TestLedger.test_archive_takes_old_entries_out |
| 71 | Weekly promote could copy an agent's own run notes into its conduct notes, which reach the checker | Wave 5 review 2 | tests/test_memory.py::TestPromote.test_conduct_takes_only_the_checkers_notes_never_the_agents_own |
| 72 | A rerun of the night worded the same signal as a second lesson and undid an owner's restore | Wave 5 review 2 | tests/test_skill_loop.py::TestOwnerCorrection.test_a_rerun_never_rewords_a_lesson_or_undoes_a_restore |
| 73 | One bad byte in a notes file broke listing, promote and every later note for that agent | Wave 5 review 2 | tests/test_memory.py::TestCollectAndPull.test_one_review_adds_at_most_three_short_notes_and_a_bad_notes_file_keeps_the_verdict |
| 74 | An owner correction past the 3-skill limit was refused and never applied | Wave 5 review 2 | tests/test_skill_loop.py::TestNightlyLimits.test_named_owner_corrections_always_go_in_even_past_three_skills |
| 75 | Two Writes to different files with the same long content shared one failed-call signature | Wave 5 review 2 | tests/test_tool_failures.py::TestLedger.test_same_shaped_calls_share_one_entry |
| 76 | A huge `--days` value ended in a traceback | Wave 5 review 2 | tests/test_tool_failures.py::TestLedger.test_a_day_count_too_big_is_a_plain_refusal |
| 77 | A refused Read of a skill file counted as a use of the skill | Wave 5 review 2 | tests/test_tool_failures.py::TestLedger.test_a_refused_read_of_a_skill_is_not_a_use |
| 78 | The archive removed failed-call entries before saving them | Wave 5 review 2 | tests/test_tool_failures.py::TestLedger.test_archive_that_cannot_save_leaves_the_ledger_whole |
| 79 | A perform that proved nothing was sent threw away the owner's approval | Owner answer | tests/test_approvals.py::TestAnswers.test_a_program_that_proves_nothing_left_keeps_the_approval_for_an_owner_retry |
| 80 | An owner could not stop a task while a run held it | Owner answer | tests/test_leads.py::TestOwnerStop.test_owner_stops_a_sleeping_run |
| 81 | A record written in the same second as the last report showed in two reports (record times are whole seconds) | Wave 6 build | tests/test_report.py::TestPostingAndFailures.test_records_written_in_the_same_second_as_a_report_are_in_exactly_one |
| 82 | The facts file could be written through a planted link or over the company table, and a run could read files its limits hide | Wave 6 review | tests/test_facts.py::TestFacts.test_the_facts_file_never_lands_on_a_company_file |
| 83 | Inside a run, `ach facts extract` read and wrote outside the run's folder | Wave 6 review | tests/test_facts.py::TestFacts.test_inside_a_run_only_the_runs_own_folder_is_used |
| 84 | A report whose post failed (or `--no-post`) still moved the window, so its failed jobs and runs were never delivered | Wave 6 review | tests/test_report.py::TestPostingAndFailures.test_a_failed_post_or_no_post_keeps_the_window |
| 85 | A task title or reason could add headings and numbered lines to the owners' report, and one long line pushed the other parts out of the chat post | Wave 6 review | tests/test_report.py::TestPostingAndFailures.test_titles_and_reasons_cannot_make_headings_or_numbered_lines |
| 86 | A due date of 9999-12-31 stopped the whole daily plan | Wave 6 review | tests/test_plan.py::TestPriorities.test_a_due_value_that_is_not_a_date_is_listed_never_guessed |
| 87 | The 4000-character cut dropped the last parts of the chat post, failed checks included | Wave 6 review | tests/test_report.py::TestPostingAndFailures.test_a_long_report_is_cut_for_chat_and_names_the_file |
| 88 | A failed generator write after accept left the role file changed and the proposal stuck | Wave 6 review | tests/test_role_feedback.py::TestDecide.test_accept_is_all_or_nothing |
| 89 | The weekly run proposed a change of a line that already had one waiting | Wave 6 review | tests/test_role_feedback.py::TestDecide.test_a_second_run_never_proposes_the_same_line_twice |
| 90 | The plan's priority change reset a stuck run's clock, so the report missed it | Wave 6 review | tests/test_plan.py::TestPriorities.test_a_priority_change_keeps_a_stuck_runs_clock |
| 91 | A skill link pointed somewhere else was not shown as a change | Wave 6 review | tests/test_report.py::TestPostingAndFailures.test_snapshot_lists_links_without_following_them |
| 92 | A proposals file that was not a list was read as empty and wiped at the next save | Wave 6 review | tests/test_role_feedback.py::TestDecide.test_a_proposals_file_that_is_not_a_list_is_never_wiped |
| 93 | A hard link at the facts file name carried the write to a company file | Wave 6 review 2 | tests/test_facts.py::TestFacts.test_a_hard_link_never_carries_the_write_or_the_read_to_a_company_file |
| 94 | Accepting a role change turned other line breaks (U+2028, a lone CR) in the file into new lines | Wave 6 review 2 | tests/test_role_feedback.py::TestDecide.test_accept_leaves_every_other_line_byte_for_byte |
| 95 | A record whose text held U+2028 or U+0085 was split in two by every reader and lost | Wave 6 review 2 | tests/test_report.py::TestPostingAndFailures.test_a_record_holding_a_line_separator_is_not_lost |
| 96 | A first report that read no record did not anchor the next report's window | Wave 6 review 2 | tests/test_report.py::TestPostingAndFailures.test_a_first_report_that_read_nothing_still_anchors_the_next |
| 97 | A task title could carry a chat mention or link into the owners' post | Wave 6 review 2 | tests/test_report.py::TestPostingAndFailures.test_chat_mentions_and_links_are_made_harmless |
| 98 | A change an owner dropped was proposed again the next week | Wave 6 review 2 | tests/test_role_feedback.py::TestDecide.test_a_dropped_change_is_not_proposed_again |
| 99 | A missing role file or a hand-edited proposal ended `ach roles` in a traceback | Wave 6 review 2 | tests/test_role_feedback.py::TestDecide.test_bad_files_give_a_plain_refusal |
| 100 | A run an owner stopped counted as the agent's failed run | Wave 6 review 2 | tests/test_role_feedback.py::TestCount.test_a_run_an_owner_stopped_is_not_the_agents_failure |
| 101 | `ACH_RUN_ID=..` made the facts step's run folder a parent folder | Wave 6 review 2 | tests/test_facts.py::TestFacts.test_inside_a_run_only_the_runs_own_folder_is_used |
| 102 | An integration block could add any tool (Agent, a wildcard, a send tool) to every agent, checker included | Wave 7 review | tests/test_integrations.py::TestOffAndOn.test_a_bad_file_stops_the_run_and_the_company_check |
| 103 | The go-live guide said the push hook judged every pushed commit; it judges the tip of each ref | Wave 7 review | tests/test_approvals.py::TestPushGate.test_the_pre_push_hook_judges_the_pushed_commits |
| 104 | An up-to-date push (empty hook input) was refused | Wave 7 review | tests/test_approvals.py::TestPushGate.test_the_pre_push_hook_judges_the_pushed_commits |
| 105 | An integration server named like a company service passed the company check and failed every run | Wave 7 review | tests/test_integrations.py::TestOffAndOn.test_a_bad_file_stops_the_run_and_the_company_check |
| 106 | A failed record write part way through the router ledger copied lines twice on the next run | Wave 7 review | tests/test_integrations.py::TestRouterLedger.test_a_failed_write_never_copies_a_line_twice |
| 107 | A router place file that was valid JSON but not an object stopped every later copy | Wave 7 review | tests/test_integrations.py::TestRouterLedger.test_a_broken_place_file_or_a_replaced_ledger_starts_from_the_top |
| 108 | One far-future or zone-less ledger line held back or lost the lines after it | Wave 7 review | tests/test_integrations.py::TestRouterLedger.test_odd_lines_never_hold_back_or_lose_the_rest |
| 109 | A linked router ledger was followed, and a replaced bigger ledger was read from the middle | Wave 7 review | tests/test_integrations.py::TestRouterLedger.test_a_linked_ledger_is_refused |
| 110 | An update deleted files at the top of the installed copy that the manifest did not name | Wave 7 review | tests/test_update.py::TestUpdate.test_a_local_edit_stops_the_update_with_a_list |
| 111 | A plain file named `harness.old` or `harness.new`, or a disk error, ended `ach-update` in a traceback | Wave 7 review | tests/test_update.py::TestUpdate.test_links_and_missing_installs_are_refused |
| 112 | An integration block could set `ACH_` markers other than the four run markers, and odd values (`tools = false`, `agents = []`) passed silently | Wave 7 review | tests/test_integrations.py::TestOffAndOn.test_a_bad_file_stops_the_run_and_the_company_check |
| 113 | A replaced router ledger bigger than the saved place had no test for its first-line check | Wave 7 review 2 | tests/test_integrations.py::TestRouterLedger.test_a_replaced_bigger_ledger_is_read_from_its_top |
| 114 | A switched-off `code_tools` block failed the company check in a company with no developer | Wave 7 review 2 | tests/test_integrations.py::TestRouterLedger.test_a_default_agent_the_company_lacks_is_not_an_error |
| 115 | A `saved_usd` of NaN or infinity went into records and the report | Wave 7 review 2 | tests/test_integrations.py::TestRouterLedger.test_a_dollar_amount_that_is_not_a_number_is_dropped |
| 116 | A link planted at the router place file made the runner write outside the company folder | Wave 7 review 2 | tests/test_integrations.py::TestRouterLedger.test_a_linked_place_file_is_refused |
| 117 | A block with no `agents` key gave its tools and prompt lines to the checker | Wave 7 review 2 | tests/test_integrations.py::TestRouterLedger.test_the_checker_gets_a_block_only_when_named |
| 118 | An update deleted an owner's own `harness.old/` folder, and a tool cache stopped an update | Wave 7 review 2 | tests/test_update.py::TestUpdate.test_an_owners_own_harness_old_folder_is_never_deleted |
| 119 | A run could not type `ach` (for example `ach facts extract`): the harness was not on its PATH and no company folder was set | Wave 8 role review | tests/test_integrations.py::TestAchReach.test_a_run_finds_only_the_run_ach_and_no_outside_secrets |
| 120 | An example role file could change after its dry run and still look reviewed | Wave 8 dry runs | tests/test_roles.py::TestRoleFormat.test_an_edited_role_file_needs_a_new_dry_run |
| 121 | The example stock-sync job wrote to the live store with `autofix = "on"`, against the ops role rule | Wave 8 role review | tests/test_job_failures.py::TestOneOpenTaskPerJob.test_job_failing_many_nights_keeps_one_open_task |
| 122 | With `ach` on a run's PATH, a run could type `ach runner tick`, `ach gate`, `ach chat route`, `ach report daily` or `ach task list` (the command line defaults to the first owner), and `ach-install` was on that PATH too | Wave 8 own review and final review | tests/test_integrations.py::TestAchReach.test_inside_a_run_only_the_run_commands_work |
| 123 | A run inherited the runner's whole environment, so the scheduler's sender and API keys were one `printenv` away | Wave 8 final review | tests/test_integrations.py::TestAchReach.test_a_run_finds_only_the_run_ach_and_no_outside_secrets |
| 124 | A process an agent started (for example a loop waiting to answer its own approval request) outlived its run after a normal exit | Wave 8 final review | tests/test_runner_guards.py::TestRunnerErrors.test_nothing_the_agent_started_outlives_its_run |
| 125 | The run `ach` let argparse abbreviations through (`facts extract x --comp /elsewhere` pointed the facts step at a fake company), and the developer's own `ach sitecheck` was refused inside a run | Wave 8 review 2 | tests/test_integrations.py::TestAchReach.test_inside_a_run_only_the_run_commands_work |
| 126 | An approval request of a task that needs review could be approved and sent while the task was still in review, and stayed open after the checker rejected the round, so rejected text reached the outbox | Independent final review | tests/test_approvals.py::TestApprovalWaitsForTheChecker.test_a_checker_reject_withdraws_the_request_and_nothing_is_sent |
| 127 | The approve command did not wait for the checker: an owner could approve a request whose round the checker had not judged yet | Independent final review | tests/test_approvals.py::TestApprovalWaitsForTheChecker.test_a_request_waits_for_the_checker_and_cannot_be_approved_or_performed |
| 128 | A draft that was not one of the run's outputs could be filed, so the checker's prompt never named the text that would be sent | Independent final review | tests/test_approvals.py::TestFilingAndPost.test_a_draft_that_is_not_an_output_is_refused |
| 129 | The checker's prompt did not say which output would be sent, and the approved hash was not tied to the bytes the checker passed | Independent final review | tests/test_approvals.py::TestApprovalWaitsForTheChecker.test_a_draft_changed_before_the_checker_pass_is_withdrawn |
| 130 | Go-live check 6 told the owner to run perform after approving (approving already performs) and read the refusal as the proof that the email went out once | Independent final review | tests/test_golive_doc.py::TestGoLiveGuide.test_the_approval_check_proves_each_claim_on_its_own |
| 131 | The README had no way to try the harness without a model call, and nothing kept its commands working | Independent final review | tests/test_quick_start.py::TestQuickStart.test_the_quick_start_commands_work_as_written |
| 132 | The first check a new owner runs failed on a rules file above the runs folder with no way out named | Independent final review | tests/test_company.py::TestHomesAndJobs.test_a_runs_folder_problem_names_the_exact_line_that_fixes_it |
| 133 | A new company folder had no `.gitignore` for `state/`, so the board, records and drafts could be committed | Independent final review | tests/test_install.py::TestInstall.test_install_into_a_new_folder_and_use_it |
| 134 | New skill drafts and the notes archive were built but no jobs file ran them, and the blank jobs file had only the runner job | Independent final review | tests/test_company.py::TestHomesAndJobs.test_the_blank_and_example_jobs_files_hold_every_harness_job |
| 135 | A lead could add a message to a task of another lead's agent, and the agent read it in its next prompt | Independent final review | tests/test_leads.py::TestReach.test_lead_cannot_message_another_departments_task |
| 136 | A time limit per run was on by default (3600 s) although the first build has none | Independent final review | tests/test_runner_guards.py::TestRunnerErrors.test_no_time_limit_unless_the_table_sets_one |
| 137 | The generated deny list named `state/` paths one by one, so a new folder there was open and an agent could edit the crash log (fake failed-job tasks) | Independent final review | tests/test_generator.py::TestBlockRules.test_all_of_state_is_closed_so_a_new_state_folder_is_closed_too |
| 138 | Public files pointed at files a clone does not have (the build loop's local question list and its numbers, answer rounds, requirement sections) | Independent final review | tests/test_selfcheck.py::TestOtherLints.test_a_pointer_to_a_file_or_question_a_clone_lacks_is_found |
