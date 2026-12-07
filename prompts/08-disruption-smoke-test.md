# Assignment prompt: disruption scenario live smoke test

Continue in the existing inventory-agent repository on branch feature/inventory-extension.

Git setup is complete. Do not repeat Git recovery or baseline audit.

Before implementing the extension, we need to verify that the previous Inventory Agent actually works end-to-end.

Focus only on the original DISRUPTION scenario.

1. Inspect the existing notebook and scenario runner. Reuse the existing implementations.
2. Perform read-only checks of the current Supabase scenario, run ID, existing orders, order lines, and decision logs.
3. Verify that the latest permission migration is applied.
4. Prepare a safe, step-by-step Google Colab smoke test using the existing notebook and my Colab Secrets.
5. The live test must verify:
   - OpenAI model successfully invokes the actual LangGraph tools.
   - Supplier delay evidence is read and interpreted.
   - The correct supplier is selected using the tool results.
   - Exactly one simulated purchase order is created and sent.
   - The decision is logged.
   - Actual database state matches the agent's reported result.
   - The conversation is saved and can be resumed using the same thread ID after reopening the checkpoint connection.
6. Use a read-only before/after comparison, stable idempotency keys, and existing safety limits.
7. Do not automatically reset scenarios, generate duplicate orders, or bypass constraints.
8. Do not execute any database-mutating action during preparation. I will explicitly authorize the live simulated run after reviewing the preflight results.
9. Do not install Docker or PostgreSQL, expose credentials, or change existing database permissions.
10. Report actual observations only. Do not claim that mocked tests prove live functionality.

Save this prompt as prompts/08-disruption-smoke-test.md.

Return:

- Preflight status.
- Whether the existing notebook is ready to run.
- Exact Colab cells/actions I must execute.
- Expected observations and pass/fail checks.
- Any blocker requiring a minimal code fix.

Do not begin the five extension tasks yet.
