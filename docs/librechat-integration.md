# LibreChat Integration Notes

## Integration pattern

LibreChat should not talk directly to a shared executor if the goal is strong session isolation.

Use this flow instead:

1. LibreChat creates a chat session.
2. A startup hook, MCP server, or tool gateway calls the broker to provision a sandbox for that session.
3. Tool calls that need execution target the broker using the same LibreChat user ID and session ID.
4. The broker resolves the session to a dedicated sandbox and proxies the request.
5. When the session ends, the broker deletes the sandbox.

## Where Skills fit

LibreChat Skills are useful for task specialization, but they should not own lifecycle management.

Recommended split:

- Broker:
  - provisioning
  - TTL cleanup
  - routing
  - isolation policy
- Skills:
  - prompt conventions
  - tool selection
  - workflow guidance
  - domain-specific setup commands

## Example Skill usage

A Skill can assume the sandbox exists and steer the model to use it consistently.

Example behaviors:

- use the session sandbox for shell and Python execution
- write artifacts under `/workspace`
- keep installs local to the current session
- summarize generated outputs back to the user

See `examples/librechat/skills/python-sandbox/SKILL.md`.

## Production notes

- Add broker authentication before exposing this outside a trusted network.
- On Kubernetes, prefer NetworkPolicies plus a restricted Pod Security policy or equivalent.
- For stricter isolation, replace plain containers with gVisor, Kata, or Firecracker-backed workers.
- Add a controller or cron cleanup job for expired sessions that were not explicitly deleted.
