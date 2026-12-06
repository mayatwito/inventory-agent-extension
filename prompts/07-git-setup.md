# Assignment prompt: establish Git tracking and the feature branch

Continue from the completed Git recovery audit.

No existing inventory-agent Git repository or matching GitHub remote was found. We will now establish Git tracking for the EXISTING workspace.

Do not recreate, replace, or rebuild the project.

Please:

1. Create a comprehensive .gitignore BEFORE initializing Git or staging files. Exclude .venv, .env files, credentials, caches, local settings, generated ZIP archives, and other sensitive or temporary files.
2. Scan all files that would be committed, including notebook cells, migration SQL, logs, and documentation, for actual API keys, passwords, access tokens, and credential-bearing database URIs. Do not print secret values.
3. Initialize Git locally in the existing inventory-agent folder.
4. Create a main branch and make an initial baseline commit containing the existing project source, migrations, tests, cleared notebook, README, and numbered prompts.
5. Create and switch to a new feature branch named feature/inventory-extension for the new assignment.
6. Verify the Git status, commit history, active branch, and tracked files.
7. Save this prompt as prompts/07-git-setup.md and ensure it is tracked.
8. Explain how to create and connect a new GitHub repository, but do not publish or push anything until the credential scan passes and I explicitly approve publication.

Do not modify production Supabase data, database permissions, or migrations.

Do not start implementing the extension tasks yet.

Report the exact Git commands performed, the branch created, and the final verification results.

Focus on completing this setup safely and efficiently.
