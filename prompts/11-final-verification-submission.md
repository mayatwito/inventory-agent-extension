All five extension tasks have been implemented and committed. The latest result is 54 passed, 6 skipped, and 10 subtests passed.

We are now entering the FINAL VERIFICATION AND SUBMISSION phase.

Do not restart development, repeat completed audits, or rewrite working components.

Priority 1: Prepare the four pending migrations for safe deployment.

- Review the exact migration SQL in execution order.
- Check dependencies, permissions, data preservation, and compatibility with the previously submitted Inventory Agent notebook.
- Identify any destructive or backward-incompatible changes.
- Verify how the existing database state can be preserved and recovered.
- Ensure all RPCs remain narrowly scoped and SECURITY INVOKER.
- Do not apply migrations yet.
- Report one concise GO/NO-GO recommendation for deploying to the existing inventory-agent Supabase project versus using a separate extension project.

Priority 2: Prepare the shortest reliable live verification procedure.

After migration approval, we must demonstrate:

- A working Gradio browser interface.
- Persistent conversation after page reload.
- Human-only reset and clock controls.
- Correct daily sales and unmet-demand tracking.
- Reproducible supplier messages.
- Arrival-aware order planning.
- Safe order cancellation using the new agent tool.
- One real combined run using Tasks 2, 3, and 5, recorded in scenarios.md.

Prefer Google Colab for Gradio verification if the local Windows runtime cannot construct the interface. Use actual observations, not mocked success claims.

Priority 3: Final submission readiness.

Verify the regenerated standalone notebook, numbered prompts, migrations, tools, tests, README, scenarios.md, clean Git history, and GitHub publishing requirements.

Do not modify live Supabase data or publish the repository without explicit authorization.

Return a concise deployment safety assessment, the exact actions required for live verification, and any remaining blockers. Avoid further unnecessary development.
