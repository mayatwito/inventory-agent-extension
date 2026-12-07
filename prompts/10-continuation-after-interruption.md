# Codex continuation prompt

Continue exactly where you stopped after the usage limit interruption.

Do not restart the project, repeat the baseline audit, or discard any existing changes.

The baseline correction has already been committed. Task 1 (Gradio UI) was implemented but its tests were still running when the session stopped.

Please:

1. Inspect the current Git status and preserve all uncommitted changes.
2. Finish validating Task 1, including the Gradio interface tests.
3. Fix any failures and rerun the full test suite.
4. Regenerate and validate the standalone Colab notebook.
5. Commit Task 1 only after its checks pass.
6. Continue implementing Tasks 2, 3, 4, and 5 in the exact lecturer-required order.
7. After each task, run the tests, regenerate and validate the notebook, and create a separate Git commit.
8. Save all Codex prompts in the `prompts/` directory, continuing the numbering.
9. Prepare the required integrated scenario in `scenarios.md` and the final submission checklist.

Do not mutate the live Supabase database, reset scenarios, publish to GitHub, or expose credentials without explicit authorization.

Do not stop merely to provide another plan. Continue implementing, testing, and documenting the assignment.

Report actual PASS/FAIL/SKIP results and clearly distinguish local tests from live verification.
