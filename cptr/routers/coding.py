"""Scoped direct-coding Control API for an owned workspace.

File primitives are workspace-confined. The generic command endpoint is
intentionally trusted host-shell execution: its regex classifiers are
misuse/authorization guards, not filesystem or network confinement. This
endpoint does not provide enforceable isolation and must not be treated as an
untrusted or multi-user code sandbox. CPTR still enforces bearer scopes,
workspace ownership, identity-aware runtime access, and bounded command-session
management on this trusted-host path.
"""

from __future__ import annotations

import asyncio
import hashlib
import difflib
import ipaddress
import json
import re
import shlex
import shutil
import sys
import time
import uuid
from pathlib import Path, PureWindowsPath
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from cptr.env import (
    COMMAND_IDEMPOTENCY_CACHE_MAX_ENTRIES,
    COMMAND_IDEMPOTENCY_CACHE_TTL_SECONDS,
    COMMAND_IDEMPOTENCY_RESERVATION_TTL_SECONDS,
    COMMAND_INLINE_WAIT_MAX_SECONDS,
    DIRECT_CODING_IO_CONCURRENCY,
)
from cptr.memory.observations import observe_execution_outcome
from cptr.models import ControlIdempotency, Workspace
from cptr.services.automatic_lsp_intelligence import service as automatic_lsp_intelligence_service
from cptr.services.control_auth import require_control_user
from cptr.services.direct_coding_workers import (
    DirectCodingWorkerError,
    resolve_direct_worker_root,
    service as direct_worker_service,
)
from cptr.services.fdx_intelligence import service as fdx_intelligence_service
from cptr.services.guard_controls import guard_policy_service
from cptr.services.lsp_manager import LspError, lsp_manager
from cptr.services.local_root_grants import (
    LocalRootGrantDenied,
    local_root_grant_store,
    local_root_grants_enabled,
    parse_root_command_directive,
)
from cptr.services.privilege_broker import admin_session_grant_store
from cptr.services.workspace_availability import is_workspace_available
from cptr.services.workbench_sessions import workbench_session_store
from cptr.utils.db import get_db
from cptr.utils.identity import (
    IdentityUnavailable,
    env_for,
    expand_user_path,
    identity_for_context,
    identity_for_request,
    preexec_for,
    unrestricted_root_identity,
)
from cptr.utils.runtime import FileError, Runtime
from cptr.utils.tools import (
    command_session_bytes_since,
    drain_command_session_input,
    get_command_session,
    resize_command_session,
    run_command,
    search_files,
    send_command_session_input,
    signal_command_session,
    stop_command_session,
)

router = APIRouter(prefix="/api/control/v1", tags=["direct-coding"])

MAX_READ_BYTES = 500_000
MAX_WRITE_BYTES = 1_000_000
MAX_COMMAND_CHARS = 20_000
MAX_COMMAND_OUTPUT_CHARS = 20_000
MAX_SSH_ALIAS_CHARS = 128
_SSH_ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
MAX_BROWSER_URL_CHARS = 4_096
MAX_BROWSER_TEXT_CHARS = 20_000
MAX_BROWSER_SNAPSHOT_CHARS = 24_000
_BROWSER_OPERATION_TIMEOUT_SECONDS = 45
_BROWSER_CONTROL_LOCKS: dict[str, asyncio.Lock] = {}
_COMMAND_IDEMPOTENCY_TTL_SECONDS = float(COMMAND_IDEMPOTENCY_CACHE_TTL_SECONDS)
_COMMAND_IDEMPOTENCY_MAX = COMMAND_IDEMPOTENCY_CACHE_MAX_ENTRIES
_COMMAND_IDEMPOTENCY: dict[tuple[str, str, str], tuple[str, float]] = {}

# Direct coding supports local development and validation. Deliberately refuse
# operations that publish, deploy, destroy state, or obtain credentials. Network
# package installation is possible only when the caller explicitly opts in.
_DESTRUCTIVE_COMMAND = re.compile(
    r"(?:^|[;&|]\s*|\s)(?:rm\s+-[^\n]*[rf]|rmdir\b|del\s+/[fq]|"
    r"git\s+(?:reset\s+--hard|clean\b)|shred\b|mkfs\b|dd\b)",
    re.IGNORECASE,
)
_EXTERNAL_COMMAND = re.compile(
    r"(?:^|[;&|]\s*|\s)(?:git\s+(?:push|fetch|pull|clone|remote\s+add)\b|"
    r"(?:npm|pnpm|yarn)\s+(?:publish|login|logout|install|add)\b|"
    r"pip(?:3)?\s+install\b|uv\s+(?:pip\s+install|sync)\b|"
    r"curl\b|wget\b|ssh\b|scp\b|rsync\b|"
    r"docker\s+(?:push|login)\b|kubectl\b|terraform\s+(?:apply|destroy)\b|"
    r"(?:aws|gcloud|az)\b)",
    re.IGNORECASE,
)
_SSH_TRANSPORT_COMMAND = re.compile(
    r"(?:^|[;&|]\s*|\s)(?:ssh|scp|rsync)\b",
    re.IGNORECASE,
)


_PACKAGE_INSTALL_COMMAND = re.compile(
    r"(?:^|[;&|]\s*|\s)(?:(?:npm|pnpm|yarn)\s+(?:install|add)\b|"
    r"pip(?:3)?\s+install\b|uv\s+(?:pip\s+install|sync)\b)",
    re.IGNORECASE,
)


class WorkerTargetRequest(BaseModel):
    worker_id: str | None = Field(default=None, min_length=1, max_length=200)


class ListRequest(WorkerTargetRequest):
    path: str = Field(default=".", min_length=1, max_length=1_000)
    recursive: bool = False
    max_entries: int = Field(default=500, ge=1, le=5000)
    cursor: str | None = None
    include_unavailable: bool = False


class ReadRequest(WorkerTargetRequest):
    path: str = Field(min_length=1, max_length=1_000)
    start_line: int = Field(default=0, ge=0, le=1_000_000)
    end_line: int = Field(default=0, ge=0, le=1_000_000)


class SearchRequest(WorkerTargetRequest):
    query: str = Field(min_length=1, max_length=10_000)
    path: str = Field(default=".", min_length=1, max_length=1_000)
    regex: bool = False
    case_insensitive: bool = False
    include: str = Field(default="", max_length=1_000)
    filenames_only: bool = False
    max_results: int = Field(default=100, ge=1, le=1000)
    context_lines: int = Field(default=0, ge=0, le=10)


class WriteRequest(WorkerTargetRequest):
    path: str = Field(min_length=1, max_length=1_000)
    content: str = Field(max_length=MAX_WRITE_BYTES)
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    overwrite: bool = False


class SecretWriteRequest(WorkerTargetRequest):
    path: str = Field(min_length=1, max_length=4_096)
    secret: str = Field(min_length=1, max_length=MAX_WRITE_BYTES)
    workbench_session_id: str = Field(pattern=r"^wbs_[A-Za-z0-9_-]{16,80}$")
    user_approval: Literal["allow:secret-write"] | None = None
    overwrite: bool = False


class EditRequest(WorkerTargetRequest):
    path: str = Field(min_length=1, max_length=1_000)
    target: str = Field(min_length=1, max_length=MAX_WRITE_BYTES)
    replacement: str = Field(max_length=MAX_WRITE_BYTES)
    start_line: int = Field(default=0, ge=0, le=1_000_000)
    end_line: int = Field(default=0, ge=0, le=1_000_000)
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    replace_all: bool = False


class CommandRequest(WorkerTargetRequest):
    command: str = Field(min_length=1, max_length=MAX_COMMAND_CHARS)
    cwd: str = Field(default=".", min_length=1, max_length=1_000)
    wait_seconds: int = Field(default=0, ge=0, le=COMMAND_INLINE_WAIT_MAX_SECONDS)
    allow_network: bool = False
    allow_package_install: bool = False
    root_prompt_approved: bool = False
    measure_lifecycle: bool = False
    pty: bool = False
    rows: int = Field(default=24, ge=5, le=300)
    cols: int = Field(default=80, ge=20, le=500)
    stdin: str | None = Field(default=None, max_length=65_536)
    workbench_session_id: str | None = Field(default=None, pattern=r"^wbs_[A-Za-z0-9_-]{16,80}$")
    idempotency_key: str | None = Field(default=None, max_length=200)


class CommandInputRequest(WorkerTargetRequest):
    data: str = Field(max_length=65_536)


class CommandResizeRequest(WorkerTargetRequest):
    rows: int = Field(ge=5, le=300)
    cols: int = Field(ge=20, le=500)


class CommandSignalRequest(WorkerTargetRequest):
    signal: Literal["interrupt", "terminate", "kill"]


class LspStartRequest(WorkerTargetRequest):
    server_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")
    root: str = Field(default=".", min_length=1, max_length=1_000)


class LspRequest(WorkerTargetRequest):
    lsp_id: str = Field(min_length=1, max_length=80)
    method: str = Field(min_length=1, max_length=256)
    params: Any = None
    timeout_seconds: float = Field(default=15.0, ge=0.1, le=60.0)


class LspStopRequest(WorkerTargetRequest):
    lsp_id: str = Field(min_length=1, max_length=80)


class WorkspaceInspectRequest(WorkerTargetRequest):
    kind: Literal[
        "project",
        "tree",
        "metadata",
        "read_many",
        "symbols",
        "tests",
        "dependencies",
        "scripts",
        "release",
        "health",
    ]
    path: str = Field(default=".", min_length=1, max_length=1_000)
    paths: list[str] = Field(default_factory=list, max_length=20)
    query: str | None = Field(default=None, max_length=200)
    depth: int = Field(default=2, ge=1, le=4)


class FdxIntelligenceRequest(WorkerTargetRequest):
    action: Literal[
        "status",
        "capabilities",
        "read",
        "search",
        "grep",
        "batch",
        "outline",
        "tree",
        "ls",
        "impact",
        "impact_v2",
        "why",
        "evidence_graph",
        "semantic_status",
        "semantic_references",
        "build_status",
        "build_graph",
        "diff",
        "index_status",
        "plan",
    ]
    repo_path: str = Field(default=".", min_length=1, max_length=1_000)
    path: str | None = Field(default=None, min_length=1, max_length=1_000)
    paths: list[str] = Field(default_factory=list, max_length=20)
    query: str | None = Field(default=None, max_length=10_000)
    pattern: str | None = Field(default=None, max_length=10_000)
    symbol: str | None = Field(default=None, max_length=2_000)
    target: str | None = Field(default=None, max_length=2_000)
    mode: Literal["auto", "raw", "prototype", "deep", "compact"] = "auto"
    kind: str | None = Field(default=None, max_length=120)
    direction: Literal["in", "out", "both"] = "both"
    depth: int | None = Field(default=None, ge=1, le=20)
    base: str | None = Field(default=None, max_length=300)
    head: str | None = Field(default=None, max_length=300)
    limit: int | None = Field(default=None, ge=1, le=20_000)
    offset: int | None = Field(default=None, ge=1, le=10_000_000)
    snapshot: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    max_matches: int = Field(default=50, ge=1, le=1_000)
    max_files: int = Field(default=20, ge=1, le=100)
    limit_per_file: int | None = Field(default=None, ge=1, le=20_000)
    min_lines: int = Field(default=1, ge=1, le=100_000)
    context: int = Field(default=2, ge=0, le=20)
    with_deps: bool = True
    fixed_strings: bool = False
    case_sensitive: bool = False
    no_cache: bool = False
    dirs_only: bool = False
    all: bool = False
    staged: bool = False
    policy_overlay: bool = False
    lang: Literal["rust", "typescript", "javascript"] = "rust"
    intent: Literal["localize", "reference_complete", "rename", "impact_seed", "context"] = (
        "reference_complete"
    )


class TestTargetRequest(WorkerTargetRequest):
    target: Literal["python_pytest", "node_test", "node_vitest", "node_build"]
    path: str = Field(default=".", min_length=1, max_length=1_000)
    test_path: str | None = Field(default=None, min_length=1, max_length=1_000)
    wait_seconds: int = Field(default=0, ge=0, le=COMMAND_INLINE_WAIT_MAX_SECONDS)
    workbench_session_id: str | None = Field(default=None, pattern=r"^wbs_[A-Za-z0-9_-]{16,80}$")


class SshCommandRequest(BaseModel):
    alias: str = Field(min_length=1, max_length=MAX_SSH_ALIAS_CHARS)
    command: str = Field(min_length=1, max_length=MAX_COMMAND_CHARS)
    wait_seconds: int = Field(default=0, ge=0, le=COMMAND_INLINE_WAIT_MAX_SECONDS)
    workbench_session_id: str | None = Field(default=None, pattern=r"^wbs_[A-Za-z0-9_-]{16,80}$")


class BrowserControlRequest(BaseModel):
    action: Literal[
        "status",
        "navigate",
        "snapshot",
        "click",
        "type",
        "press_key",
        "scroll",
        "screenshot",
        "close",
    ]
    url: str | None = Field(default=None, max_length=MAX_BROWSER_URL_CHARS)
    ref: str | None = Field(default=None, max_length=64)
    text: str | None = Field(default=None, max_length=MAX_BROWSER_TEXT_CHARS)
    key: str | None = Field(default=None, max_length=128)
    modifiers: list[Literal["Alt", "Control", "Meta", "Shift"]] = Field(
        default_factory=list, max_length=4
    )
    direction: Literal["up", "down"] = "down"
    amount: int = Field(default=3, ge=1, le=20)
    width: int | None = Field(default=None, ge=320, le=3_840)
    height: int | None = Field(default=None, ge=240, le=2_160)
    allow_network: bool = False


class CreateDirectoryRequest(WorkerTargetRequest):
    path: str = Field(min_length=1, max_length=1_000)


class MoveRequest(WorkerTargetRequest):
    source: str = Field(min_length=1, max_length=1_000)
    destination: str = Field(min_length=1, max_length=1_000)
    overwrite: bool = False


class DeleteRequest(WorkerTargetRequest):
    path: str = Field(min_length=1, max_length=1_000)


class BatchFileRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1_000)
    start_line: int = Field(default=0, ge=0)
    end_line: int = Field(default=0, ge=0)


class ReadManyRequest(WorkerTargetRequest):
    files: list[BatchFileRequest] = Field(min_length=1, max_length=10)
    max_chars: int = Field(default=20_000, ge=1, le=200_000)


class ApplyEdit(BaseModel):
    target: str = Field(min_length=1, max_length=MAX_WRITE_BYTES)
    replacement: str = Field(max_length=MAX_WRITE_BYTES)


class ApplyEditsRequest(WorkerTargetRequest):
    path: str = Field(min_length=1, max_length=1_000)
    edits: list[ApplyEdit] = Field(min_length=1, max_length=20)
    expected_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class DirectWorkerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    responsibility: str = Field(default="", max_length=500)
    repo_path: str = Field(default=".", min_length=1, max_length=1_000)
    idempotency_key: str | None = Field(default=None, max_length=200)


class DirectWorkersIntegrateRequest(BaseModel):
    worker_ids: list[str] = Field(min_length=1, max_length=16)


class DirectWorkerCloseRequest(BaseModel):
    discard_changes: bool = False


async def _user(request: Request, required_scope: str) -> str:
    return await require_control_user(request, required_scope)


async def _workspace(user_id: str, workspace_id: str) -> Workspace:
    async with await get_db() as db:
        workspace = await db.get(Workspace, workspace_id)
    if workspace is None or workspace.user_id != user_id:
        raise HTTPException(status_code=404, detail="workspace not found")
    if not is_workspace_available(workspace):
        raise HTTPException(status_code=409, detail="workspace is unavailable")
    return workspace


async def _are_workspaces_equivalent(user_id: str, ws_a: str, ws_b: str) -> bool:
    if ws_a == ws_b:
        return True
    try:
        from cptr.services.workspace_refs import resolve_workspace_ref

        res_a = await resolve_workspace_ref(user_id=user_id, reference=ws_a)
        res_b = await resolve_workspace_ref(user_id=user_id, reference=ws_b)
        return str(res_a.workspace.id) == str(res_b.workspace.id)
    except Exception:
        return False


async def _validate_workbench_routing(
    *, user_id: str, workspace_id: str, session_id: str | None
) -> dict[str, Any] | None:
    if not session_id:
        return None
    session = await workbench_session_store.get(owner_id=user_id, session_id=session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="workbench session not found")
    if str(session.get("status") or "").upper() == "ARCHIVED" or session.get("archived_at"):
        raise HTTPException(status_code=409, detail="workbench session is archived")
    bound_workspace = session.get("workspace_id")
    if bound_workspace and str(bound_workspace) != workspace_id:
        if not await _are_workspaces_equivalent(user_id, str(bound_workspace), workspace_id):
            raise HTTPException(status_code=404, detail="workbench session not found")
    return session


def _raise_worker_error(exc: DirectCodingWorkerError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": str(exc), "retriable": exc.status_code >= 409},
    ) from exc


async def _coding_root(
    user_id: str, workspace_id: str, workspace: Workspace, worker_id: str | None
) -> Path:
    if not worker_id:
        return Path(workspace.path).resolve()
    try:
        return await resolve_direct_worker_root(
            user_id=user_id, workspace_id=workspace_id, worker_id=worker_id
        )
    except DirectCodingWorkerError as exc:
        _raise_worker_error(exc)
        raise AssertionError("unreachable")


async def _touch_worker(user_id: str, workspace_id: str, worker_id: str | None) -> None:
    if not worker_id:
        return
    await direct_worker_service.mark_activity(
        user_id=user_id, workspace_id=workspace_id, worker_id=worker_id, status_value="WORKING"
    )


def _command_context(
    *,
    request: Request,
    user_id: str,
    workspace_id: str,
    workspace_path: str,
    worker_id: str | None,
    workbench_session_id: str | None = None,
) -> dict[str, Any]:
    context: dict[str, Any] = {
        "workspace": workspace_path,
        "workspace_id": workspace_id,
        "request": request,
        "user_id": user_id,
    }
    if worker_id:
        context["direct_worker_id"] = worker_id
    if workbench_session_id:
        context["workbench_session_id"] = workbench_session_id
    return context


async def _automatic_lsp_identity(
    *,
    request: Request,
    user_id: str,
    workspace_id: str,
    root: Path,
    worker_id: str | None,
):
    try:
        identity = await identity_for_context(
            _command_context(
                request=request,
                user_id=user_id,
                workspace_id=workspace_id,
                workspace_path=str(root),
                worker_id=worker_id,
            )
        )
        return identity, None
    except IdentityUnavailable:
        return None, "execution identity is unavailable"
    except Exception:
        # Automatic LSP enrichment is advisory. An identity-resolution problem
        # must not change the success/failure contract of the underlying coding
        # filesystem operation.
        return None, "execution identity could not be resolved for automatic LSP"


def _automatic_lsp_unavailable(path: Path, reason: str) -> dict[str, Any] | None:
    language = automatic_lsp_intelligence_service.language_for_path(path)
    if language is None:
        return None
    server_id, _ = language
    return {
        "provider": "lsp",
        "server_id": server_id,
        "status": "unavailable",
        "reason": reason[:300],
    }


async def _automatic_lsp_read_result(
    *,
    request: Request,
    user_id: str,
    workspace_id: str,
    root: Path,
    worker_id: str | None,
    path: Path,
    content: str,
    position: dict[str, int] | None = None,
    identity=None,
    identity_error: str | None = None,
) -> dict[str, Any] | None:
    if automatic_lsp_intelligence_service.language_for_path(path) is None:
        return None
    if identity is None and identity_error is None:
        identity, identity_error = await _automatic_lsp_identity(
            request=request,
            user_id=user_id,
            workspace_id=workspace_id,
            root=root,
            worker_id=worker_id,
        )
    if identity is None:
        return _automatic_lsp_unavailable(
            path, identity_error or "execution identity is unavailable"
        )
    try:
        return await automatic_lsp_intelligence_service.enrich_read(
            user_id=user_id,
            workspace_id=workspace_id,
            root=root,
            path=path,
            content=content,
            identity=identity,
            position=position,
        )
    except Exception:
        return {
            "provider": "lsp",
            "server_id": automatic_lsp_intelligence_service.language_for_path(path)[0],
            "status": "degraded",
            "reason": "automatic LSP intelligence is temporarily unavailable",
        }


async def _automatic_lsp_write_result(
    *,
    request: Request,
    user_id: str,
    workspace_id: str,
    root: Path,
    worker_id: str | None,
    path: Path,
    content: str,
) -> dict[str, Any] | None:
    if automatic_lsp_intelligence_service.language_for_path(path) is None:
        return None
    identity, identity_error = await _automatic_lsp_identity(
        request=request,
        user_id=user_id,
        workspace_id=workspace_id,
        root=root,
        worker_id=worker_id,
    )
    if identity is None:
        return _automatic_lsp_unavailable(
            path, identity_error or "execution identity is unavailable"
        )
    try:
        return await automatic_lsp_intelligence_service.enrich_after_write(
            user_id=user_id,
            workspace_id=workspace_id,
            root=root,
            path=path,
            content=content,
            identity=identity,
        )
    except Exception:
        return {
            "provider": "lsp",
            "server_id": automatic_lsp_intelligence_service.language_for_path(path)[0],
            "status": "degraded",
            "reason": "automatic LSP intelligence is temporarily unavailable",
        }


def _automatic_lsp_position(content: str, start_line: int, end_line: int) -> dict[str, int] | None:
    if not start_line and not end_line:
        return None
    lines = content.splitlines()
    if not lines:
        return None
    index = max(0, min(len(lines) - 1, max(1, start_line) - 1))
    line = lines[index]
    character = len(line) - len(line.lstrip())
    return {"line": index, "character": character}


def _relative_path(path: str, root: Path) -> tuple[Path, str]:
    value = path.strip()
    if not value:
        raise HTTPException(status_code=422, detail="path must not be blank")
    supplied = Path(value)
    if supplied.is_absolute() or PureWindowsPath(value).is_absolute():
        raise HTTPException(status_code=422, detail="path must be relative to the workspace")
    resolved = (root / supplied).resolve()
    if not resolved.is_relative_to(root):
        raise HTTPException(status_code=422, detail="path traversal rejected")
    relative = resolved.relative_to(root).as_posix()
    if any(part.startswith(".env") for part in resolved.relative_to(root).parts):
        raise HTTPException(
            status_code=403, detail="environment files are not available through direct coding"
        )
    return resolved, relative


def _secret_workspace_path(path: str, root: Path) -> tuple[Path, str]:
    """Resolve one prompt-approved secret target without widening normal file access."""
    value = path.strip()
    if not value:
        raise HTTPException(status_code=422, detail="path must not be blank")
    supplied = Path(value)
    if supplied.is_absolute() or PureWindowsPath(value).is_absolute():
        raise HTTPException(status_code=422, detail="workspace secret path must be relative")
    resolved = (root / supplied).resolve()
    if not resolved.is_relative_to(root):
        raise HTTPException(status_code=422, detail="path traversal rejected")
    return resolved, resolved.relative_to(root).as_posix()


def _truncate(text: str, max_chars: int = MAX_COMMAND_OUTPUT_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    return f"{text[:half]}\n\n... [output truncated] ...\n\n{text[-half:]}"


def _sha256(value: str | bytes) -> str:
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode("utf-8")).hexdigest()


def _precondition(actual: str, expected: str | None) -> None:
    if expected and actual != expected:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_HASH",
                "message": "file changed since it was read; reread it and retry",
                "retriable": True,
                "field": "expected_sha256",
            },
        )


def _cursor(value: str | None) -> int:
    if value is None:
        return 0
    if not value.isdigit():
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_CURSOR",
                "message": "cursor must be a non-negative integer",
                "retriable": False,
                "field": "cursor",
            },
        )
    return int(value)


def _command_idempotency_memory_get(user_id: str, workspace_id: str, key: str) -> str | None:
    now = time.monotonic()
    expired = [item for item, (_, expires_at) in _COMMAND_IDEMPOTENCY.items() if expires_at <= now]
    for item in expired:
        _COMMAND_IDEMPOTENCY.pop(item, None)
    value = _COMMAND_IDEMPOTENCY.get((user_id, workspace_id, key))
    return value[0] if value and value[1] > now else None


def _command_idempotency_memory_put(
    user_id: str, workspace_id: str, key: str, command_id: str
) -> None:
    if len(_COMMAND_IDEMPOTENCY) >= _COMMAND_IDEMPOTENCY_MAX:
        oldest = min(_COMMAND_IDEMPOTENCY.items(), key=lambda item: item[1][1])[0]
        _COMMAND_IDEMPOTENCY.pop(oldest, None)
    _COMMAND_IDEMPOTENCY[(user_id, workspace_id, key)] = (
        command_id,
        time.monotonic() + _COMMAND_IDEMPOTENCY_TTL_SECONDS,
    )


def _command_idempotency_db_key(workspace_id: str, key: str) -> str:
    return f"direct-command:{workspace_id}:{key}"


def _command_request_fingerprint(
    body: CommandRequest, relative_cwd: str, *, root_unrestricted: bool = False
) -> str:
    payload = {
        "command": body.command,
        "cwd": relative_cwd,
        "allow_network": body.allow_network,
        "allow_package_install": body.allow_package_install,
        "root_unrestricted": root_unrestricted,
        "workbench_session_id": body.workbench_session_id,
        "pty": body.pty,
        "rows": body.rows if body.pty else None,
        "cols": body.cols if body.pty else None,
        "stdin": body.stdin,
    }
    return _sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")))


def _command_idempotency_fingerprint(record: ControlIdempotency) -> str | None:
    response = record.response if isinstance(record.response, dict) else {}
    value = response.get("fingerprint")
    return str(value) if isinstance(value, str) and value else None


async def _command_idempotency_get(user_id: str, workspace_id: str, key: str) -> str | None:
    cached = _command_idempotency_memory_get(user_id, workspace_id, key)
    if cached is not None:
        return cached

    durable_key = _command_idempotency_db_key(workspace_id, key)
    async with await get_db() as db:
        record = (
            await db.execute(
                select(ControlIdempotency).where(
                    ControlIdempotency.user_id == user_id,
                    ControlIdempotency.key == durable_key,
                )
            )
        ).scalar_one_or_none()
    if record is None:
        return None
    if record.resource_type != "direct_command":
        return None
    command_id = str(record.resource_id)
    _command_idempotency_memory_put(user_id, workspace_id, key, command_id)
    return command_id


async def _command_idempotency_reserve(
    user_id: str,
    workspace_id: str,
    key: str,
    fingerprint: str,
    command_id: str,
) -> tuple[Literal["reserved", "existing"], str]:
    """Atomically own an idempotency key before any command side effect can start."""
    durable_key = _command_idempotency_db_key(workspace_id, key)
    now_ms = int(time.time() * 1000)
    async with await get_db() as db:
        db.add(
            ControlIdempotency(
                user_id=user_id,
                key=durable_key,
                resource_type="direct_command_reservation",
                resource_id=command_id,
                response={
                    "workspace_id": workspace_id,
                    "command_id": command_id,
                    "fingerprint": fingerprint,
                    "state": "reserved",
                },
                created_at=now_ms,
            )
        )
        try:
            await db.commit()
            return "reserved", command_id
        except IntegrityError:
            await db.rollback()
            existing = (
                await db.execute(
                    select(ControlIdempotency).where(
                        ControlIdempotency.user_id == user_id,
                        ControlIdempotency.key == durable_key,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                raise
            if existing.resource_type not in {
                "direct_command_reservation",
                "direct_command",
            }:
                raise HTTPException(status_code=409, detail="command idempotency key collision")
            existing_fingerprint = _command_idempotency_fingerprint(existing)
            if existing_fingerprint != fingerprint:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "IDEMPOTENCY_KEY_REUSED",
                        "message": "idempotency key is already bound to a different command request",
                        "retriable": False,
                        "field": "idempotency_key",
                    },
                )
            if existing.resource_type == "direct_command_reservation":
                created_at = int(existing.created_at or 0)
                age_ms = max(0, now_ms - created_at)
                if age_ms >= COMMAND_IDEMPOTENCY_RESERVATION_TTL_SECONDS * 1000:
                    await db.delete(existing)
                    await db.commit()
                    return await _command_idempotency_reserve(
                        user_id,
                        workspace_id,
                        key,
                        fingerprint,
                        command_id,
                    )
            existing_id = str(existing.resource_id)
            if existing.resource_type == "direct_command":
                _command_idempotency_memory_put(user_id, workspace_id, key, existing_id)
            return "existing", existing_id


async def _command_idempotency_commit(
    user_id: str,
    workspace_id: str,
    key: str,
    fingerprint: str,
    command_id: str,
) -> None:
    """Convert the pre-launch reservation into a durable at-most-once command record."""
    durable_key = _command_idempotency_db_key(workspace_id, key)
    async with await get_db() as db:
        record = (
            await db.execute(
                select(ControlIdempotency).where(
                    ControlIdempotency.user_id == user_id,
                    ControlIdempotency.key == durable_key,
                )
            )
        ).scalar_one_or_none()
        if record is None:
            raise HTTPException(status_code=409, detail="command idempotency reservation was lost")
        if (
            str(record.resource_id) != command_id
            or _command_idempotency_fingerprint(record) != fingerprint
        ):
            raise HTTPException(status_code=409, detail="command idempotency reservation changed")
        if record.resource_type == "direct_command":
            _command_idempotency_memory_put(user_id, workspace_id, key, command_id)
            return
        if record.resource_type != "direct_command_reservation":
            raise HTTPException(status_code=409, detail="command idempotency key collision")
        record.resource_type = "direct_command"
        record.response = {
            "workspace_id": workspace_id,
            "command_id": command_id,
            "fingerprint": fingerprint,
            "state": "started",
        }
        await db.commit()
    _command_idempotency_memory_put(user_id, workspace_id, key, command_id)


async def _command_idempotency_release_unlaunched(
    user_id: str,
    workspace_id: str,
    key: str,
    fingerprint: str,
    command_id: str,
) -> None:
    """Release only a reservation proven to have no pre-spawn transcript checkpoint."""
    durable_key = _command_idempotency_db_key(workspace_id, key)
    async with await get_db() as db:
        record = (
            await db.execute(
                select(ControlIdempotency).where(
                    ControlIdempotency.user_id == user_id,
                    ControlIdempotency.key == durable_key,
                )
            )
        ).scalar_one_or_none()
        if (
            record is not None
            and record.resource_type == "direct_command_reservation"
            and str(record.resource_id) == command_id
            and _command_idempotency_fingerprint(record) == fingerprint
        ):
            await db.delete(record)
            await db.commit()


async def _prepare_command_reservation_transcript(
    request: Request,
    *,
    workspace_path: str,
    command_id: str,
    body: CommandRequest,
) -> Path:
    """Persist the no-side-effect checkpoint that makes a reserved launch recoverable."""
    log_path = Path(workspace_path).resolve() / ".cptr" / "task_logs" / f"{command_id}.jsonl"
    if log_path.exists():
        raise HTTPException(
            status_code=409,
            detail={
                "code": "COMMAND_TRANSCRIPT_EXISTS",
                "message": "reserved command transcript already exists",
                "retriable": False,
                "command_id": command_id,
            },
        )
    await Runtime.write_file(
        request,
        str(log_path),
        json.dumps(
            {
                "type": "reserved",
                "command": body.command,
                "ts": time.time(),
                "pty": body.pty,
                "rows": body.rows,
                "cols": body.cols,
            }
        )
        + "\n",
    )
    return log_path


async def _command_idempotency_put(
    user_id: str, workspace_id: str, key: str, command_id: str
) -> str:
    """Compatibility helper for tests/legacy callers that already own a completed command id."""
    fingerprint = _sha256(f"legacy:{command_id}")
    state, winner = await _command_idempotency_reserve(
        user_id, workspace_id, key, fingerprint, command_id
    )
    if state == "reserved":
        await _command_idempotency_commit(user_id, workspace_id, key, fingerprint, command_id)
        return command_id
    return winner


def _bounded_diff(old: str, new: str, path: str) -> tuple[str, bool]:
    raw = "".join(
        difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile=path, tofile=path)
    )
    return _truncate(raw, 20_000), len(raw) > 20_000


def _validate_command(
    command: str, allow_network: bool, *, root_unrestricted: bool = False
) -> None:
    if "\x00" in command:
        raise HTTPException(status_code=422, detail="command contains an invalid NUL byte")
    # An explicit local-root grant authorizes UID-0 effects on this host, but it
    # does not widen CPTR's separate transport/network contract. Root may bypass
    # the normal local destructive-command classifier only; raw SSH remains on
    # its dedicated control path and external/package commands still require the
    # ordinary allow_network + command:external authorization.
    if not root_unrestricted and _DESTRUCTIVE_COMMAND.search(command):
        raise HTTPException(
            status_code=403,
            detail="destructive commands are not available through direct coding",
        )
    if _SSH_TRANSPORT_COMMAND.search(command):
        raise HTTPException(
            status_code=403,
            detail="SSH transport commands are available only through the dedicated SSH control tools",
        )
    if not allow_network and _EXTERNAL_COMMAND.search(command):
        raise HTTPException(
            status_code=403,
            detail="command may contact an external service; obtain explicit user approval and set allow_network",
        )


def _require_external_scope(request: Request) -> None:
    scopes = set(getattr(getattr(request, "state", None), "control_scopes", set()))
    if "command:external" not in scopes:
        raise HTTPException(
            status_code=403, detail="SSH commands require the command:external scope"
        )


def _browser_session_key(user_id: str, workspace_id: str) -> str:
    return f"control:{user_id}:{workspace_id}"


def _browser_lock(session_key: str) -> asyncio.Lock:
    lock = _BROWSER_CONTROL_LOCKS.get(session_key)
    if lock is None:
        lock = asyncio.Lock()
        _BROWSER_CONTROL_LOCKS[session_key] = lock
    return lock


def _is_loopback_browser_host(hostname: str) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _validate_browser_url(request: Request, url: str, *, allow_network: bool) -> str:
    value = url.strip()
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not parsed.hostname:
        raise HTTPException(
            status_code=422, detail="browser URL must be an absolute http or https URL"
        )
    if parsed.username is not None or parsed.password is not None:
        raise HTTPException(
            status_code=422, detail="browser URL must not contain embedded credentials"
        )
    if not _is_loopback_browser_host(parsed.hostname):
        if not allow_network:
            raise HTTPException(
                status_code=403,
                detail="external browser navigation requires explicit allow_network=true",
            )
        _require_external_scope(request)
    return value


def _bounded_browser_snapshot(value: str) -> tuple[str, bool]:
    if len(value) <= MAX_BROWSER_SNAPSHOT_CHARS:
        return value, False
    return (
        f"{value[:MAX_BROWSER_SNAPSHOT_CHARS]}\n\n[Browser snapshot truncated by CPTR.]",
        True,
    )


async def _settled_browser_snapshot(client: Any, *, settle_seconds: float = 1.5) -> str:
    """Avoid returning a transient empty AX tree immediately after navigation."""
    deadline = asyncio.get_running_loop().time() + max(0.1, min(settle_seconds, 2.0))
    latest = "[empty page]"
    while True:
        latest = await asyncio.wait_for(
            client.snapshot(), timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS
        )
        if latest.strip() and latest.strip() != "[empty page]":
            return latest
        if asyncio.get_running_loop().time() >= deadline:
            return latest
        await asyncio.sleep(0.1)


async def _managed_browser_client(session_key: str):
    from cptr.utils.browser.launcher import ensure_managed_browser
    from cptr.utils.browser.session import session_manager

    cdp_url = await asyncio.wait_for(
        ensure_managed_browser(), timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS
    )
    return await asyncio.wait_for(
        session_manager.get_or_create(session_key, cdp_url),
        timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS,
    )


def _parse_ssh_aliases(content: str) -> list[str]:
    """Return literal SSH Host aliases without exposing config values or wildcard patterns."""
    aliases: set[str] = set()
    for raw_line in content.splitlines():
        try:
            parts = shlex.split(raw_line, comments=True, posix=True)
        except ValueError:
            continue
        if len(parts) < 2 or parts[0].lower() != "host":
            continue
        for candidate in parts[1:]:
            if _SSH_ALIAS_RE.fullmatch(candidate):
                aliases.add(candidate)
    return sorted(aliases, key=str.casefold)


async def _ssh_runtime(
    request: Request, *, user_id: str, workspace_path: str
) -> tuple[str, list[str]]:
    try:
        identity = await identity_for_context(
            {"request": request, "user_id": user_id, "workspace": workspace_path}
        )
    except IdentityUnavailable as exc:
        raise HTTPException(
            status_code=503, detail="SSH execution identity is unavailable"
        ) from exc

    environment = env_for(identity, Path(workspace_path))
    ssh_executable = shutil.which("ssh", path=environment.get("PATH"))
    if ssh_executable is None:
        raise HTTPException(status_code=503, detail="OpenSSH client is not available")

    config_path = expand_user_path("~/.ssh/config", identity)
    try:
        data = await Runtime.read_file(request, str(config_path))
    except FileError as exc:
        if exc.status_code == 404:
            return ssh_executable, []
        raise HTTPException(
            status_code=exc.status_code, detail="SSH config is not available"
        ) from exc
    if data.get("binary"):
        raise HTTPException(status_code=415, detail="SSH config is not a text file")
    return ssh_executable, _parse_ssh_aliases(str(data.get("content") or ""))


def _ssh_session(request: Request, command_id: str, workspace_path: str) -> dict[str, Any]:
    session = get_command_session(request, command_id)
    if (
        session is None
        or session.get("workspace") != workspace_path
        or session.get("transport") != "ssh"
    ):
        raise HTTPException(status_code=404, detail="SSH command not found")
    return session


def _line_slice(content: str, start_line: int, end_line: int) -> tuple[str, int, int, int]:
    lines = content.splitlines(keepends=True)
    total = len(lines)
    if start_line == 0 and end_line == 0:
        return content, 1 if total else 0, total, total
    start = max(1, start_line)
    end = min(total, end_line) if end_line else total
    if start > end and total:
        raise HTTPException(status_code=422, detail="start_line must not be after end_line")
    return "".join(lines[start - 1 : end]), start, end, total


def _parse_recovered_command_log(
    log_path: Path,
    *,
    offset: int,
    tail_bytes: int | None,
) -> dict[str, Any] | None:
    """Stream one durable command JSONL into a bounded recovery projection."""

    command = ""
    created_at = 0.0
    completed_at: float | None = None
    exit_code: int | None = None
    pty_mode = False
    rows = 24
    cols = 80
    total_bytes = 0
    legacy_offset = 0
    preview_bytes = MAX_COMMAND_OUTPUT_CHARS * 4
    head = bytearray()
    tail = bytearray()
    requested_tail = max(0, int(tail_bytes or 0)) if tail_bytes is not None else None
    selected_char_count = 0

    def append_preview(payload: bytes) -> None:
        nonlocal selected_char_count
        if not payload:
            return
        selected_char_count += len(payload.decode("utf-8", errors="replace"))
        if len(head) < preview_bytes:
            head.extend(payload[: preview_bytes - len(head)])
        tail.extend(payload)
        if len(tail) > preview_bytes:
            del tail[:-preview_bytes]

    try:
        source = log_path.open("r", encoding="utf-8", errors="replace")
    except OSError:
        return None

    with source:
        for line in source:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            entry_type = str(entry.get("type") or "")
            if entry_type in {"reserved", "start"}:
                command = str(entry.get("command") or command)
                created_at = float(entry.get("ts") or created_at or 0.0)
                pty_mode = bool(entry.get("pty", pty_mode))
                rows = int(entry.get("rows") or rows)
                cols = int(entry.get("cols") or cols)
                continue
            if entry_type == "end":
                value = entry.get("exit_code")
                exit_code = int(value) if isinstance(value, int) else None
                completed_at = float(entry.get("ts") or time.time())
                total_value = entry.get("total_bytes")
                if isinstance(total_value, int) and total_value >= 0:
                    total_bytes = max(total_bytes, total_value)
                    legacy_offset = max(legacy_offset, total_value)
                started_value = entry.get("started_at")
                if not created_at and isinstance(started_value, (int, float)):
                    created_at = float(started_value)
                command = str(entry.get("command") or command)
                pty_mode = bool(entry.get("pty", pty_mode))
                rows = int(entry.get("rows") or rows)
                cols = int(entry.get("cols") or cols)
                continue
            if entry_type != "output":
                continue

            payload = str(entry.get("data") or "").encode("utf-8", errors="replace")
            explicit_end = entry.get("offset_end")
            if isinstance(explicit_end, int) and explicit_end >= 0:
                chunk_end = explicit_end
                chunk_start = max(0, chunk_end - len(payload))
            else:
                chunk_start = legacy_offset
                chunk_end = chunk_start + len(payload)
            legacy_offset = max(legacy_offset, chunk_end)
            total_bytes = max(total_bytes, chunk_end)

            if requested_tail is not None:
                if requested_tail == 0:
                    continue
                tail.extend(payload)
                if len(tail) > requested_tail:
                    del tail[:-requested_tail]
                continue

            if chunk_end <= offset:
                continue
            local_start = max(0, offset - chunk_start)
            append_preview(payload[local_start:])

    if requested_tail is not None:
        selected = bytes(tail)
        decoded = selected.decode("utf-8", errors="replace")
        output_truncated = len(decoded) > MAX_COMMAND_OUTPUT_CHARS
        output = _truncate(decoded)
    else:
        output_truncated = selected_char_count > MAX_COMMAND_OUTPUT_CHARS
        if not output_truncated:
            output = bytes(head).decode("utf-8", errors="replace")
        else:
            head_text = bytes(head).decode("utf-8", errors="replace")
            tail_text = bytes(tail).decode("utf-8", errors="replace")
            half = MAX_COMMAND_OUTPUT_CHARS // 2
            output = f"{head_text[:half]}\n\n... [output truncated] ...\n\n{tail_text[-half:]}"

    return {
        "command": command,
        "created_at": created_at,
        "completed_at": completed_at,
        "exit_code": exit_code,
        "pty": pty_mode,
        "rows": rows,
        "cols": cols,
        "next_offset": total_bytes,
        "output": output,
        "output_truncated": output_truncated,
        "finished": completed_at is not None,
    }


async def _recovered_command_snapshot(
    *,
    workspace_path: str,
    command_id: str,
    offset: int = 0,
    tail_bytes: int | None = None,
) -> dict[str, Any] | None:
    if re.fullmatch(r"[0-9a-f]{8}", command_id) is None:
        return None
    log_path = Path(workspace_path).resolve() / ".cptr" / "task_logs" / f"{command_id}.jsonl"
    parsed = await asyncio.to_thread(
        _parse_recovered_command_log,
        log_path,
        offset=max(0, int(offset)),
        tail_bytes=tail_bytes,
    )
    if parsed is None:
        return None
    completed_at = parsed["completed_at"]
    created_at = float(parsed["created_at"] or completed_at or time.time())
    return {
        "command_id": command_id,
        "status": "COMPLETE" if parsed["finished"] else "INTERRUPTED",
        "exit_code": parsed["exit_code"],
        "output": parsed["output"],
        "next_offset": parsed["next_offset"],
        "duration_ms": max(0, int(((completed_at or time.time()) - created_at) * 1000)),
        "output_truncated": parsed["output_truncated"],
        "timed_out": False,
        "pty": parsed["pty"],
        "rows": parsed["rows"],
        "cols": parsed["cols"],
        "recovered": True,
        "command": parsed["command"],
    }


async def _command_snapshot(
    request: Request,
    *,
    workspace_path: str,
    command_id: str,
    offset: int = 0,
    wait_seconds: int = 0,
    tail_bytes: int | None = None,
) -> dict[str, Any]:
    snapshot_started = time.perf_counter()
    session = get_command_session(request, command_id)
    if session is None or session.get("workspace") != workspace_path:
        recovered = await _recovered_command_snapshot(
            workspace_path=workspace_path,
            command_id=command_id,
            offset=offset,
            tail_bytes=tail_bytes,
        )
        if recovered is not None:
            return recovered
        raise HTTPException(status_code=404, detail="command not found")
    waited_out = False
    wait_started = time.perf_counter()
    if wait_seconds > 0 and not session.get("done"):
        task = session.get("log_task")
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=wait_seconds)
            except asyncio.TimeoutError:
                waited_out = True
    wait_completed = time.perf_counter()
    if tail_bytes is not None:
        retained = bytes(session.get("output") or b"")
        raw = retained[-tail_bytes:] if tail_bytes else b""
        next_offset = int(session.get("total_bytes") or 0)
    else:
        raw, next_offset = command_session_bytes_since(session, max(0, offset))
    decoded = raw.decode(errors="replace")
    output_truncated = len(decoded) > MAX_COMMAND_OUTPUT_CHARS
    output = _truncate(decoded)
    created_at = float(session.get("created_at") or time.time())
    result = {
        "command_id": command_id,
        "status": "COMPLETE" if session.get("done") else "RUNNING",
        "exit_code": session.get("exit_code"),
        "output": output,
        "next_offset": next_offset,
        "duration_ms": max(0, int((time.time() - created_at) * 1000)),
        "output_truncated": output_truncated,
        "timed_out": waited_out,
        "pty": bool(session.get("pty")),
        "rows": int(session.get("rows") or 24),
        "cols": int(session.get("cols") or 80),
        "recovered": False,
    }
    if session.get("measure_lifecycle"):
        timing = dict(session.get("lifecycle_timing_ms") or {})
        timing["snapshot_wait_ms"] = round((wait_completed - wait_started) * 1000.0, 3)
        timing["snapshot_total_ms"] = round((time.perf_counter() - snapshot_started) * 1000.0, 3)
        result["lifecycle_timing_ms"] = timing
    return result


async def _observe_completed_command_memory(
    request: Request,
    *,
    user_id: str,
    workspace_path: str,
    command_id: str,
    snapshot: dict[str, Any],
) -> None:
    """Best-effort promotion of one completed command outcome into persistent memory."""
    if str(snapshot.get("status") or "").upper() != "COMPLETE":
        return
    session = get_command_session(request, command_id)
    if session is None or session.get("workspace") != workspace_path:
        # Recovered transcripts remain readable, but are not re-promoted after restart.
        return
    if bool(session.get("memory_observation_checked")):
        return
    command = str(session.get("memory_command") or session.get("command") or "").strip()
    if not command:
        session["memory_observation_checked"] = True
        return
    metadata = session.get("memory_metadata")
    if not isinstance(metadata, dict):
        metadata = {}
    try:
        await observe_execution_outcome(
            user_id=user_id,
            workspace=workspace_path,
            action=str(session.get("memory_action") or "command"),
            command=command,
            status=str(snapshot.get("status") or ""),
            exit_code=snapshot.get("exit_code"),
            output=str(snapshot.get("output") or ""),
            metadata=metadata,
        )
    except Exception:
        # Memory learning must never make an otherwise successful control action fail.
        return
    session["memory_observation_checked"] = True


async def _bounded_tree(
    request: Request,
    *,
    root: Path,
    start: Path,
    max_depth: int,
    max_entries: int = 240,
) -> list[dict[str, Any]]:
    """Return a deterministic, bounded project tree without heavy/generated folders."""
    results: list[dict[str, Any]] = []
    queue: list[tuple[Path, int]] = [(start, 0)]
    excluded = {".git", ".cptr", "node_modules", ".venv", "venv", "dist", "build", "__pycache__"}
    while queue and len(results) < max_entries:
        current, depth = queue.pop(0)
        try:
            listing = await Runtime.list_directory(request, str(current))
        except FileError:
            continue
        entries = listing.get("entries", [])
        if not isinstance(entries, list):
            continue
        for entry in sorted(
            (item for item in entries if isinstance(item, dict)),
            key=lambda item: str(item.get("name") or "").casefold(),
        ):
            if len(results) >= max_entries:
                break
            name = str(entry.get("name") or "")
            if not name or name in excluded or name.startswith(".env"):
                continue
            child = current / name
            try:
                relative = child.resolve().relative_to(root).as_posix()
            except ValueError:
                continue
            record = {
                "path": relative,
                "type": str(entry.get("type") or "file"),
                "size": entry.get("size"),
                "modified": entry.get("modified"),
            }
            results.append(record)
            if record["type"] == "directory" and depth < max_depth - 1:
                queue.append((child, depth + 1))
    return results


async def _try_read_text(
    request: Request,
    full: Path,
    relative: str,
    *,
    limit: int = 80_000,
) -> dict[str, Any] | None:
    try:
        stat = await Runtime.stat(request, str(full))
        if stat.get("type") != "file" or int(stat.get("size") or 0) > limit:
            return None
        data = await Runtime.read_file(request, str(full))
    except FileError:
        return None
    if data.get("binary"):
        return None
    return {
        "path": relative,
        "size": int(stat.get("size") or 0),
        "content": str(data.get("content") or ""),
    }


async def _known_project_files(request: Request, root: Path) -> list[str]:
    candidates = [
        "package.json",
        "pyproject.toml",
        "requirements.txt",
        "Pipfile",
        "poetry.lock",
        "Cargo.toml",
        "go.mod",
        "pom.xml",
        "build.gradle",
        "Makefile",
        "Dockerfile",
        "docker-compose.yml",
        "compose.yml",
        "vite.config.ts",
        "svelte.config.js",
    ]
    found: list[str] = []
    for relative in candidates:
        try:
            stat = await Runtime.stat(request, str(root / relative))
        except FileError:
            continue
        if stat.get("type") == "file":
            found.append(relative)
    return found


async def _workspace_insight(
    request: Request,
    *,
    root: Path,
    body: WorkspaceInspectRequest,
    user_id: str,
) -> dict[str, Any]:
    start, relative = _relative_path(body.path, root)
    if body.kind == "tree":
        return {
            "path": relative,
            "entries": await _bounded_tree(request, root=root, start=start, max_depth=body.depth),
        }
    if body.kind == "metadata":
        stat = await Runtime.stat(request, str(start))
        return {
            "path": relative,
            "metadata": {
                key: stat.get(key) for key in ("name", "type", "size", "modified", "media_type")
            },
        }
    if body.kind == "read_many":
        if not body.paths:
            raise HTTPException(
                status_code=422, detail="paths is required for read_many inspection"
            )
        files: list[dict[str, Any]] = []
        for supplied in body.paths:
            full, item_relative = _relative_path(supplied, root)
            item = await _try_read_text(request, full, item_relative, limit=MAX_READ_BYTES)
            if item is not None:
                raw = str(item["content"])
                item["content"] = _truncate(raw, 20_000)
                item["truncated"] = len(raw) > 20_000
                files.append(item)
        return {
            "files": files,
            "omitted_count": max(0, len(body.paths) - len(files)),
        }
    if body.kind == "symbols":
        if not body.query:
            raise HTTPException(status_code=422, detail="query is required for symbols inspection")
        matches = await search_files(
            body.query,
            relative,
            False,
            False,
            "",
            False,
            __context__={
                "workspace": str(root),
                "request": request,
                "user_id": user_id,
            },
        )
        raw_matches = matches if isinstance(matches, list) else str(matches or "").splitlines()
        return {
            "path": relative,
            "query": body.query,
            "matches": raw_matches[:200],
            "truncated": len(raw_matches) > 200,
        }

    project_files = await _known_project_files(request, root)
    if body.kind == "project":
        runtimes: list[str] = []
        if "package.json" in project_files:
            runtimes.append("node")
        if any(name in project_files for name in {"pyproject.toml", "requirements.txt", "Pipfile"}):
            runtimes.append("python")
        if "Cargo.toml" in project_files:
            runtimes.append("rust")
        if "go.mod" in project_files:
            runtimes.append("go")
        return {
            "project_files": project_files,
            "detected_runtimes": runtimes,
            "root": ".",
        }
    if body.kind == "tests":
        entries = await _bounded_tree(
            request, root=root, start=start, max_depth=body.depth, max_entries=480
        )
        tests = [
            entry["path"]
            for entry in entries
            if entry["type"] == "file"
            and (
                entry["path"].endswith(
                    ("_test.py", ".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")
                )
                or "/test_" in entry["path"]
                or "/tests/" in f"/{entry['path']}"
            )
        ][:160]
        return {
            "path": relative,
            "tests": tests,
            "truncated": len(entries) >= 480,
        }
    if body.kind == "dependencies":
        manifests: list[dict[str, Any]] = []
        package = await _try_read_text(request, root / "package.json", "package.json")
        if package:
            try:
                parsed = json.loads(str(package["content"]))
                dependencies = {
                    **(parsed.get("dependencies") or {}),
                    **(parsed.get("devDependencies") or {}),
                }
                manifests.append(
                    {
                        "path": "package.json",
                        "packages": sorted(str(key) for key in dependencies)[:160],
                    }
                )
            except (json.JSONDecodeError, AttributeError, TypeError):
                manifests.append(
                    {"path": "package.json", "packages": [], "parse_error": "invalid JSON"}
                )
        for name in ("requirements.txt", "pyproject.toml"):
            item = await _try_read_text(request, root / name, name)
            if item:
                packages = [
                    line.split("[", 1)[0].split("=", 1)[0].split("<", 1)[0].split(">", 1)[0].strip()
                    for line in str(item["content"]).splitlines()
                    if line.strip() and not line.lstrip().startswith(("#", "["))
                ]
                manifests.append(
                    {
                        "path": name,
                        "packages": [value for value in packages if value][:160],
                    }
                )
        return {
            "manifests": manifests,
            "detected_project_files": project_files,
        }
    if body.kind == "scripts":
        package = await _try_read_text(request, root / "package.json", "package.json")
        if package is None:
            return {"scripts": {}, "manifest_present": False}
        try:
            parsed = json.loads(str(package["content"]))
            scripts = parsed.get("scripts") if isinstance(parsed, dict) else {}
            if not isinstance(scripts, dict):
                scripts = {}
            return {
                "scripts": {
                    str(name)[:120]: str(command)[:500]
                    for name, command in list(scripts.items())[:80]
                    if isinstance(name, str) and isinstance(command, str)
                },
                "manifest_present": True,
            }
        except json.JSONDecodeError:
            return {
                "scripts": {},
                "manifest_present": True,
                "parse_error": "invalid JSON",
            }
    if body.kind == "release":
        entries = await _bounded_tree(request, root=root, start=root, max_depth=3, max_entries=300)
        test_count = sum(
            1
            for entry in entries
            if entry["type"] == "file"
            and entry["path"].endswith(
                ("_test.py", ".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")
            )
        )
        return {
            "checks": [
                {
                    "name": "project_manifest",
                    "status": "present" if project_files else "missing",
                },
                {
                    "name": "test_files_discovered",
                    "status": "present" if test_count else "missing",
                    "count": test_count,
                },
                {"name": "git_metadata", "status": "use_git_status_tool"},
            ],
            "note": "Static readiness inventory only; run an approved test target for execution evidence.",
        }
    raise HTTPException(status_code=422, detail="unsupported workspace inspection kind")


@router.post("/workspaces/{workspace_id}/coding/workers")
async def create_direct_worker(
    request: Request, workspace_id: str, body: DirectWorkerCreateRequest
):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    try:
        return await direct_worker_service.create(
            user_id=user_id,
            workspace=workspace,
            name=body.name,
            responsibility=body.responsibility,
            repo_path=body.repo_path,
            idempotency_key=body.idempotency_key,
        )
    except DirectCodingWorkerError as exc:
        _raise_worker_error(exc)


@router.get("/workspaces/{workspace_id}/coding/workers")
async def list_direct_workers(request: Request, workspace_id: str):
    user_id = await _user(request, "coding:read")
    await _workspace(user_id, workspace_id)
    return {
        "workspace_id": workspace_id,
        "workers": await direct_worker_service.list(user_id=user_id, workspace_id=workspace_id),
    }


@router.get("/workspaces/{workspace_id}/coding/workers/{worker_id}")
async def get_direct_worker(request: Request, workspace_id: str, worker_id: str):
    user_id = await _user(request, "coding:read")
    await _workspace(user_id, workspace_id)
    try:
        return await direct_worker_service.get(
            user_id=user_id, workspace_id=workspace_id, worker_id=worker_id
        )
    except DirectCodingWorkerError as exc:
        _raise_worker_error(exc)


@router.get("/workspaces/{workspace_id}/coding/workers-overview")
async def direct_workers_overview(request: Request, workspace_id: str):
    user_id = await _user(request, "coding:read")
    await _workspace(user_id, workspace_id)
    workers = await direct_worker_service.list(user_id=user_id, workspace_id=workspace_id)
    return {
        "workspace_id": workspace_id,
        "workers": workers,
        "total": len(workers),
        "active": sum(1 for worker in workers if worker["status"] in {"RUNNING", "WORKING"}),
        "ready": sum(1 for worker in workers if worker["status"] == "READY"),
        "integrated": sum(1 for worker in workers if worker["status"] == "INTEGRATED"),
    }


@router.get("/workspaces/{workspace_id}/coding/health")
async def workspace_coding_health(request: Request, workspace_id: str):
    user_id = await _user(request, "coding:read")
    workspace = await _workspace(user_id, workspace_id)
    identity = await identity_for_request(request)
    return await direct_worker_service.classify_health(
        user_id=user_id,
        workspace=workspace,
        identity=identity,
    )


@router.post("/workspaces/{workspace_id}/coding/reconcile")
async def workspace_coding_reconcile(request: Request, workspace_id: str):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    identity = await identity_for_request(request)
    return await direct_worker_service.conservative_reconcile(
        user_id=user_id,
        workspace=workspace,
        identity=identity,
    )


@router.post("/workspaces/{workspace_id}/coding/workers-integrate")
async def integrate_direct_workers(
    request: Request, workspace_id: str, body: DirectWorkersIntegrateRequest
):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    try:
        return await direct_worker_service.integrate(
            user_id=user_id, workspace=workspace, worker_ids=body.worker_ids
        )
    except DirectCodingWorkerError as exc:
        _raise_worker_error(exc)


@router.post("/workspaces/{workspace_id}/coding/workers/{worker_id}/close")
async def close_direct_worker(
    request: Request,
    workspace_id: str,
    worker_id: str,
    body: DirectWorkerCloseRequest,
):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    try:
        return await direct_worker_service.close(
            user_id=user_id,
            workspace=workspace,
            worker_id=worker_id,
            discard_changes=body.discard_changes,
        )
    except DirectCodingWorkerError as exc:
        _raise_worker_error(exc)


@router.post("/workspaces/{workspace_id}/coding/inspect")
async def inspect_workspace(request: Request, workspace_id: str, body: WorkspaceInspectRequest):
    user_id = await _user(request, "coding:read")
    workspace = await _workspace(user_id, workspace_id)
    if body.kind == "health":
        identity = await identity_for_request(request)
        report = await direct_worker_service.classify_health(
            user_id=user_id,
            workspace=workspace,
            identity=identity,
        )
        return {"workspace_id": workspace_id, "kind": body.kind, **report}
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    try:
        result = await _workspace_insight(request, root=root, body=body, user_id=user_id)
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"workspace_id": workspace_id, "kind": body.kind, **result}


@router.post("/workspaces/{workspace_id}/coding/fdx")
async def run_fdx_intelligence(request: Request, workspace_id: str, body: FdxIntelligenceRequest):
    """Run one structured, read-only FDX repository-intelligence operation."""
    user_id = await _user(request, "coding:read")
    workspace = await _workspace(user_id, workspace_id)
    coding_root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    repo_root, repo_relative = _relative_path(body.repo_path, coding_root)
    if not repo_root.is_dir():
        raise HTTPException(status_code=422, detail="repo_path must resolve to a directory")

    options = body.model_dump(exclude={"action", "worker_id", "repo_path"}, exclude_none=True)
    if body.path:
        _, options["path"] = _relative_path(body.path, repo_root)
    if body.paths:
        options["paths"] = [_relative_path(path, repo_root)[1] for path in body.paths]
    if body.target and ("/" in body.target or "\\" in body.target or body.target.startswith(".")):
        _, options["target"] = _relative_path(body.target, repo_root)

    try:
        identity = await identity_for_context(
            {"request": request, "user_id": user_id, "workspace": str(repo_root)}
        )
    except IdentityUnavailable as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    result = await fdx_intelligence_service.execute(
        user_id=user_id,
        workspace_id=workspace_id,
        root=repo_root,
        identity=identity,
        action=body.action,
        options=options,
    )
    result["repo_path"] = repo_relative
    if body.worker_id:
        result["worker_id"] = body.worker_id
        await _touch_worker(user_id, workspace_id, body.worker_id)
    return result


async def _focused_node_test_argv(request: Request, *, cwd: Path, test_file: Path) -> list[str]:
    """Build a bounded focused Node test command without re-running broad npm globs."""
    try:
        relative_test = test_file.relative_to(cwd).as_posix()
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="node_test test_path must be inside the selected path",
        ) from exc

    manifest_path = cwd / "package.json"
    try:
        manifest = await Runtime.read_file(request, str(manifest_path))
    except FileError as exc:
        raise HTTPException(
            status_code=422,
            detail="focused node_test requires package.json in the selected path",
        ) from exc
    if manifest.get("binary"):
        raise HTTPException(status_code=422, detail="package.json must be a text file")
    try:
        package = json.loads(str(manifest.get("content") or ""))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="package.json contains invalid JSON") from exc
    scripts = package.get("scripts") if isinstance(package, dict) else None
    test_script = scripts.get("test") if isinstance(scripts, dict) else None
    if not isinstance(test_script, str) or not test_script.strip():
        raise HTTPException(status_code=422, detail="package.json has no test script")

    try:
        tokens = shlex.split(test_script, posix=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="package test script is not parseable") from exc
    if not tokens or any(token in {"&&", "||", ";", "|", ">", ">>", "<"} for token in tokens):
        raise HTTPException(
            status_code=422,
            detail="focused node_test requires a simple node --test or tsx --test script",
        )

    executable = tokens[0]
    runner = Path(executable).name
    if runner not in {"node", "tsx"} or "--test" not in tokens[1:]:
        raise HTTPException(
            status_code=422,
            detail="focused node_test requires a simple node --test or tsx --test script",
        )

    selector_started = False
    for token in tokens[1:]:
        if token == "--test":
            if selector_started:
                raise HTTPException(
                    status_code=422,
                    detail="focused node_test cannot safely preserve this test script",
                )
            continue
        if token.startswith("-"):
            raise HTTPException(
                status_code=422,
                detail="focused node_test cannot safely preserve extra runner options",
            )
        selector_started = True

    if runner == "node":
        return ["node", "--test", relative_test]
    return ["npm", "exec", "--offline", "--", "tsx", "--test", relative_test]


@router.post("/workspaces/{workspace_id}/coding/test-targets")
async def run_workspace_test_target(request: Request, workspace_id: str, body: TestTargetRequest):
    """Run one fixed local validation profile; callers cannot provide arbitrary commands."""
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    await _validate_workbench_routing(
        user_id=user_id,
        workspace_id=workspace_id,
        session_id=body.workbench_session_id,
    )
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    cwd, relative_cwd = _relative_path(body.path, root)
    test_file = None
    test_relative = None
    if body.test_path:
        test_file, test_relative = _relative_path(body.test_path, root)
    profiles: dict[str, list[str]] = {
        "python_pytest": [
            sys.executable,
            "-m",
            "pytest",
            *([test_relative] if test_relative else []),
        ],
        "node_test": ["npm", "test", "--"],
        "node_vitest": [
            "./node_modules/.bin/vitest",
            "run",
            *([test_relative] if test_relative else []),
        ],
        "node_build": ["npm", "run", "build"],
    }
    if body.target == "node_test" and test_file is not None:
        argv = await _focused_node_test_argv(request, cwd=cwd, test_file=test_file)
    else:
        argv = profiles[body.target]
    command = shlex.join(argv)
    _validate_command(command, False)
    response = await run_command(
        command,
        relative_cwd,
        body.wait_seconds,
        __context__=_command_context(
            request=request,
            user_id=user_id,
            workspace_id=workspace_id,
            workspace_path=str(root),
            worker_id=body.worker_id,
            workbench_session_id=body.workbench_session_id,
        ),
        __argv=argv,
        __use_pty=False,
    )
    match = re.match(r"^Task ([0-9a-f]{8}):", response)
    if match is None:
        raise HTTPException(status_code=422, detail=response)
    await _touch_worker(user_id, workspace_id, body.worker_id)
    command_id = match.group(1)
    session = get_command_session(request, command_id)
    if session is not None and session.get("workspace") == str(root):
        session["memory_action"] = "test"
        session["memory_command"] = command
        session["memory_metadata"] = {
            "target": body.target,
            "transport": "local-test",
            "force_future_utility": True,
        }
    snapshot = await _command_snapshot(
        request,
        workspace_path=str(root),
        command_id=command_id,
        wait_seconds=0,
    )
    if body.wait_seconds > 0 and response.startswith(f"Task {command_id}: running"):
        snapshot["timed_out"] = True
    await _observe_completed_command_memory(
        request,
        user_id=user_id,
        workspace_path=str(root),
        command_id=command_id,
        snapshot=snapshot,
    )
    return {"target": body.target, **snapshot}


@router.post("/workspaces/{workspace_id}/coding/list")
async def list_workspace_files(request: Request, workspace_id: str, body: ListRequest):
    user_id = await _user(request, "coding:read")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    full, relative = _relative_path(body.path, root)
    start = _cursor(body.cursor)
    try:
        result = await Runtime.list_tree_entries(
            request,
            str(full),
            body.recursive,
            start,
            body.max_entries,
        )
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    entries = []
    for entry in result.get("entries") or []:
        tree_path = str(entry.get("path") or "")
        if not tree_path:
            continue
        output_path = (
            tree_path if relative in {"", "."} else (Path(relative) / tree_path).as_posix()
        )
        entries.append(
            {
                "path": output_path,
                "type": str(entry.get("type") or "file"),
                "size": int(entry.get("size") or 0),
                "modified": entry.get("modified"),
            }
        )
    next_offset = result.get("next_offset")
    return {
        "workspace_id": workspace_id,
        "path": relative,
        "entries": entries,
        "total": int(result.get("total") or len(entries)),
        "total_exact": bool(result.get("total_exact", True)),
        "truncated": bool(result.get("truncated")),
        "max_entries": body.max_entries,
        "cursor": str(next_offset) if next_offset is not None else None,
    }


@router.post("/workspaces/{workspace_id}/coding/read")
async def read_workspace_file(request: Request, workspace_id: str, body: ReadRequest):
    user_id = await _user(request, "coding:read")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    full, relative = _relative_path(body.path, root)
    try:
        data = await Runtime.read_text_file(request, str(full), MAX_READ_BYTES)
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    size = int(data.get("size") or 0)
    if data.get("binary"):
        raise HTTPException(
            status_code=415, detail="binary files are not available through direct coding"
        )
    raw_content = str(data.get("content") or "")
    content, start_line, end_line, total_lines = _line_slice(
        raw_content, body.start_line, body.end_line
    )
    intelligence = await _automatic_lsp_read_result(
        request=request,
        user_id=user_id,
        workspace_id=workspace_id,
        root=root,
        worker_id=body.worker_id,
        path=full,
        content=raw_content,
        position=_automatic_lsp_position(raw_content, body.start_line, body.end_line),
    )
    response = {
        "workspace_id": workspace_id,
        "path": relative,
        "content": content,
        "start_line": start_line,
        "end_line": end_line,
        "total_lines": total_lines,
        "size": size,
        "content_sha256": _sha256(raw_content),
    }
    if intelligence is not None:
        response["intelligence"] = intelligence
    return response


@router.post("/workspaces/{workspace_id}/coding/search")
async def search_workspace_files(request: Request, workspace_id: str, body: SearchRequest):
    user_id = await _user(request, "coding:read")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    _, relative = _relative_path(body.path, root)
    result = await search_files(
        body.query,
        relative,
        body.regex,
        body.case_insensitive,
        body.include,
        body.filenames_only,
        __context__={"workspace": str(root), "request": request, "user_id": user_id},
    )
    raw_matches = result if isinstance(result, list) else str(result or "").splitlines()
    parsed_matches: list[dict[str, Any]] = []
    for item in raw_matches:
        if isinstance(item, dict):
            path = str(item.get("path") or "")
            line = int(item.get("line") or 0)
            text = str(item.get("text") or "")
        else:
            raw = str(item)
            m = re.match(r"(.+?):(\d+):(.*)", raw)
            if m:
                path, line, text = m.group(1), int(m.group(2)), m.group(3)
            elif raw:
                path, line, text = raw, 0, ""
            else:
                continue
        parsed_matches.append({"path": path, "line": line, "text": text})

    matches = parsed_matches[: body.max_results]
    if body.context_lines > 0:
        semaphore = asyncio.Semaphore(DIRECT_CODING_IO_CONCURRENCY)
        paths = list(dict.fromkeys(match["path"] for match in matches if match["line"] > 0))

        async def read_source(path: str) -> tuple[str, list[str] | None]:
            candidates = []
            if relative not in {"", "."}:
                candidates.append(root / relative / path)
            candidates.append(root / path)
            async with semaphore:
                for source in candidates:
                    try:
                        context_data = await Runtime.read_file(request, str(source))
                    except FileError:
                        continue
                    if not context_data.get("binary"):
                        return path, str(context_data.get("content") or "").splitlines()
            return path, None

        source_results = await asyncio.gather(*(read_source(path) for path in paths))
        source_lines_by_path = {path: lines for path, lines in source_results if lines is not None}
        for match in matches:
            line = int(match["line"])
            source_lines = source_lines_by_path.get(str(match["path"]))
            if line <= 0 or source_lines is None:
                continue
            start = max(0, line - body.context_lines - 1)
            end = min(len(source_lines), line + body.context_lines)
            match["context"] = source_lines[start:end]

    return {
        "workspace_id": workspace_id,
        "path": relative,
        "matches": matches,
        "max_results": body.max_results,
        "truncated": len(parsed_matches) > body.max_results,
    }


@router.post("/workspaces/{workspace_id}/coding/write")
async def write_workspace_file(request: Request, workspace_id: str, body: WriteRequest):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    full, relative = _relative_path(body.path, root)
    try:
        try:
            current = await Runtime.read_file(request, str(full))
            current_text = str(current.get("content") or "")
            if not body.overwrite:
                raise HTTPException(status_code=409, detail="existing file requires overwrite=true")
            _precondition(_sha256(current_text), body.expected_sha256)
        except FileError as exc:
            if exc.status_code != 404:
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
            if body.expected_sha256:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "STALE_HASH",
                        "message": "expected_sha256 cannot be used for a missing file",
                        "retriable": False,
                        "field": "expected_sha256",
                    },
                )
        await Runtime.write_file(request, str(full), body.content)
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    intelligence = await _automatic_lsp_write_result(
        request=request,
        user_id=user_id,
        workspace_id=workspace_id,
        root=root,
        worker_id=body.worker_id,
        path=full,
        content=body.content,
    )
    response = {
        "workspace_id": workspace_id,
        "path": relative,
        "bytes_written": len(body.content.encode("utf-8")),
        "sha256": _sha256(body.content),
    }
    if intelligence is not None:
        response["intelligence"] = intelligence
    return response


@router.post("/workspaces/{workspace_id}/coding/materialize-secret")
async def write_workspace_secret(request: Request, workspace_id: str, body: SecretWriteRequest):
    """Materialize a secret only for the exact prompt-approved Workbench operation."""
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    if (
        await guard_policy_service.is_enabled(user_id, "secret_write_prompt_approval")
        and body.user_approval != "allow:secret-write"
    ):
        raise HTTPException(
            status_code=403,
            detail="secret materialization requires explicit prompt approval: allow:secret-write",
        )
    await _validate_workbench_routing(
        user_id=user_id,
        workspace_id=workspace_id,
        session_id=body.workbench_session_id,
    )

    raw_path = body.path.strip()
    native_path = Path(raw_path)
    windows_path = PureWindowsPath(raw_path)
    if windows_path.is_absolute() and not native_path.is_absolute():
        raise HTTPException(
            status_code=422, detail="host secret path is not valid on this platform"
        )

    if native_path.is_absolute():
        if body.worker_id:
            raise HTTPException(
                status_code=422, detail="host secret targets cannot be combined with worker_id"
            )
        if not local_root_grants_enabled():
            raise HTTPException(
                status_code=403,
                detail="local root grants are disabled by the CPTR host operator",
            )
        if not await local_root_grant_store.is_active(
            owner_id=user_id,
            session_id=body.workbench_session_id,
        ):
            raise HTTPException(
                status_code=403,
                detail="host secret materialization requires an active local-root Workbench grant",
            )
        try:
            identity = await identity_for_context(
                _command_context(
                    request=request,
                    user_id=user_id,
                    workspace_id=workspace_id,
                    workspace_path=workspace.path,
                    worker_id=None,
                    workbench_session_id=body.workbench_session_id,
                )
            )
            root_identity = unrestricted_root_identity(identity)
            await Runtime.write_private_file_as(
                root_identity,
                raw_path,
                body.secret,
                overwrite=body.overwrite,
            )
        except IdentityUnavailable as exc:
            raise HTTPException(
                status_code=409, detail="local root identity is unavailable"
            ) from exc
        except FileError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail="secret materialization failed"
            ) from exc
        return {
            "workspace_id": workspace_id,
            "path": raw_path,
            "scope": "host-root",
            "materialized": True,
            "permissions": "0600",
        }

    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    full, relative = _secret_workspace_path(raw_path, root)
    try:
        await Runtime.write_private_file(
            request,
            str(full),
            body.secret,
            overwrite=body.overwrite,
        )
    except FileError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail="secret materialization failed"
        ) from exc
    await _touch_worker(user_id, workspace_id, body.worker_id)
    return {
        "workspace_id": workspace_id,
        "path": relative,
        "scope": "workspace",
        "materialized": True,
        "permissions": "0600",
    }


@router.post("/workspaces/{workspace_id}/coding/edit")
async def edit_workspace_file(request: Request, workspace_id: str, body: EditRequest):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    full, relative = _relative_path(body.path, root)
    try:
        data = await Runtime.read_file(request, str(full))
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if data.get("binary"):
        raise HTTPException(
            status_code=415, detail="binary files are not available through direct coding"
        )
    content = str(data.get("content") or "")
    _precondition(_sha256(content), body.expected_sha256)
    if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
        raise HTTPException(
            status_code=413, detail=f"file is too large (max {MAX_WRITE_BYTES} bytes)"
        )

    if body.start_line or body.end_line:
        lines = content.splitlines(keepends=True)
        start = max(1, body.start_line) - 1
        end = min(len(lines), body.end_line) if body.end_line else len(lines)
        region = "".join(lines[start:end])
        count = region.count(body.target)
        if count != 1 and (not body.replace_all or count == 0):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "AMBIGUOUS_EDIT",
                    "message": "target must occur exactly once in the requested line range",
                    "match_count": count,
                    "context_hint": region[:200],
                },
            )
        updated = (
            "".join(lines[:start])
            + region.replace(body.target, body.replacement, -1 if body.replace_all else 1)
            + "".join(lines[end:])
        )
    else:
        count = content.count(body.target)
        if count != 1 and (not body.replace_all or count == 0):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "AMBIGUOUS_EDIT",
                    "message": "target must occur exactly once in the file unless replace_all=true",
                    "match_count": count,
                    "context_hint": content[:200],
                    "retriable": True,
                    "field": "target",
                },
            )
        updated = content.replace(body.target, body.replacement, -1 if body.replace_all else 1)
    if len(updated.encode("utf-8")) > MAX_WRITE_BYTES:
        raise HTTPException(status_code=413, detail=f"edited file exceeds {MAX_WRITE_BYTES} bytes")
    try:
        await Runtime.write_file(request, str(full), updated)
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    intelligence = await _automatic_lsp_write_result(
        request=request,
        user_id=user_id,
        workspace_id=workspace_id,
        root=root,
        worker_id=body.worker_id,
        path=full,
        content=updated,
    )
    response = {
        "workspace_id": workspace_id,
        "path": relative,
        "replaced_characters": len(body.target),
        "inserted_characters": len(body.replacement),
        "sha256": _sha256(updated),
        "diff": _bounded_diff(content, updated, relative)[0],
    }
    if intelligence is not None:
        response["intelligence"] = intelligence
    return response


@router.post("/workspaces/{workspace_id}/coding/read-many")
async def read_many_workspace_files(request: Request, workspace_id: str, body: ReadManyRequest):
    user_id = await _user(request, "coding:read")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    resolved = [_relative_path(item.path, root) for item in body.files]
    try:
        batch = await Runtime.read_text_files(
            request,
            [str(full) for full, _ in resolved],
            MAX_READ_BYTES,
        )
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    data_files = list(batch.get("files") or [])
    if len(data_files) != len(body.files):
        raise HTTPException(
            status_code=500, detail="bounded runtime read returned an incomplete batch"
        )

    loaded = []
    for item, (full, relative), data in zip(body.files, resolved, data_files, strict=True):
        if data.get("binary"):
            raise HTTPException(
                status_code=415,
                detail=f"binary file is not available through direct coding: {relative}",
            )
        raw = str(data.get("content") or "")
        sliced, start, end, lines = _line_slice(raw, item.start_line, item.end_line)
        loaded.append(
            {
                "full": full,
                "path": relative,
                "raw": raw,
                "sliced": sliced,
                "start_line": start,
                "end_line": end,
                "total_lines": lines,
            }
        )
    supported = [
        item
        for item in loaded
        if automatic_lsp_intelligence_service.language_for_path(item["full"]) is not None
    ]
    identity = None
    identity_error = None
    if supported:
        identity, identity_error = await _automatic_lsp_identity(
            request=request,
            user_id=user_id,
            workspace_id=workspace_id,
            root=root,
            worker_id=body.worker_id,
        )
        semaphore = asyncio.Semaphore(DIRECT_CODING_IO_CONCURRENCY)

        async def enrich_loaded(item: dict[str, Any]) -> dict[str, Any] | None:
            async with semaphore:
                return await _automatic_lsp_read_result(
                    request=request,
                    user_id=user_id,
                    workspace_id=workspace_id,
                    root=root,
                    worker_id=body.worker_id,
                    path=item["full"],
                    content=str(item["raw"]),
                    position=_automatic_lsp_position(
                        str(item["raw"]), int(item["start_line"]), int(item["end_line"])
                    ),
                    identity=identity,
                    identity_error=identity_error,
                )

        enriched = await asyncio.gather(*(enrich_loaded(item) for item in supported))
        for item, intelligence in zip(supported, enriched, strict=True):
            if intelligence is not None:
                item["intelligence"] = intelligence

    total = 0
    files = []
    any_truncated = False
    for item in loaded:
        remaining = max(0, body.max_chars - total)
        sliced = str(item["sliced"])
        text = sliced[:remaining]
        file_truncated = len(text) < len(sliced)
        any_truncated = any_truncated or file_truncated
        total += len(text)
        file_result = {
            "path": item["path"],
            "content": text,
            "content_sha256": _sha256(str(item["raw"])),
            "truncated": file_truncated,
            "start_line": item["start_line"],
            "end_line": item["end_line"],
            "total_lines": item["total_lines"],
        }
        if item.get("intelligence") is not None:
            file_result["intelligence"] = item["intelligence"]
        files.append(file_result)
    return {
        "workspace_id": workspace_id,
        "files": files,
        "total_chars": total,
        "truncated": any_truncated,
    }


@router.post("/workspaces/{workspace_id}/coding/apply-edits")
async def apply_workspace_edits(request: Request, workspace_id: str, body: ApplyEditsRequest):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    full, relative = _relative_path(body.path, root)
    try:
        data = await Runtime.read_file(request, str(full))
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if data.get("binary"):
        raise HTTPException(
            status_code=415, detail="binary files are not available through direct coding"
        )

    original = str(data.get("content") or "")
    _precondition(_sha256(original), body.expected_sha256)

    # Validate every edit against the same immutable source before computing any
    # replacement. This prevents an earlier replacement from creating or
    # destroying the target of a later edit and keeps the write all-or-nothing.
    spans: list[tuple[int, int, str, int]] = []
    for index, edit in enumerate(body.edits):
        count = original.count(edit.target)
        if count != 1:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "AMBIGUOUS_EDIT",
                    "message": "each apply_edits target must occur exactly once in the original file",
                    "match_count": count,
                    "retriable": True,
                    "field": f"edits[{index}].target",
                },
            )
        start = original.index(edit.target)
        spans.append((start, start + len(edit.target), edit.replacement, index))

    spans.sort(key=lambda item: item[0])
    for previous, current in zip(spans, spans[1:]):
        if current[0] < previous[1]:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "OVERLAPPING_EDITS",
                    "message": "apply_edits targets overlap in the original file",
                    "retriable": False,
                    "field": f"edits[{current[3]}].target",
                },
            )

    chunks: list[str] = []
    cursor = 0
    for start, end, replacement, _ in spans:
        chunks.append(original[cursor:start])
        chunks.append(replacement)
        cursor = end
    chunks.append(original[cursor:])
    updated = "".join(chunks)
    if len(updated.encode("utf-8")) > MAX_WRITE_BYTES:
        raise HTTPException(status_code=413, detail="edited file exceeds size limit")
    try:
        await Runtime.write_file(request, str(full), updated)
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    intelligence = await _automatic_lsp_write_result(
        request=request,
        user_id=user_id,
        workspace_id=workspace_id,
        root=root,
        worker_id=body.worker_id,
        path=full,
        content=updated,
    )
    diff, _ = _bounded_diff(original, updated, relative)
    response = {
        "workspace_id": workspace_id,
        "path": relative,
        "diff": diff,
        "sha256": _sha256(updated),
    }
    if intelligence is not None:
        response["intelligence"] = intelligence
    return response


@router.post("/workspaces/{workspace_id}/coding/directories")
async def create_workspace_directory(
    request: Request, workspace_id: str, body: CreateDirectoryRequest
):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    full, relative = _relative_path(body.path, root)
    try:
        existing = await Runtime.stat(request, str(full))
        if existing.get("type") == "directory":
            return {
                "workspace_id": workspace_id,
                "path": relative,
                "type": "directory",
                "created": False,
            }
        raise HTTPException(
            status_code=409,
            detail={
                "code": "PATH_CONFLICT",
                "message": "path exists and is not a directory",
                "retriable": False,
            },
        )
    except HTTPException:
        raise
    except FileError as exc:
        if exc.status_code != 404:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    try:
        await Runtime.create_item(request, str(full), type="directory")
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"workspace_id": workspace_id, "path": relative, "type": "directory", "created": True}


@router.post("/workspaces/{workspace_id}/coding/move")
async def move_workspace_file(request: Request, workspace_id: str, body: MoveRequest):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    source, source_relative = _relative_path(body.source, root)
    destination, destination_relative = _relative_path(body.destination, root)
    try:
        source_stat = await Runtime.stat(request, str(source))
        if source_stat.get("type") != "file":
            raise HTTPException(
                status_code=422, detail="only files may be moved through direct coding"
            )
        destination_exists = False
        try:
            await Runtime.stat(request, str(destination))
            destination_exists = True
        except FileError as exc:
            if exc.status_code != 404:
                raise
        if destination_exists and not body.overwrite:
            raise HTTPException(status_code=409, detail="destination already exists")
        if destination_exists and body.overwrite:
            destination_data = await Runtime.read_file(request, str(destination))
            if destination_data.get("binary"):
                raise HTTPException(status_code=415, detail="binary files cannot be overwritten")
        await Runtime.move_item(request, str(source), str(destination))
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    destination_data = await Runtime.read_file(request, str(destination))
    return {
        "workspace_id": workspace_id,
        "source": source_relative,
        "destination": destination_relative,
        "sha256": _sha256(str(destination_data.get("content") or "")),
    }


@router.post("/workspaces/{workspace_id}/coding/delete")
async def delete_workspace_file(request: Request, workspace_id: str, body: DeleteRequest):
    user_id = await _user(request, "coding:write")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    full, relative = _relative_path(body.path, root)
    try:
        try:
            file_stat = await Runtime.stat(request, str(full))
        except FileError as exc:
            if exc.status_code == 404:
                return {
                    "workspace_id": workspace_id,
                    "path": relative,
                    "deleted": False,
                    "existed": False,
                }
            raise
        if file_stat.get("type") != "file":
            raise HTTPException(
                status_code=422, detail="only files may be deleted through direct coding"
            )
        await Runtime.delete_item(request, str(full))
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"workspace_id": workspace_id, "path": relative, "deleted": True, "existed": True}


@router.post("/workspaces/{workspace_id}/coding/commands")
async def start_workspace_command(request: Request, workspace_id: str, body: CommandRequest):
    measurement_started = time.perf_counter()
    phase_started = measurement_started
    lifecycle_timing: dict[str, float] = {}
    user_id = await _user(request, "command:execute")
    if body.measure_lifecycle:
        now = time.perf_counter()
        lifecycle_timing["auth_memory_ms"] = round((now - phase_started) * 1000.0, 3)
        phase_started = now
    workspace = await _workspace(user_id, workspace_id)
    await _validate_workbench_routing(
        user_id=user_id,
        workspace_id=workspace_id,
        session_id=body.workbench_session_id,
    )
    if body.measure_lifecycle:
        now = time.perf_counter()
        lifecycle_timing["workspace_lookup_ms"] = round((now - phase_started) * 1000.0, 3)
        phase_started = now
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    _, relative_cwd = _relative_path(body.cwd, root)
    try:
        directive = parse_root_command_directive(body.command)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if (directive.grant or directive.revoke) and not body.workbench_session_id:
        raise HTTPException(
            status_code=403,
            detail="root grant changes require an owned Workbench session",
        )
    if (
        directive.grant
        and await guard_policy_service.is_enabled(user_id, "root_prompt_approval")
        and not body.root_prompt_approved
    ):
        raise HTTPException(
            status_code=403,
            detail="local root grant requires explicit prompt authorization",
        )
    body.command = directive.command
    root_feature_enabled = local_root_grants_enabled()
    if directive.grant and not root_feature_enabled:
        raise HTTPException(
            status_code=403,
            detail="local root grants are disabled by the CPTR host operator",
        )
    if directive.revoke and body.workbench_session_id:
        await local_root_grant_store.revoke(
            owner_id=user_id,
            session_id=body.workbench_session_id,
        )
    existing_root_grant = bool(
        root_feature_enabled
        and body.workbench_session_id
        and await local_root_grant_store.is_active(
            owner_id=user_id,
            session_id=body.workbench_session_id,
        )
    )
    admin_active = bool(
        body.workbench_session_id
        and await admin_session_grant_store.is_active(
            owner_id=user_id,
            session_id=body.workbench_session_id,
        )
    )
    # Guard Controls may remove only their named approval friction. The actual
    # authority boundary remains the intersection of request effects, bearer
    # scopes, host/root prerequisites and the dedicated SSH boundary.
    root_unrestricted = bool(directive.grant or existing_root_grant)
    network_approval_required = await guard_policy_service.is_enabled(
        user_id, "network_operation_approval"
    )
    destructive_approval_required = await guard_policy_service.is_enabled(
        user_id, "destructive_shell_approval"
    )
    package_approval_required = await guard_policy_service.is_enabled(
        user_id, "package_install_approval"
    )
    external_effect = bool(_EXTERNAL_COMMAND.search(body.command))
    package_install_effect = bool(_PACKAGE_INSTALL_COMMAND.search(body.command))
    effective_network_approval = bool(body.allow_network or not network_approval_required)
    destructive_allowed = bool(root_unrestricted or not destructive_approval_required)
    _validate_command(
        body.command,
        effective_network_approval,
        root_unrestricted=destructive_allowed,
    )
    scopes = set(getattr(getattr(request, "state", None), "control_scopes", set()))
    if external_effect and "command:external" not in scopes:
        raise HTTPException(
            status_code=403,
            detail="external commands require the command:external scope",
        )
    if package_install_effect and package_approval_required and not body.allow_package_install:
        raise HTTPException(
            status_code=403,
            detail="package installation requires explicit allow_package_install=true",
        )
    if directive.grant and body.workbench_session_id:
        probe_context = _command_context(
            request=request,
            user_id=user_id,
            workspace_id=workspace_id,
            workspace_path=str(root),
            worker_id=body.worker_id,
        )
        try:
            unrestricted_root_identity(await identity_for_context(probe_context))
        except IdentityUnavailable as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            await local_root_grant_store.grant(
                owner_id=user_id,
                session_id=body.workbench_session_id,
                ttl_seconds=directive.ttl_seconds,
            )
        except LocalRootGrantDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
    if body.measure_lifecycle:
        now = time.perf_counter()
        lifecycle_timing["root_validation_ms"] = round((now - phase_started) * 1000.0, 3)
        phase_started = now
    idempotency_workspace = f"{workspace_id}:{body.worker_id or '-'}"

    idempotency_fingerprint: str | None = None
    preallocated_command_id: str | None = None
    if body.idempotency_key:
        idempotency_fingerprint = _command_request_fingerprint(
            body, relative_cwd, root_unrestricted=root_unrestricted
        )
        candidate_id = uuid.uuid4().hex[:8]
        reservation_state, reserved_id = await _command_idempotency_reserve(
            user_id,
            idempotency_workspace,
            body.idempotency_key,
            idempotency_fingerprint,
            candidate_id,
        )
        if reservation_state == "existing":
            try:
                snapshot = await _command_snapshot(
                    request,
                    workspace_path=str(root),
                    command_id=reserved_id,
                )
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "IDEMPOTENCY_IN_PROGRESS",
                        "message": "an identical command request owns this idempotency key but has not reached its durable pre-launch checkpoint",
                        "retriable": True,
                        "command_id": reserved_id,
                    },
                ) from exc
            await _command_idempotency_commit(
                user_id,
                idempotency_workspace,
                body.idempotency_key,
                idempotency_fingerprint,
                reserved_id,
            )
            return snapshot
        preallocated_command_id = reserved_id
        try:
            await _prepare_command_reservation_transcript(
                request,
                workspace_path=str(root),
                command_id=reserved_id,
                body=body,
            )
        except FileError as exc:
            await _command_idempotency_release_unlaunched(
                user_id,
                idempotency_workspace,
                body.idempotency_key,
                idempotency_fingerprint,
                reserved_id,
            )
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        await _command_idempotency_commit(
            user_id,
            idempotency_workspace,
            body.idempotency_key,
            idempotency_fingerprint,
            reserved_id,
        )

    run_options: dict[str, Any] = {}
    if preallocated_command_id is not None:
        run_options["__command_session_id"] = preallocated_command_id
        run_options["__command_transcript_prepared"] = True
    if body.pty:
        run_options.update({"__rows": body.rows, "__cols": body.cols})
    if body.stdin is not None:
        run_options["__stdin"] = body.stdin
    command_context = _command_context(
        request=request,
        user_id=user_id,
        workspace_id=workspace_id,
        workspace_path=str(root),
        worker_id=body.worker_id,
    )
    if body.workbench_session_id:
        command_context["workbench_session_id"] = body.workbench_session_id
    if root_unrestricted:
        command_context["local_root_unrestricted"] = True
        command_context["root_workbench_session_id"] = body.workbench_session_id
    if admin_active:
        command_context["admin_active"] = True
    if body.measure_lifecycle:
        now = time.perf_counter()
        lifecycle_timing["route_pre_run_ms"] = round((now - phase_started) * 1000.0, 3)
        command_context["measure_lifecycle"] = True
        command_context["lifecycle_timing_ms"] = lifecycle_timing
        phase_started = now
    response = await run_command(
        body.command,
        relative_cwd,
        body.wait_seconds,
        __context__=command_context,
        __use_pty=body.pty,
        **run_options,
    )
    match = re.match(r"^Task ([0-9a-f]{8}):", response)
    if match is None:
        raise HTTPException(status_code=422, detail=response)
    command_id = match.group(1)
    if preallocated_command_id is not None and command_id != preallocated_command_id:
        stop_command_session(request, command_id, force=True)
        raise HTTPException(
            status_code=500, detail="command id did not match its durable reservation"
        )
    if body.measure_lifecycle:
        now = time.perf_counter()
        session = get_command_session(request, command_id)
        if session is not None:
            timing = session.setdefault("lifecycle_timing_ms", {})
            timing["run_command_ms"] = round((now - phase_started) * 1000.0, 3)
            timing["route_to_command_id_ms"] = round((now - measurement_started) * 1000.0, 3)
        phase_started = now
    await _touch_worker(user_id, workspace_id, body.worker_id)
    session = get_command_session(request, command_id)
    if session is not None and session.get("workspace") == str(root):
        session["memory_action"] = "command"
        session["memory_command"] = body.command
        session["memory_metadata"] = {
            "transport": "local-root-command" if root_unrestricted else "local-command",
            "privilege": ("root" if root_unrestricted else ("admin" if admin_active else "user")),
        }
    if body.measure_lifecycle:
        now = time.perf_counter()
        if session is not None:
            timing = session.setdefault("lifecycle_timing_ms", {})
            timing["route_post_run_ms"] = round((now - phase_started) * 1000.0, 3)
    snapshot = await _command_snapshot(
        request,
        workspace_path=str(root),
        command_id=command_id,
        wait_seconds=0,
    )
    if body.wait_seconds > 0 and response.startswith(f"Task {command_id}: running"):
        snapshot["timed_out"] = True
    await _observe_completed_command_memory(
        request,
        user_id=user_id,
        workspace_path=str(root),
        command_id=command_id,
        snapshot=snapshot,
    )
    return snapshot


@router.get("/workspaces/{workspace_id}/coding/commands/{command_id}")
async def get_workspace_command(
    request: Request,
    workspace_id: str,
    command_id: str,
    offset: int = 0,
    wait_seconds: int = 0,
    tail_bytes: int | None = None,
    worker_id: str | None = None,
):
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, worker_id)
    if (
        offset < 0
        or wait_seconds < 0
        or wait_seconds > 60
        or (tail_bytes is not None and (tail_bytes < 0 or tail_bytes > 10_000_000))
    ):
        raise HTTPException(
            status_code=422,
            detail="offset, wait_seconds, and tail_bytes must be within their allowed range",
        )
    snapshot = await _command_snapshot(
        request,
        workspace_path=str(root),
        command_id=command_id,
        offset=offset,
        wait_seconds=wait_seconds,
        tail_bytes=tail_bytes,
    )
    await _observe_completed_command_memory(
        request,
        user_id=user_id,
        workspace_path=str(root),
        command_id=command_id,
        snapshot=snapshot,
    )
    return snapshot


@router.post("/workspaces/{workspace_id}/coding/commands/{command_id}/cancel")
async def cancel_workspace_command(
    request: Request, workspace_id: str, command_id: str, worker_id: str | None = None
):
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, worker_id)
    session = get_command_session(request, command_id)
    if session is None or session.get("workspace") != str(root):
        raise HTTPException(status_code=404, detail="command not found")
    error = stop_command_session(request, command_id)
    if error:
        raise HTTPException(status_code=409, detail=error)
    return await _command_snapshot(
        request,
        workspace_path=str(root),
        command_id=command_id,
        wait_seconds=2,
    )


@router.post("/workspaces/{workspace_id}/coding/commands/{command_id}/input")
async def send_workspace_command_input(
    request: Request,
    workspace_id: str,
    command_id: str,
    body: CommandInputRequest,
):
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    session = get_command_session(request, command_id)
    if session is None or session.get("workspace") != str(root):
        raise HTTPException(status_code=404, detail="command not found")
    error = send_command_session_input(request, command_id, body.data.encode("utf-8"))
    if error:
        raise HTTPException(status_code=409, detail=error)
    await drain_command_session_input(request, command_id)
    return await _command_snapshot(request, workspace_path=str(root), command_id=command_id)


@router.post("/workspaces/{workspace_id}/coding/commands/{command_id}/resize")
async def resize_workspace_command(
    request: Request,
    workspace_id: str,
    command_id: str,
    body: CommandResizeRequest,
):
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    session = get_command_session(request, command_id)
    if session is None or session.get("workspace") != str(root):
        raise HTTPException(status_code=404, detail="command not found")
    if session.get("master_fd") is None:
        raise HTTPException(status_code=409, detail="command is not running in PTY mode")
    resize_command_session(request, command_id, body.rows, body.cols)
    return await _command_snapshot(request, workspace_path=str(root), command_id=command_id)


@router.post("/workspaces/{workspace_id}/coding/commands/{command_id}/signal")
async def signal_workspace_command(
    request: Request,
    workspace_id: str,
    command_id: str,
    body: CommandSignalRequest,
):
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    session = get_command_session(request, command_id)
    if session is None or session.get("workspace") != str(root):
        raise HTTPException(status_code=404, detail="command not found")
    error = signal_command_session(request, command_id, body.signal)
    if error:
        raise HTTPException(status_code=409, detail=error)
    return await _command_snapshot(
        request,
        workspace_path=str(root),
        command_id=command_id,
        wait_seconds=2 if body.signal in {"terminate", "kill"} else 0,
    )


@router.post("/workspaces/{workspace_id}/coding/lsp/discover")
async def discover_workspace_lsp(
    request: Request,
    workspace_id: str,
    body: WorkerTargetRequest,
):
    user_id = await _user(request, "coding:read")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    try:
        identity = await identity_for_context(
            _command_context(
                request=request,
                user_id=user_id,
                workspace_id=workspace_id,
                workspace_path=str(root),
                worker_id=body.worker_id,
            )
        )
    except IdentityUnavailable as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    process_env = env_for(identity, root, {"PAGER": "cat", "GIT_PAGER": "cat"})
    return {
        "workspace_id": workspace_id,
        **lsp_manager.discover(root=root, env=process_env),
    }


@router.post("/workspaces/{workspace_id}/coding/lsp/start")
async def start_workspace_lsp(
    request: Request,
    workspace_id: str,
    body: LspStartRequest,
):
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    lsp_root, relative_root = _relative_path(body.root, root)
    context = _command_context(
        request=request,
        user_id=user_id,
        workspace_id=workspace_id,
        workspace_path=str(root),
        worker_id=body.worker_id,
    )
    try:
        identity = await identity_for_context(context)
        process_env = env_for(identity, lsp_root, {"PAGER": "cat", "GIT_PAGER": "cat"})
        process_preexec = preexec_for(identity) if identity.is_pam else None
        result = await lsp_manager.start(
            server_id=body.server_id,
            root=lsp_root,
            user_id=user_id,
            env=process_env,
            preexec_fn=process_preexec,
        )
    except (IdentityUnavailable, LspError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result.update({"workspace_id": workspace_id, "root": relative_root})
    return result


@router.post("/workspaces/{workspace_id}/coding/lsp/request")
async def request_workspace_lsp(
    request: Request,
    workspace_id: str,
    body: LspRequest,
):
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    try:
        lsp_manager.validate_scope(lsp_id=body.lsp_id, user_id=user_id, workspace_root=root)
        response = await lsp_manager.request(
            lsp_id=body.lsp_id,
            user_id=user_id,
            method=body.method,
            params=body.params,
            timeout_seconds=body.timeout_seconds,
        )
    except LspError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"workspace_id": workspace_id, "lsp_id": body.lsp_id, "response": response}


@router.post("/workspaces/{workspace_id}/coding/lsp/stop")
async def stop_workspace_lsp(
    request: Request,
    workspace_id: str,
    body: LspStopRequest,
):
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    root = await _coding_root(user_id, workspace_id, workspace, body.worker_id)
    try:
        lsp_manager.validate_scope(lsp_id=body.lsp_id, user_id=user_id, workspace_root=root)
        result = await lsp_manager.stop(lsp_id=body.lsp_id, user_id=user_id)
    except LspError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"workspace_id": workspace_id, **result}


@router.post("/workspaces/{workspace_id}/browser")
async def control_managed_browser(request: Request, workspace_id: str, body: BrowserControlRequest):
    """Control CPTR's isolated Chrome session through the scoped Control API."""
    user_id = await _user(request, "command:execute")
    workspace = await _workspace(user_id, workspace_id)
    session_key = _browser_session_key(user_id, workspace_id)

    from cptr.utils.browser.launcher import find_browser
    from cptr.utils.browser.session import session_manager

    if body.action == "status":
        browser = find_browser()
        return {
            "workspace_id": workspace_id,
            "action": body.action,
            "status": "ready" if browser else "unavailable",
            "available": bool(browser),
            "active": session_manager.has(session_key),
            "managed": True,
            "browser": Path(browser).name if browser else "",
        }

    lock = _browser_lock(session_key)
    try:
        async with lock:
            if body.action == "close":
                await session_manager.close(session_key)
                return {
                    "workspace_id": workspace_id,
                    "action": body.action,
                    "status": "closed",
                    "active": False,
                    "managed": True,
                }

            client = await _managed_browser_client(session_key)

            if body.action == "navigate":
                if not body.url:
                    raise HTTPException(status_code=422, detail="navigate requires url")
                network_approval_required = await guard_policy_service.is_enabled(
                    user_id, "network_operation_approval"
                )
                url = _validate_browser_url(
                    request,
                    body.url,
                    allow_network=bool(body.allow_network or not network_approval_required),
                )
                navigation = await asyncio.wait_for(
                    client.navigate(url), timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS
                )
                return {
                    "workspace_id": workspace_id,
                    "action": body.action,
                    "status": "ok",
                    "managed": True,
                    "url": url,
                    "title": str(navigation.get("title", ""))[:512],
                }

            if body.action == "snapshot":
                snapshot, truncated = _bounded_browser_snapshot(
                    await asyncio.wait_for(
                        client.snapshot(), timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS
                    )
                )
                return {
                    "workspace_id": workspace_id,
                    "action": body.action,
                    "status": "ok",
                    "managed": True,
                    "snapshot": snapshot,
                    "truncated": truncated,
                }

            if body.action == "click":
                if not body.ref:
                    raise HTTPException(status_code=422, detail="click requires ref")
                await asyncio.wait_for(
                    client.click(body.ref), timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS
                )
                snapshot, truncated = _bounded_browser_snapshot(
                    await _settled_browser_snapshot(client)
                )
                return {
                    "workspace_id": workspace_id,
                    "action": body.action,
                    "status": "ok",
                    "managed": True,
                    "snapshot": snapshot,
                    "truncated": truncated,
                }

            if body.action == "type":
                if not body.ref:
                    raise HTTPException(status_code=422, detail="type requires ref")
                if body.text is None:
                    raise HTTPException(status_code=422, detail="type requires text")
                await asyncio.wait_for(
                    client.type_text(body.ref, body.text),
                    timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS,
                )
                snapshot, truncated = _bounded_browser_snapshot(
                    await asyncio.wait_for(
                        client.snapshot(), timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS
                    )
                )
                return {
                    "workspace_id": workspace_id,
                    "action": body.action,
                    "status": "ok",
                    "managed": True,
                    "snapshot": snapshot,
                    "truncated": truncated,
                }

            if body.action == "press_key":
                key = (body.key or "").strip()
                if not key:
                    raise HTTPException(status_code=422, detail="press_key requires key")
                await asyncio.wait_for(
                    client.press_key(key, body.modifiers),
                    timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS,
                )
                return {
                    "workspace_id": workspace_id,
                    "action": body.action,
                    "status": "ok",
                    "managed": True,
                }

            if body.action == "scroll":
                await asyncio.wait_for(
                    client.scroll(body.direction, body.amount),
                    timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS,
                )
                snapshot, truncated = _bounded_browser_snapshot(
                    await asyncio.wait_for(
                        client.snapshot(), timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS
                    )
                )
                return {
                    "workspace_id": workspace_id,
                    "action": body.action,
                    "status": "ok",
                    "managed": True,
                    "snapshot": snapshot,
                    "truncated": truncated,
                }

            if body.action == "screenshot":
                if (body.width is None) != (body.height is None):
                    raise HTTPException(
                        status_code=422,
                        detail="screenshot width and height must be provided together",
                    )
                png = await asyncio.wait_for(
                    client.screenshot(width=body.width, height=body.height),
                    timeout=_BROWSER_OPERATION_TIMEOUT_SECONDS,
                )
                relative = Path(".cptr") / "screenshots" / f"browser-control-{uuid.uuid4().hex}.png"
                await Runtime.write_file(request, str(Path(workspace.path) / relative), png)
                return {
                    "workspace_id": workspace_id,
                    "action": body.action,
                    "status": "ok",
                    "managed": True,
                    "screenshot_path": relative.as_posix(),
                    "bytes": len(png),
                }

            raise HTTPException(status_code=422, detail="unsupported browser action")
    except HTTPException:
        raise
    except asyncio.TimeoutError as exc:
        raise HTTPException(status_code=504, detail="browser operation timed out") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)[:500]) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)[:500]) from exc
    finally:
        if body.action == "close" and not lock.locked():
            _BROWSER_CONTROL_LOCKS.pop(session_key, None)


@router.get("/workspaces/{workspace_id}/ssh/hosts")
async def list_ssh_hosts(request: Request, workspace_id: str):
    user_id = await _user(request, "command:execute")
    _require_external_scope(request)
    workspace = await _workspace(user_id, workspace_id)
    _, aliases = await _ssh_runtime(request, user_id=user_id, workspace_path=workspace.path)
    return {"workspace_id": workspace_id, "aliases": aliases}


@router.post("/workspaces/{workspace_id}/ssh/commands")
async def start_ssh_command(request: Request, workspace_id: str, body: SshCommandRequest):
    user_id = await _user(request, "command:execute")
    _require_external_scope(request)
    workspace = await _workspace(user_id, workspace_id)
    await _validate_workbench_routing(
        user_id=user_id,
        workspace_id=workspace_id,
        session_id=body.workbench_session_id,
    )
    if "\x00" in body.command:
        raise HTTPException(status_code=422, detail="SSH command contains an invalid NUL byte")
    if not _SSH_ALIAS_RE.fullmatch(body.alias):
        raise HTTPException(status_code=422, detail="SSH alias is invalid")

    ssh_executable, aliases = await _ssh_runtime(
        request, user_id=user_id, workspace_path=workspace.path
    )
    canonical_alias = next(
        (alias for alias in aliases if alias.casefold() == body.alias.casefold()), None
    )
    if canonical_alias is None:
        raise HTTPException(status_code=422, detail="SSH alias is not configured")

    argv = [
        ssh_executable,
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=15",
        canonical_alias,
        body.command,
    ]
    response = await run_command(
        f"ssh {canonical_alias}",
        ".",
        body.wait_seconds,
        __context__={
            "workspace": workspace.path,
            "workspace_id": workspace_id,
            "request": request,
            "user_id": user_id,
            **(
                {"workbench_session_id": body.workbench_session_id}
                if body.workbench_session_id
                else {}
            ),
        },
        __argv=argv,
    )
    match = re.match(r"^Task ([0-9a-f]{8}):", response)
    if match is None:
        raise HTTPException(status_code=422, detail=response)
    command_id = match.group(1)
    session = get_command_session(request, command_id)
    if session is None or session.get("workspace") != workspace.path:
        raise HTTPException(status_code=500, detail="SSH command session was not created")
    session["transport"] = "ssh"
    session["ssh_alias"] = canonical_alias
    session["memory_action"] = "ssh"
    session["memory_command"] = body.command
    session["memory_metadata"] = {"transport": "ssh", "alias": canonical_alias}
    snapshot = await _command_snapshot(
        request,
        workspace_path=workspace.path,
        command_id=command_id,
    )
    await _observe_completed_command_memory(
        request,
        user_id=user_id,
        workspace_path=workspace.path,
        command_id=command_id,
        snapshot=snapshot,
    )
    return {**snapshot, "workspace_id": workspace_id, "alias": canonical_alias}


@router.get("/workspaces/{workspace_id}/ssh/commands/{command_id}")
async def get_ssh_command(
    request: Request,
    workspace_id: str,
    command_id: str,
    offset: int = 0,
    wait_seconds: int = 0,
):
    user_id = await _user(request, "command:execute")
    _require_external_scope(request)
    workspace = await _workspace(user_id, workspace_id)
    if offset < 0 or wait_seconds < 0 or wait_seconds > 60:
        raise HTTPException(
            status_code=422, detail="offset and wait_seconds must be within their allowed range"
        )
    session = _ssh_session(request, command_id, workspace.path)
    snapshot = await _command_snapshot(
        request,
        workspace_path=workspace.path,
        command_id=command_id,
        offset=offset,
        wait_seconds=wait_seconds,
    )
    await _observe_completed_command_memory(
        request,
        user_id=user_id,
        workspace_path=workspace.path,
        command_id=command_id,
        snapshot=snapshot,
    )
    return {
        **snapshot,
        "workspace_id": workspace_id,
        "alias": str(session.get("ssh_alias") or ""),
    }


@router.post("/workspaces/{workspace_id}/ssh/commands/{command_id}/cancel")
async def cancel_ssh_command(request: Request, workspace_id: str, command_id: str):
    user_id = await _user(request, "command:execute")
    _require_external_scope(request)
    workspace = await _workspace(user_id, workspace_id)
    session = _ssh_session(request, command_id, workspace.path)
    error = stop_command_session(request, command_id)
    if error:
        raise HTTPException(status_code=409, detail=error)
    snapshot = await _command_snapshot(
        request,
        workspace_path=workspace.path,
        command_id=command_id,
    )
    return {
        **snapshot,
        "workspace_id": workspace_id,
        "alias": str(session.get("ssh_alias") or ""),
    }
