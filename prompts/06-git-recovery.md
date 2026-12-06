# Assignment prompt: recover Git tracking for the existing inventory agent

Continue from the completed Exercise 1 baseline audit.

The previous audit found that the current inventory-agent workspace has no .git metadata.

Our new assignment explicitly requires working in a Git branch and submitting a repository link.

Your next task is to safely recover or establish Git tracking for the EXISTING project.

1. Search for an existing Git repository or worktree associated with inventory-agent, including its parent folders and any locally configured remotes.
2. Determine whether the current files originated from an existing GitHub repository, a copied folder, or a ZIP archive.
3. If an existing matching Git repository is found, compare its contents with our current workspace and propose the safest way to preserve all current changes.
4. Do not overwrite, delete, discard, or reset any existing project files.
5. Do not create a duplicate GitHub repository if an appropriate existing one is available.
6. Do not run git init or push anything until you have established whether an existing repository can be recovered.
7. Check that secrets, .env files, .venv, and credentials cannot be committed.
8. Do not modify Supabase or execute live scenarios.
9. Do not repeat the 32 passing tests.

Save this prompt as prompts/06-git-recovery.md.

Report:

- Whether an existing Git repository was found.
- Whether a GitHub remote is available.
- Which files differ between the existing repository and the current workspace.
- The safest next action to establish the required feature branch.

Keep your report concise and actionable. Do not implement the extension tasks yet.
