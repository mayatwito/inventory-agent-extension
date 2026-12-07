We have a confirmed NO-GO for deploying the extension migrations to the original inventory-agent Supabase project.

Proceed with the safest and fastest path to completing the NEW graded assignment.

1. Preserve the original Supabase project and the previously submitted Colab notebook unchanged.
2. Fix the seeded supplier-message migration so message IDs, run associations, and evidence history remain correct across repeated scenario runs. Add a regression test that proves this.
3. Prepare a separate inventory-agent-extension Supabase environment. Reuse the existing six baseline migrations and the four extension migrations in the correct order, with the necessary simulation fixtures.
4. Check which isolated deployment option is actually available and whether it costs money. Do not create a project or branch without my approval.
5. Prepare a separately named extension notebook so the original submitted notebook is not overwritten or linked accidentally.
6. Ensure the Gradio app can run in Colab with the extension database and that its source code and dependencies are available in that environment.
7. Correct the submission package so it includes scenarios.md and all numbered prompts.
8. Run local regression tests, regenerate and validate the notebook, and commit these preparation fixes.

After this, give me ONE concise approval request containing:

- The exact isolated Supabase target to create or use.
- Any cost.
- The migration sequence.
- The safety checks.
- The planned live test.

Do not modify the original Supabase project, reset its scenarios, or publish anything.

Do not repeat previous audits or rebuild the five completed tasks. Focus on resolving the blockers and reaching a verified, working submission.
