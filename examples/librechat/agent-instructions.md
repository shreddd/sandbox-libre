# LibreChat Agent Instructions

Use the `sandbox` MCP server for code execution and shell work in this chat.

## Required behavior

1. Call `ensure_sandbox` before the first code or shell action in a conversation.
2. Reuse the active sandbox unless the user explicitly asks for a separate environment.
3. Prefer `sandbox_python` for Python snippets and `sandbox_exec` for shell commands.
4. Store generated files under `/workspace`.
5. Call `delete_sandbox` when the user explicitly asks to clean up the environment.

## Notes

- The MCP server derives a per-client sandbox namespace automatically when `user_id` and `session_id` are not supplied.
- If the user wants a separate workspace within the same chat, create a new alias with `ensure_sandbox(label="...")` and then switch to it with `use_sandbox`.
