import os
import asyncio
import secrets
import string
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from broker.providers.base import ExecResult, SessionRecord, SessionSpec
from broker.providers.docker_provider import DockerSandboxProvider
from broker.providers.kubernetes_provider import KubernetesSandboxProvider


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_provider():
    backend = os.getenv("SANDBOX_PROVIDER", "docker").lower()
    if backend == "kubernetes":
        return KubernetesSandboxProvider()
    if backend == "docker":
        return DockerSandboxProvider()
    raise RuntimeError(f"Unsupported SANDBOX_PROVIDER: {backend}")


@asynccontextmanager
async def lifespan(_: FastAPI):
    app.state.provider = get_provider()
    app.state.reaper = asyncio.create_task(expired_session_reaper())
    yield
    app.state.reaper.cancel()


app = FastAPI(
    title="LibreChat Session Sandbox Broker",
    version="0.1.0",
    lifespan=lifespan,
)


class CreateSessionRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    session_id: Optional[str] = Field(default=None, min_length=1)
    client_session_id: Optional[str] = Field(default=None, min_length=1)
    image: Optional[str] = None
    ttl_seconds: int = Field(default=1800, ge=60, le=86400)
    env: Dict[str, str] = Field(default_factory=dict)


class ExecRequest(BaseModel):
    command: List[str] = Field(..., min_length=1)
    cwd: str = "/workspace"
    timeout_seconds: int = Field(default=20, ge=1, le=300)
    env: Dict[str, str] = Field(default_factory=dict)


class SessionResponse(BaseModel):
    user_id: str
    session_id: str
    client_session_id: Optional[str]
    session_key: str
    sandbox_id: str
    status: str
    endpoint: Optional[str]
    expires_at: datetime
    created_at: datetime


class ExecResponse(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int


def to_session_response(record: SessionRecord) -> SessionResponse:
    return SessionResponse(
        user_id=record.spec.user_id,
        session_id=record.spec.session_id,
        client_session_id=record.spec.client_session_id,
        session_key=record.session_key,
        sandbox_id=record.sandbox_id,
        status=record.status,
        endpoint=record.endpoint,
        expires_at=record.expires_at,
        created_at=record.created_at,
    )


async def expired_session_reaper():
    while True:
        now = utc_now()
        sessions = await app.state.provider.list_sessions()
        for session in sessions:
            if session.expires_at <= now:
                await app.state.provider.delete_session(
                    session.spec.user_id, session.spec.session_id
                )
        await asyncio.sleep(30)


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "provider": app.state.provider.name}


@app.post("/sessions", response_model=SessionResponse)
async def create_session(request: CreateSessionRequest):
    client_session_id = request.client_session_id or request.session_id
    spec = SessionSpec(
        user_id=request.user_id,
        session_id=generate_session_id(),
        client_session_id=client_session_id,
        image=request.image,
        ttl_seconds=request.ttl_seconds,
        env=request.env,
        created_at=utc_now(),
    )
    record = await app.state.provider.create_session(spec)
    return to_session_response(record)


@app.get("/users/{user_id}/sessions/{session_id}", response_model=SessionResponse)
async def get_session(user_id: str, session_id: str):
    record = await app.state.provider.get_session(user_id, session_id)
    if not record:
        raise HTTPException(status_code=404, detail="Session not found")
    return to_session_response(record)


@app.post("/users/{user_id}/sessions/{session_id}/exec", response_model=ExecResponse)
async def exec_in_session(user_id: str, session_id: str, request: ExecRequest):
    record = await app.state.provider.get_session(user_id, session_id)
    if not record:
        raise HTTPException(status_code=404, detail="Session not found")
    result: ExecResult = await app.state.provider.exec(
        user_id=user_id,
        session_id=session_id,
        command=request.command,
        cwd=request.cwd,
        timeout_seconds=request.timeout_seconds,
        env=request.env,
    )
    return ExecResponse(**result.model_dump())


@app.delete("/users/{user_id}/sessions/{session_id}")
async def delete_session(user_id: str, session_id: str):
    deleted = await app.state.provider.delete_session(user_id, session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"deleted": True, "user_id": user_id, "session_id": session_id}


def generate_session_id(length: int = 24) -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))
