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
