from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


def expires_at(created_at: datetime, ttl_seconds: int) -> datetime:
    return created_at.astimezone(timezone.utc) + timedelta(seconds=ttl_seconds)


class SessionSpec(BaseModel):
    user_id: str
    session_id: str
    client_session_id: Optional[str] = None
    image: Optional[str] = None
    ttl_seconds: int = Field(default=1800, ge=60)
    env: Dict[str, str] = Field(default_factory=dict)
    created_at: datetime


class SessionRecord(BaseModel):
    spec: SessionSpec
    session_key: str
    sandbox_id: str
    status: str
    endpoint: Optional[str]
    created_at: datetime
    expires_at: datetime


class ExecResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int


class SandboxProvider(ABC):
    name: str

    def session_key(self, user_id: str, session_id: str) -> str:
        return f"{user_id}:{session_id}"

    @abstractmethod
    async def create_session(self, spec: SessionSpec) -> SessionRecord:
        raise NotImplementedError

    @abstractmethod
    async def get_session(self, user_id: str, session_id: str) -> Optional[SessionRecord]:
        raise NotImplementedError

    @abstractmethod
    async def list_sessions(self) -> List[SessionRecord]:
        raise NotImplementedError

    @abstractmethod
    async def exec(
        self,
        user_id: str,
        session_id: str,
        command: List[str],
        cwd: str,
        timeout_seconds: int,
        env: Dict[str, str],
    ) -> ExecResult:
        raise NotImplementedError

    @abstractmethod
    async def delete_session(self, user_id: str, session_id: str) -> bool:
        raise NotImplementedError
