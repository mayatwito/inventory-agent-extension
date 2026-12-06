# Assignment prompt: Extending the inventory agent

We are starting the new graded assignment "Extending the inventory agent."

IMPORTANT: Our previous Inventory Agent exercise was NOT fully completed or verified. Before implementing the new assignment, we must establish a reliable working baseline.

Work in the EXISTING inventory-agent repository and its existing Supabase project. Do not start from scratch.

FIRST: Perform a focused audit of Exercise 1.

1. Inspect the current repository, migrations, Python tools, LangGraph agent, generated Colab notebook, tests, and scenario reports.
2. Check Git status and preserve all existing work. Prepare a separate feature branch for the new assignment only if it can be done safely.
3. Run the existing local tests using Python 3.12 and report actual PASS, FAIL, and SKIPPED counts.
4. Verify that the last applied Supabase permission migration is reflected in the repository. Use read-only database checks only.
5. Examine whether the order creation, sending, scenario reset, clock advancement, and decision logging implementations are complete.
6. Check the PostgresSaver implementation and the existing conversation persistence tests.
7. Review the five original scenarios and identify which have actual live evidence versus only mocked or local test results.
8. Check that the notebook is self-contained, has a valid installation cell, contains no credentials, and can be regenerated with outputs cleared.
9. Identify differences between our implementation and the lecturer's reference code without replacing our existing architecture.

SECOND: Prepare a short, prioritized recovery plan.

For every outstanding problem, explain:

- What is broken or unverified.
- What evidence supports that conclusion.
- The smallest proposed correction.
- How we will verify the correction.

STRICT RULES:

- Do not delete or recreate the project.
- Do not modify Supabase data, schemas, migrations, permissions, or credentials.
- Do not reset scenarios or create orders.
- Do not install Docker, PostgreSQL, or other system infrastructure.
- Do not reveal API keys or database passwords.
- Do not implement the five extension tasks yet.
- Do not claim success for tests that were not actually executed.
- Keep the report concise and actionable.

Save this prompt in prompts/05-baseline-audit.md, as the new assignment requires each Codex prompt to be preserved.

Stop after providing the assessment and prioritized plan. Wait for the next instruction before applying fixes.
