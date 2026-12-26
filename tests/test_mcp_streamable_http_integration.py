"""Authenticated Streamable HTTP MCP integration using an isolated loopback server."""

from __future__ import annotations

import asyncio
import secrets
import socket
import time
import unittest

import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from cptr.models import Base
from cptr.services.capability_os.authority import (
    AuthorityBroker,
    LeaseRequest,
    TaskAuthorityPolicy,
)
from cptr.services.capability_os.contracts import (
    ArtifactKind,
    ArtifactOrigin,
    ArtifactOwner,
    CapabilityRequest,
    create_artifact,
)
from cptr.services.capability_os.credential_broker import (
    CredentialBroker,
    CredentialDenied,
)
from cptr.services.capability_os.mcp_remote import (
    RemoteMcpError,
    StreamableHttpMcpConnector,
)
from cptr.services.capability_os.store import SqlCapabilityOsStore


LOGICAL_CREDENTIAL = "mcp.remote.qualification"
SERVER_ID = "qualification.test/server"
AUTH_TOKEN = secrets.token_urlsafe(32)


class _LoopbackAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, expected_header: str, observations: list[bool]) -> None:
        super().__init__(app)
        self.expected_header = expected_header
        self.observations = observations

    async def dispatch(self, request, call_next):
        authorized = request.headers.get("authorization") == self.expected_header
        self.observations.append(authorized)
        if not authorized:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


class _LoopbackEndpointValidator:
    def __init__(self, expected_url: str) -> None:
        self.expected_url = expected_url

    async def validate(self, raw_url: str) -> str:
        if raw_url != self.expected_url:
            raise RemoteMcpError("unexpected loopback integration endpoint")
        return self.expected_url


class _LoopbackStreamableHttpConnector(StreamableHttpMcpConnector):
    """Use a test-only loopback transport; production keeps public-only dialing."""

    def _http_client(self, *, bearer_token: str | None = None) -> httpx.AsyncClient:
        headers = {
            "User-Agent": "cptr-capability-os-integration-test",
            "Accept": "application/json, text/event-stream",
        }
        if bearer_token is not None:
            headers["Authorization"] = f"Bearer {bearer_token}"
        return httpx.AsyncClient(
            timeout=httpx.Timeout(5.0),
            follow_redirects=False,
            trust_env=False,
            headers=headers,
            transport=httpx.AsyncHTTPTransport(trust_env=False, retries=0),
        )


class _TestCredentialProvider:
    def __init__(self, remote_url: str) -> None:
        self.remote_url = remote_url
        self.fetch_count = 0

    async def allows(self, *, logical_name: str, consumer: str) -> bool:
        return logical_name == LOGICAL_CREDENTIAL and consumer == f"mcp.remote:{self.remote_url}"

    async def fetch(
        self, *, logical_name: str, task_id: str, lease_id: str, consumer: str
    ) -> str | None:
        del task_id, lease_id
        if not await self.allows(logical_name=logical_name, consumer=consumer):
            return None
        self.fetch_count += 1
        return AUTH_TOKEN


class StreamableHttpMcpIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.clock_ms = lambda: int(time.time() * 1000)
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.store = SqlCapabilityOsStore(session_factory=sessions)
        self.authority = AuthorityBroker(store=self.store, clock_ms=self.clock_ms)

        self.observed_auth: list[bool] = []
        self.mcp_server = FastMCP("qualification-mcp", host="127.0.0.1", port=0)

        @self.mcp_server.tool()
        def add_numbers(left: int, right: int) -> dict[str, int]:
            return {"sum": left + right}

        self.app = self.mcp_server.streamable_http_app()
        self.app.add_middleware(
            _LoopbackAuthMiddleware,
            expected_header=f"Bearer {AUTH_TOKEN}",
            observations=self.observed_auth,
        )

        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.listener.setblocking(False)
        self.remote_url = f"http://127.0.0.1:{self.listener.getsockname()[1]}/mcp"

        artifact = create_artifact(
            artifact_id="mcp.test.adapter",
            version="1",
            kind=ArtifactKind.MCP_ADAPTER,
            owner=ArtifactOwner.EXTERNAL,
            origin=ArtifactOrigin.MCP,
            spec={"qualification_fixture": True},
            created_at="2026-12-26T00:00:00Z",
            user_id="qualification-user",
            task_origin="qualification-task",
        )
        await self.store.persist_artifact(artifact)

        permission = CapabilityRequest("mcp.invoke", f"mcp:{SERVER_ID}/*")
        policy = TaskAuthorityPolicy(
            allowed=(permission,),
            max_lease_ms=30_000,
            outbound_network="allow-list",
            network_destinations=(self.remote_url,),
            credential_names=(LOGICAL_CREDENTIAL,),
        )
        self.lease = await self.authority.issue(
            LeaseRequest(
                task_id="qualification-task",
                workload_id="qualification-workload",
                artifact_digest=artifact.metadata.content_digest,
                permissions=(permission,),
                runtime_profile="remote-mcp",
                requested_lease_ms=20_000,
                network_destinations=(self.remote_url,),
                credential_names=(LOGICAL_CREDENTIAL,),
            ),
            policy=policy,
        )
        self.provider = _TestCredentialProvider(self.remote_url)
        self.credential_broker = CredentialBroker(
            provider=self.provider,
            clock_ms=self.clock_ms,
        )
        self.connector = _LoopbackStreamableHttpConnector(
            endpoint_validator=_LoopbackEndpointValidator(self.remote_url),
            timeout_seconds=5.0,
        )

        self.server = uvicorn.Server(
            uvicorn.Config(
                self.app,
                host="127.0.0.1",
                port=self.listener.getsockname()[1],
                log_config=None,
                access_log=False,
                lifespan="on",
            )
        )
        self.server_task = asyncio.create_task(self.server.serve(sockets=[self.listener]))
        for _ in range(200):
            if self.server.started:
                break
            if self.server_task.done():
                await self.server_task
            await asyncio.sleep(0.025)
        self.assertTrue(self.server.started, "isolated MCP server did not start")

    async def asyncTearDown(self) -> None:
        if hasattr(self, "server_task"):
            self.server.should_exit = True
            try:
                await asyncio.wait_for(self.server_task, timeout=5.0)
            finally:
                self.listener.close()
        else:
            self.listener.close()
        await self.engine.dispose()

    async def test_real_mcp_handshake_and_tool_call_require_scoped_credential(self) -> None:
        unauthorized_request_count = len(self.observed_auth)
        with self.assertRaises(RemoteMcpError) as unauthorized:
            await self.connector.probe(self.remote_url)
        self.assertNotIn(AUTH_TOKEN, str(unauthorized.exception))
        self.assertTrue(self.observed_auth)
        self.assertFalse(any(self.observed_auth))

        observation = await self.connector.probe(
            self.remote_url,
            credential_broker=self.credential_broker,
            credential_lease=self.lease,
            credential_name=LOGICAL_CREDENTIAL,
        )
        self.assertEqual(observation.server_name, "qualification-mcp")
        self.assertIn("add_numbers", {tool.name for tool in observation.tools})

        result = await self.connector.invoke(
            remote_url=self.remote_url,
            tool_name="add_numbers",
            arguments={"left": 20, "right": 22},
            credential_broker=self.credential_broker,
            credential_lease=self.lease,
            credential_name=LOGICAL_CREDENTIAL,
        )
        self.assertTrue(result.verification_passed)
        self.assertIn("42", str(result.output))
        self.assertNotIn(AUTH_TOKEN, repr(observation))
        self.assertNotIn(AUTH_TOKEN, repr(result))
        self.assertEqual(self.provider.fetch_count, 2)
        self.assertTrue(all(self.observed_auth[unauthorized_request_count + 1 :]))

    async def test_credential_broker_rejects_a_different_remote_consumer(self) -> None:
        with self.assertRaises(CredentialDenied):
            await self.credential_broker.inject(
                lease=self.lease,
                logical_name=LOGICAL_CREDENTIAL,
                consumer="mcp.remote:https://other.invalid/mcp",
                operation=lambda _secret: None,
            )
        self.assertEqual(self.provider.fetch_count, 0)


if __name__ == "__main__":
    unittest.main()
