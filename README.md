# LibreChat Session Sandbox Stack

This repository scaffolds an ephemeral per-session sandbox system for LibreChat.

## What it does

- Creates one isolated sandbox per chat session instead of sharing a single executor.
- Supports Docker for local development and Kubernetes for clustered deployment.
- Exposes a broker API that LibreChat or a tool gateway can call to:
  - create a sandbox for a user session and return an opaque session ID
  - execute commands inside that sandbox
  - inspect sandbox status
  - destroy the sandbox when the session ends or expires
- Leaves room for LibreChat Skills to target specific workflows on top of the sandbox.

## Architecture

- `broker/`
  - Session-aware control plane.
  - Owns sandbox lifecycle and routing.
  - Uses either Docker or Kubernetes as the provider backend.
- `librechat_mcp/`
  - MCP bridge for LibreChat.
  - Exposes simple sandbox tools over stdio or Streamable HTTP.
- `sandbox/`
  - Runtime image that exposes a small execution API inside an isolated container/pod.
- `deploy/compose/`
  - Local Docker Compose setup.
- `deploy/k8s/`
  - Kubernetes manifests.
- `examples/librechat/skills/`
  - Example Skill prompt that assumes a session sandbox exists.
- `examples/librechat/`
  - Sample LibreChat MCP configuration and agent instructions.
- `deploy/librechat/`
  - Full Docker stack for LibreChat plus the sandbox broker and MCP bridge.

## Session flow

1. LibreChat starts or resumes a chat session.
2. A tool gateway calls `POST /sessions` on the broker with the LibreChat user ID and an optional client session label.
3. The broker creates a dedicated sandbox container or pod for that user session.
4. The broker returns an opaque `session_id`, and tool calls use `POST /users/{user_id}/sessions/{session_id}/exec`.
5. The broker forwards the command to the matching sandbox.
6. On session end or TTL expiry, the broker destroys the sandbox.

## Security model

This is a starting point, not a hardened multi-tenant platform.

- Each session gets a separate container or pod.
- Sandboxes run as a non-root user.
- Root filesystem is read-only except for explicit writable mounts.
- Network can be disabled or constrained at the runtime and cluster layers.
- TTL-based cleanup reduces orphaned execution environments.

You should still add:

- stronger auth between LibreChat, broker, and sandbox
- image signing and admission controls
- seccomp/AppArmor or gVisor/Kata isolation as needed
- storage quotas
- network policies
- audit logging

## Quick start

### Docker Compose

```bash
docker compose -f deploy/compose/docker-compose.yml up --build
```

Broker API:

- `POST /sessions`
- `GET /users/{user_id}/sessions/{session_id}`
- `POST /users/{user_id}/sessions/{session_id}/exec`
- `DELETE /users/{user_id}/sessions/{session_id}`

Example:

```bash
curl -s http://localhost:8000/sessions \
  -H 'content-type: application/json' \
  -d '{"user_id":"alice","client_session_id":"chat-123","ttl_seconds":1800}'
```

```bash
curl -s http://localhost:8000/users/alice/sessions/<opaque-session-id>/exec \
  -H 'content-type: application/json' \
  -d '{"command":["python","-c","print(2+2)"]}'
```

### Kubernetes

Apply the manifests in `deploy/k8s/`.

The broker uses the Kubernetes API to create one pod per session with labels and a TTL annotation.

## LibreChat integration

Typical integration options:

- Run the included MCP bridge and connect LibreChat to it.
- Have LibreChat tool calls hit the broker directly if you are building your own adapter.
- Use LibreChat Skills or agent instructions to steer the model toward sandbox-backed workflows.

See `docs/librechat-integration.md`.

## Full stack

If you want the whole LibreChat app in containers as well, use `deploy/librechat/`.

See `docs/full-stack-docker.md`.
