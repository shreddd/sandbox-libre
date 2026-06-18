import asyncio
import hashlib
import os
import re
from typing import Dict, List, Optional

import httpx

from broker.providers.base import ExecResult, SandboxProvider, SessionRecord, SessionSpec, expires_at


class KubernetesSandboxProvider(SandboxProvider):
    name = "kubernetes"

    def __init__(self):
        self.namespace = os.getenv("SANDBOX_NAMESPACE", "librechat-sandbox")
        self.runtime_port = int(os.getenv("SANDBOX_RUNTIME_PORT", "8080"))
        self.service_suffix = os.getenv("SANDBOX_SERVICE_SUFFIX", "svc.cluster.local")
        self.image = os.getenv("SANDBOX_IMAGE", "librechat-sandbox:latest")
        self.startup_timeout_seconds = int(os.getenv("SANDBOX_STARTUP_TIMEOUT", "60"))
        self.api_host = os.getenv("KUBERNETES_SERVICE_HOST", "kubernetes.default.svc")
        self.api_port = os.getenv("KUBERNETES_SERVICE_PORT", "443")
        self.token_path = "/var/run/secrets/kubernetes.io/serviceaccount/token"
        self.ca_path = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
        self.records: Dict[str, SessionRecord] = {}

    async def create_session(self, spec: SessionSpec) -> SessionRecord:
        session_key = self.session_key(spec.user_id, spec.session_id)
        sandbox_id = self._resource_name(spec.user_id, spec.session_id)
        endpoint = (
            f"http://{sandbox_id}.{self.namespace}.{self.service_suffix}:{self.runtime_port}"
        )
        labels = {
            "app": "session-sandbox",
            "managed-by": "librechat-sandbox-broker",
            "user-id": spec.user_id,
            "session-id": spec.session_id,
        }
        await self._request(
            "POST",
            f"/api/v1/namespaces/{self.namespace}/pods",
            json={
                "apiVersion": "v1",
                "kind": "Pod",
                "metadata": {
                    "name": sandbox_id,
                    "namespace": self.namespace,
                    "labels": labels,
                    "annotations": {
                        "sandbox.expiresAt": expires_at(
                            spec.created_at, spec.ttl_seconds
                        ).isoformat()
                    },
                },
                "spec": {
                    "restartPolicy": "Never",
                    "containers": [
                        {
                            "name": "sandbox",
                            "image": spec.image or self.image,
                            "imagePullPolicy": "IfNotPresent",
                            "ports": [{"containerPort": self.runtime_port}],
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "runAsNonRoot": True,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "volumeMounts": [
                                {"name": "workspace", "mountPath": "/workspace"}
                            ],
                            "env": [
                                {"name": key, "value": value}
                                for key, value in spec.env.items()
                            ],
                        }
                    ],
                    "volumes": [
                        {"name": "workspace", "emptyDir": {"sizeLimit": "2Gi"}}
                    ],
                },
            },
        )
        await self._request(
            "POST",
            f"/api/v1/namespaces/{self.namespace}/services",
            json={
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": sandbox_id,
                    "namespace": self.namespace,
                    "labels": labels,
                },
                "spec": {
                    "selector": {
                        "user-id": spec.user_id,
                        "session-id": spec.session_id,
                    },
                    "ports": [
                        {
                            "name": "http",
                            "port": self.runtime_port,
                            "targetPort": self.runtime_port,
                        }
                    ],
                },
            },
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
            pod = await self._request(
                "GET",
                f"/api/v1/namespaces/{self.namespace}/pods/{record.sandbox_id}",
            )
            record.status = pod.get("status", {}).get("phase", "Unknown").lower()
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

        for kind in ("services", "pods"):
            try:
                await self._request(
                    "DELETE",
                    f"/api/v1/namespaces/{self.namespace}/{kind}/{record.sandbox_id}",
                )
            except RuntimeError:
                pass
        return True

    async def _request(self, method: str, path: str, json: Optional[dict] = None):
        with open(self.token_path, "r", encoding="utf-8") as handle:
            token = handle.read().strip()
        base_url = f"https://{self.api_host}:{self.api_port}"
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(
            base_url=base_url,
            verify=self.ca_path,
            headers=headers,
            timeout=30,
        ) as client:
            response = await client.request(method, path, json=json)
            if response.status_code >= 400:
                raise RuntimeError(response.text)
            if response.content:
                return response.json()
            return {}

    def _resource_name(self, user_id: str, session_id: str) -> str:
        digest = hashlib.sha1(f"{user_id}:{session_id}".encode("utf-8")).hexdigest()[:24]
        return re.sub(r"[^a-z0-9-]+", "-", f"sandbox-{digest}".lower()).strip("-")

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
