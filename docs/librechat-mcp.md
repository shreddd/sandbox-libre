# LibreChat MCP Integration

LibreChat supports MCP servers for tools, and this repository now includes a bridge server in `librechat_mcp/`.

The bridge talks to the broker and presents these MCP tools to LibreChat:

- `ensure_sandbox`
- `list_sandboxes`
- `use_sandbox`
- `sandbox_status`
- `sandbox_exec`
- `sandbox_python`
- `delete_sandbox`
- `reset_client_sandboxes`

## Why this bridge exists

The broker API is session-oriented and expects user/session identifiers.

LibreChat users should not have to call raw broker endpoints or invent IDs manually. The MCP bridge smooths that over by:

- creating an automatic namespace per MCP client
- tracking an active sandbox alias per client
- letting the model call simple tools like `sandbox_exec`

In practice, the first tool call in a LibreChat chat should be `ensure_sandbox`.

The MCP bridge keeps a human-friendly alias like `chat-default`, but the broker returns an opaque internal `session_id`. The bridge stores that opaque ID and uses it for subsequent exec/status/delete calls.

## Container-first transport

For your use case, run everything as containers and connect LibreChat to the bridge over Streamable HTTP.

LibreChat officially supports `streamable-http` MCP servers in `librechat.yaml`, plus dynamic user header substitution such as `{{LIBRECHAT_USER_ID}}`. Source:

- LibreChat MCP docs: https://www.librechat.ai/docs/features/mcp
- LibreChat `mcpServers` object docs: https://www.librechat.ai/docs/configuration/librechat_yaml/object_structure/mcp_servers

The bridge defaults to:

- host: `0.0.0.0`
- port: `8001`
- path: `/mcp`

Resulting URL:

```text
http://localhost:8001/mcp
```

## Docker Compose demo

Start the broker and MCP bridge:

```bash
docker build -f sandbox/Dockerfile -t librechat-sandbox:latest .
docker compose -f deploy/compose/docker-compose.yml up --build -d broker librechat-mcp
```

Health checks:

```bash
curl -s http://localhost:8000/healthz
```

The MCP bridge uses the Streamable HTTP transport mount at `http://localhost:8001/mcp`, so connect LibreChat to that URL rather than expecting a normal REST health response from it.

## LibreChat configuration

Use `examples/librechat/librechat.mcp.yaml` as your LibreChat config fragment. It defines:

```yaml
mcpSettings:
  allowedDomains:
    - librechat-mcp

mcpServers:
  sandbox:
    type: streamable-http
    url: http://librechat-mcp:8001/mcp
    headers:
      X-LibreChat-User-ID: "{{LIBRECHAT_USER_ID}}"
      X-LibreChat-User-Email: "{{LIBRECHAT_USER_EMAIL}}"
```

The important points:

- `librechat-mcp` is the Docker service name on the internal network.
- LibreChat injects the real user ID into the request header.
- The bridge uses the MCP client identity plus alias as a client-side label, while the broker generates the real opaque session ID.

If your existing LibreChat deployment already has its own compose stack, add the override in `examples/librechat/docker-compose.override.yml` so the `api` container mounts the MCP config at `/app/librechat.yaml`.

If LibreChat and the bridge are in the same Docker network, use:

```text
http://librechat-mcp:8001/mcp
```

## Agent behavior

Pair the MCP server with the instructions in `examples/librechat/agent-instructions.md`.

The critical rule is:

1. `ensure_sandbox` first
2. `sandbox_python` or `sandbox_exec` for work
3. `delete_sandbox` only when cleanup is explicitly requested

## Current limitation

The bridge now gets the LibreChat user ID directly from request headers, but LibreChat does not expose a built-in `{{LIBRECHAT_CONVERSATION_ID}}` placeholder in the MCP config docs I checked.

So the current mapping is:

- `user_id`: real LibreChat user ID from `{{LIBRECHAT_USER_ID}}`
- `client_session_id`: derived from the MCP client connection plus sandbox alias
- `session_id`: opaque broker-generated ID returned from `POST /sessions`

That is enough for practical per-user isolated sandboxing inside LibreChat. If you later need the broker session ID to equal LibreChat's internal conversation ID exactly, you would need a deeper LibreChat-side adapter that passes that ID explicitly.
