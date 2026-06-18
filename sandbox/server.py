import os
import subprocess
import time
from typing import Dict, List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


app = FastAPI(title="Session Sandbox Runtime", version="0.1.0")


class ExecRequest(BaseModel):
    command: List[str] = Field(..., min_length=1)
    cwd: str = "/workspace"
    timeout_seconds: int = Field(default=20, ge=1, le=300)
    env: Dict[str, str] = Field(default_factory=dict)


class ExecResponse(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "workspace": "/workspace"}


@app.post("/exec", response_model=ExecResponse)
async def exec_command(request: ExecRequest):
    start = time.time()
    env = os.environ.copy()
    env.update(request.env)

    try:
        completed = subprocess.run(
            request.command,
            cwd=request.cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=request.timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(
            status_code=408,
            detail={
                "message": "Command timed out",
                "stdout": exc.stdout or "",
                "stderr": exc.stderr or "",
            },
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    duration_ms = int((time.time() - start) * 1000)
    return ExecResponse(
        exit_code=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        duration_ms=duration_ms,
    )
