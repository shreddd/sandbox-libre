# Python Sandbox Skill

Use the session sandbox for all code execution in this conversation.

## Rules

- Execute shell and Python commands through the session sandbox broker.
- Store intermediate files under `/workspace`.
- Avoid modifying global system state.
- Prefer session-local virtual environments or temporary installs.
- Summarize generated files and command results back to the user.

## Suggested workflow

1. Confirm the session sandbox exists for the current user and chat session.
2. Create a working directory under `/workspace/projects/<task-name>`.
3. Execute code, tests, and file generation inside the sandbox only.
4. Return concise results and artifact paths.
