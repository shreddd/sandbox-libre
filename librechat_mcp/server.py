import asyncio
import contextlib
import hashlib
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Optional

import httpx
from mcp.server.fastmcp import Context, FastMCP
from starlette.applications import Starlette
from starlette.routing import Mount
import uvicorn


BROKER_BASE_URL = os.getenv("BROKER_BASE_URL", "http://localhost:8000")
DEFAULT_TTL_SECONDS = int(os.getenv("MCP_SANDBOX_DEFAULT_TTL", "1800"))
DEFAULT_TIMEOUT_SECONDS = int(os.getenv("MCP_SANDBOX_DEFAULT_TIMEOUT", "20"))
DEFAULT_LABEL = os.getenv("MCP_SANDBOX_DEFAULT_LABEL", "default")
USER_NAMESPACE = os.getenv("MCP_SANDBOX_USER_NAMESPACE", "librechat")
TRANSPORT_HOST = os.getenv("MCP_SERVER_HOST", "0.0.0.0")
TRANSPORT_PORT = int(os.getenv("MCP_SERVER_PORT", "8001"))
TRANSPORT_PATH = os.getenv("MCP_SERVER_PATH", "/mcp")

mcp = FastMCP(
    "LibreChat Sandbox",
    instructions=(
        "Use ensure_sandbox before executing commands. Reuse the active sandbox for the "
        "current MCP client unless the user asks for a separate workspace."
    ),
    json_response=True,
    streamable_http_path=TRANSPORT_PATH,
)


@dataclass
class SandboxBinding:
    label: str
    user_id: str
    session_id: str
    client_session_id: Optional[str]
    sandbox_id: str
    endpoint: Optional[str]
    expires_at: str
    created_at: str


CLIENT_BINDINGS: Dict[str, Dict[str, SandboxBinding]] = {}
ACTIVE_BINDING: Dict[str, str] = {}
LOCK = asyncio.Lock()


def _safe_slug(value: str, *, max_length: int = 32) -> str:
    normalized = re.sub(r"[^a-z0-9-]+", "-", value.lower()).strip("-")
    return normalized[:max_length] or "default"


def _client_key(ctx: Context) -> str:
    raw = ctx.client_id or "stdio-client"
    return raw


def _request_headers(ctx: Context) -> Dict[str, str]:
    request = getattr(ctx.request_context, "request", None)
    headers = getattr(request, "headers", None)
    if not headers:
        return {}
    return {str(key).lower(): str(value) for key, value in headers.items()}


def _default_user_id(ctx: Context, client_key: str) -> str:
    headers = _request_headers(ctx)
    explicit = headers.get("x-librechat-user-id") or headers.get("x-user-id")
    if explicit:
        return _safe_slug(explicit, max_length=40)
    digest = hashlib.sha1(client_key.encode("utf-8")).hexdigest()[:12]
    return f"{_safe_slug(USER_NAMESPACE, max_length=12)}-{digest}"


def _default_session_id(client_key: str, label: str) -> str:
    client_slug = hashlib.sha1(client_key.encode("utf-8")).hexdigest()[:10]
    return _safe_slug(f"{label}-{client_slug}", max_length=40)


def _binding_dict(binding: SandboxBinding) -> Dict[str, Any]:
    return {
        "label": binding.label,
        "user_id": binding.user_id,
        "session_id": binding.session_id,
        "client_session_id": binding.client_session_id,
        "sandbox_id": binding.sandbox_id,
        "endpoint": binding.endpoint,
        "expires_at": binding.expires_at,
        "created_at": binding.created_at,
    }


async def _broker_request(method: str, path: str, payload: Optional[dict] = None) -> dict:
    async with httpx.AsyncClient(base_url=BROKER_BASE_URL, timeout=30) as client:
        response = await client.request(method, path, json=payload)
        response.raise_for_status()
        if response.content:
            return response.json()
        return {}


async def _resolve_binding(
    ctx: Context,
    label: Optional[str] = None,
    require_existing: bool = True,
) -> SandboxBinding:
    client_key = _client_key(ctx)
    selected_label = label or ACTIVE_BINDING.get(client_key) or DEFAULT_LABEL
    binding = CLIENT_BINDINGS.get(client_key, {}).get(selected_label)
    if binding:
        return binding
    if require_existing:
        raise ValueError(
            f"No sandbox is active for label '{selected_label}'. Call ensure_sandbox first."
        )
    raise ValueError("Binding resolution error")


@mcp.tool()
async def ensure_sandbox(
    ctx: Context,
    label: str = DEFAULT_LABEL,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    image: Optional[str] = None,
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    reuse_existing: bool = True,
) -> Dict[str, Any]:
    """Create or reuse a sandbox for the current LibreChat MCP client.

    `label` is a friendly alias inside the current MCP client connection.
    If `user_id` and `session_id` are omitted, the server derives the user from
    the `X-LibreChat-User-ID` header when available and uses the MCP client
    identity plus label to derive a per-connection session identifier.
    """
    client_key = _client_key(ctx)
    selected_label = _safe_slug(label, max_length=32)
    inferred_user_id = user_id or _default_user_id(ctx, client_key)
    inferred_session_id = session_id or _default_session_id(client_key, selected_label)

    async with LOCK:
        existing = CLIENT_BINDINGS.get(client_key, {}).get(selected_label)
        if existing and reuse_existing:
            ACTIVE_BINDING[client_key] = selected_label
            return {
                "reused": True,
                "active_label": selected_label,
                "binding": _binding_dict(existing),
            }

        payload = {
            "user_id": inferred_user_id,
            "client_session_id": inferred_session_id,
            "ttl_seconds": ttl_seconds,
            "env": env or {},
        }
        if session_id:
            payload["session_id"] = session_id
        if image:
            payload["image"] = image

        result = await _broker_request("POST", "/sessions", payload)
        binding = SandboxBinding(
            label=selected_label,
            user_id=result["user_id"],
            session_id=result["session_id"],
            client_session_id=result.get("client_session_id"),
            sandbox_id=result["sandbox_id"],
            endpoint=result.get("endpoint"),
            expires_at=result["expires_at"],
            created_at=result["created_at"],
        )
        CLIENT_BINDINGS.setdefault(client_key, {})[selected_label] = binding
        ACTIVE_BINDING[client_key] = selected_label
        return {
            "reused": False,
            "active_label": selected_label,
            "binding": _binding_dict(binding),
        }


@mcp.tool()
async def list_sandboxes(ctx: Context) -> Dict[str, Any]:
    """List sandbox aliases currently tracked for this MCP client."""
    client_key = _client_key(ctx)
    active = ACTIVE_BINDING.get(client_key)
    bindings = [
        {
            **_binding_dict(binding),
            "active": binding.label == active,
        }
        for binding in CLIENT_BINDINGS.get(client_key, {}).values()
    ]
    return {"active_label": active, "sandboxes": bindings}


@mcp.tool()
async def use_sandbox(ctx: Context, label: str) -> Dict[str, Any]:
    """Switch the active sandbox alias for this MCP client."""
    binding = await _resolve_binding(ctx, label=label)
    ACTIVE_BINDING[_client_key(ctx)] = binding.label
    return {"active_label": binding.label, "binding": _binding_dict(binding)}


@mcp.tool()
async def sandbox_status(ctx: Context, label: Optional[str] = None) -> Dict[str, Any]:
    """Fetch broker status for the active sandbox or the given alias."""
    binding = await _resolve_binding(ctx, label=label)
    result = await _broker_request(
        "GET",
        f"/users/{binding.user_id}/sessions/{binding.session_id}",
    )
    return {"active_label": ACTIVE_BINDING.get(_client_key(ctx)), "session": result}


@mcp.tool()
async def sandbox_exec(
    ctx: Context,
    command: str,
    label: Optional[str] = None,
    cwd: str = "/workspace",
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Execute a shell command in the active sandbox.

    Commands are executed as `sh -lc <command>` inside the sandbox workspace.
    """
    binding = await _resolve_binding(ctx, label=label)
    result = await _broker_request(
        "POST",
        f"/users/{binding.user_id}/sessions/{binding.session_id}/exec",
        payload={
            "command": ["sh", "-lc", command],
            "cwd": cwd,
            "timeout_seconds": timeout_seconds,
            "env": env or {},
        },
    )
    return {"active_label": binding.label, "result": result}


@mcp.tool()
async def sandbox_python(
    ctx: Context,
    code: str,
    label: Optional[str] = None,
    cwd: str = "/workspace",
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Execute Python code in the active sandbox with `python -c`."""
    binding = await _resolve_binding(ctx, label=label)
    result = await _broker_request(
        "POST",
        f"/users/{binding.user_id}/sessions/{binding.session_id}/exec",
        payload={
            "command": ["python", "-c", code],
            "cwd": cwd,
            "timeout_seconds": timeout_seconds,
            "env": env or {},
        },
    )
    return {"active_label": binding.label, "result": result}


@mcp.tool()
async def delete_sandbox(ctx: Context, label: Optional[str] = None) -> Dict[str, Any]:
    """Delete the active sandbox or the given alias for this MCP client."""
    binding = await _resolve_binding(ctx, label=label)
    result = await _broker_request(
        "DELETE",
        f"/users/{binding.user_id}/sessions/{binding.session_id}",
    )
    client_key = _client_key(ctx)
    tracked = CLIENT_BINDINGS.get(client_key, {})
    tracked.pop(binding.label, None)
    if ACTIVE_BINDING.get(client_key) == binding.label:
        ACTIVE_BINDING[client_key] = next(iter(tracked), DEFAULT_LABEL if tracked else "")
        if not tracked:
            ACTIVE_BINDING.pop(client_key, None)
    return {"deleted": result, "active_label": ACTIVE_BINDING.get(client_key)}


@mcp.tool()
async def reset_client_sandboxes(ctx: Context) -> Dict[str, Any]:
    """Delete all sandbox aliases tracked for the current MCP client."""
    client_key = _client_key(ctx)
    deleted: list[dict[str, Any]] = []
    for label in list(CLIENT_BINDINGS.get(client_key, {})):
        binding = CLIENT_BINDINGS[client_key][label]
        result = await _broker_request(
            "DELETE",
            f"/users/{binding.user_id}/sessions/{binding.session_id}",
        )
        deleted.append({"label": label, "result": result})
    CLIENT_BINDINGS.pop(client_key, None)
    ACTIVE_BINDING.pop(client_key, None)
    return {"deleted": deleted}


def main() -> None:
    transport = os.getenv("MCP_SERVER_TRANSPORT", "stdio")
    if len(os.sys.argv) > 1:
        transport = os.sys.argv[1]

    if transport == "streamable-http":
        @contextlib.asynccontextmanager
        async def lifespan(_: Starlette):
            async with mcp.session_manager.run():
                yield

        app = Starlette(
            routes=[Mount("/", app=mcp.streamable_http_app())],
            lifespan=lifespan,
        )
        uvicorn.run(app, host=TRANSPORT_HOST, port=TRANSPORT_PORT)
        return

    if transport != "stdio":
        raise SystemExit(f"Unsupported transport: {transport}")
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
