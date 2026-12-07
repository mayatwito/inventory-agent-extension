Approved, with the following strict conditions:

1. Create a NEW Supabase project named inventory-agent-extension, in the existing organization and region ap-northeast-1, only if the confirmed project cost is $0/month. Stop if any payment, upgrade, or additional charge is required.
2. Apply the six baseline migrations and four extension migrations IN ORDER, exclusively to the newly created project.
3. Verify the target project ID before every migration. Never apply any migration or reset to the original inventory-agent project.
4. Stop immediately on any migration failure, unexpected schema change, or permission issue. Do not bypass security checks.
5. Verify fixture counts, migration history, RLS, SECURITY INVOKER functions, and scoped permissions.
6. Preserve the original submitted notebook unchanged.
7. Configure the separate extension notebook for the new project without exposing credentials.
8. Report the actual database verification results and remaining live-test steps. Do not claim the application is fully working until the live Gradio and agent scenarios pass.

Proceed with the approved isolated setup and verification.
