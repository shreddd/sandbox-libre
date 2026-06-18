# Full Docker Stack

This deployment runs the full LibreChat application stack plus the sandbox broker and MCP bridge in containers.

## Services

- `api`
  - LibreChat server and frontend UI
- `mongodb`
  - primary app database
- `meilisearch`
  - chat and message search
- `vectordb`
  - pgvector backing store for RAG
- `rag_api`
  - LibreChat RAG service
- `sandbox-broker`
  - per-user per-session sandbox lifecycle API
- `librechat-mcp`
  - MCP bridge that LibreChat connects to
- `sandbox-template`
  - runtime image used to spawn ephemeral sandboxes

## Files

- Compose stack: `deploy/librechat/docker-compose.yml`
- Environment template: `deploy/librechat/.env.example`
- LibreChat config: `deploy/librechat/librechat.yaml`

## First run

1. Copy the environment file:

```bash
cd deploy/librechat
cp .env.example .env
```

2. Replace the placeholder secrets in `.env`.

3. Start the stack:

```bash
docker compose up --build -d
```

4. Open LibreChat:

```text
http://localhost:3080
```

## How the sandbox appears in LibreChat

- The `sandbox` MCP server is preconfigured in `librechat.yaml`.
- LibreChat sends the real user ID to the MCP bridge in `X-LibreChat-User-ID`.
- The MCP bridge creates or reuses an active sandbox alias per LibreChat MCP client.
- The broker returns an opaque internal `session_id`.

## Operational notes

- The broker uses the Docker socket to create ephemeral per-session sandbox containers.
- Sandbox workspaces are stored under `/tmp/librechat-sandboxes` on the host.
- The `sandbox-template` service exists so the runtime image is built and tagged locally; it is not meant to be kept running.

## Verify the stack

```bash
docker compose ps
docker compose logs --tail=50 api
docker compose logs --tail=50 librechat-mcp
docker compose logs --tail=50 sandbox-broker
```

## Expected LibreChat behavior

Inside the LibreChat UI:

1. Select a tool-capable endpoint and model.
2. Enable the `sandbox` MCP server.
3. Ask for a task that requires code execution.
4. The agent should call `ensure_sandbox` first, then `sandbox_exec` or `sandbox_python`.

## Cleanup

```bash
docker compose down
```
