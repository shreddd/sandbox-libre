import asyncio
import hashlib
import json
import os
from typing import Dict, List, Optional

import httpx

from broker.providers.base import ExecResult, SandboxProvider, SessionRecord, SessionSpec, expires_at


class DockerSandboxProvider(SandboxProvider):
    name = "docker"

    def __init__(self):
        self.image = os.getenv("SANDBOX_IMAGE", "librechat-sandbox:latest")
        self.network = os.getenv("SANDBOX_DOCKER_NETWORK", "sandbox-net")
        self.runtime_port = int(os.getenv("SANDBOX_RUNTIME_PORT", "8080"))
        self.workspace_root = os.getenv("SANDBOX_WORKSPACE_ROOT", "/tmp/librechat-sandboxes")
        self.startup_timeout_seconds = int(os.getenv("SANDBOX_STARTUP_TIMEOUT", "30"))
        self.records: Dict[str, SessionRecord] = {}

    async def create_session(self, spec: SessionSpec) -> SessionRecord:
        session_key = self.session_key(spec.user_id, spec.session_id)
        sandbox_id = self._sandbox_name(spec.user_id, spec.session_id)
        endpoint = f"http://{sandbox_id}:{self.runtime_port}"
        workspace_dir = os.path.join(self.workspace_root, spec.user_id, spec.session_id)
        os.makedirs(workspace_dir, exist_ok=True)

        env_args: List[str] = []
        for key, value in spec.env.items():
            env_args.extend(["-e", f"{key}={value}"])

        await self._run_command(
            [
                "docker",
                "run",
                "--detach",
                "--name",
                sandbox_id,
                "--network",
                self.network,
                "--read-only",
                "--tmpfs",
                "/tmp",
                "--mount",
                f"type=bind,src={workspace_dir},dst=/workspace",
                "--label",
                "managed-by=librechat-sandbox-broker",
                "--label",
                f"user-id={spec.user_id}",
                "--label",
                f"session-id={spec.session_id}",
                "--label",
                f"client-session-id={spec.client_session_id or ''}",
                *env_args,
                spec.image or self.image,
            ]
        )

        record = SessionRecord(
            spec=spec,
            session_key=session_key,
            sandbox_id=sandbox_id,
            status="running",
            endpoint=endpoint,
            created_at=spec.created_at,
            expires_at=expires_at(spec.created_at, spec.ttl_seconds),
        )
        await self._wait_for_runtime(record.endpoint, self.startup_timeout_seconds)
        self.records[session_key] = record
        return record

    async def get_session(self, user_id: str, session_id: str) -> Optional[SessionRecord]:
        key = self.session_key(user_id, session_id)
        record = self.records.get(key)
        if not record:
            return None

        try:
            inspect = await self._run_command(
                ["docker", "inspect", record.sandbox_id, "--format", "{{json .State}}"]
            )
            state = json.loads(inspect)
            record.status = "running" if state.get("Running") else state.get("Status", "unknown")
            return record
        except RuntimeError:
            self.records.pop(key, None)
            return None

    async def list_sessions(self) -> List[SessionRecord]:
        return list(self.records.values())

    async def exec(
        self,
        user_id: str,
        session_id: str,
        command: List[str],
        cwd: str,
        timeout_seconds: int,
        env: Dict[str, str],
    ) -> ExecResult:
        record = self.records.get(self.session_key(user_id, session_id))
        if not record or not record.endpoint:
            raise ValueError("Session not found")

        async with httpx.AsyncClient(timeout=timeout_seconds + 5) as client:
            response = await client.post(
                f"{record.endpoint}/exec",
                json={
                    "command": command,
                    "cwd": cwd,
                    "timeout_seconds": timeout_seconds,
                    "env": env,
                },
            )
            response.raise_for_status()
            return ExecResult(**response.json())

    async def delete_session(self, user_id: str, session_id: str) -> bool:
        record = self.records.pop(self.session_key(user_id, session_id), None)
        if not record:
            return False

        try:
            await self._run_command(["docker", "rm", "-f", record.sandbox_id])
        except RuntimeError:
            pass
        return True

    async def _run_command(self, command: List[str]) -> str:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode != 0:
            raise RuntimeError(stderr.decode().strip() or stdout.decode().strip())
        return stdout.decode().strip()

    async def _wait_for_runtime(self, endpoint: Optional[str], timeout_seconds: int) -> None:
        if not endpoint:
            raise RuntimeError("Sandbox runtime endpoint is missing")
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        last_error = "sandbox runtime did not become ready"

        while asyncio.get_running_loop().time() < deadline:
            try:
                async with httpx.AsyncClient(timeout=2) as client:
                    response = await client.get(f"{endpoint}/healthz")
                    if response.status_code == 200:
                        return
                    last_error = f"unexpected status {response.status_code}"
            except httpx.HTTPError as exc:
                last_error = str(exc)
            await asyncio.sleep(0.5)

        raise RuntimeError(f"Timed out waiting for sandbox runtime: {last_error}")

    def _sandbox_name(self, user_id: str, session_id: str) -> str:
        digest = hashlib.sha1(f"{user_id}:{session_id}".encode("utf-8")).hexdigest()[:24]
        return f"sandbox-{digest}"

    def _normalize_component(self, value: str) -> str:
        normalized = "".join(ch if ch.isalnum() else "-" for ch in value.lower()).strip("-")
        return normalized[:24] or "default"
