from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import Mock

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from banking_remote_domain_python.accounts import BankingAccountError, BankingAccountRepository
from banking_remote_domain_python.banking_api import create_app
from banking_remote_domain_python.main import app


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def account_view():
    return {
        "contextRef": "demo", "subjectRef": "customer-a", "version": 1,
        "logicalTimeEpochMs": 1770249600000,
        "accounts": [{
            "accountId": "customer-a-credit", "name": "Credit card", "productCode": "CC001",
            "balance": "-1200", "currency": "AUD", "limit": "5000", "currentMinPayment": "48",
        }],
        "statements": [{
            "billId": "january", "accountId": "customer-a-credit", "closingAmount": "-1200",
            "currency": "AUD", "minimumAmountDue": "48", "statementStartDate": "2026-01-01",
            "statementEndDate": "2026-01-31", "dueDate": "2026-02-14",
        }],
    }


@asynccontextmanager
async def bank_client(application):
    async with application.router.lifespan_context(application):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://bank") as client:
            yield client


@asynccontextmanager
async def mcp_session(application):
    async with bank_client(application) as client:
        async with streamable_http_client("http://bank/mcp", http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


@pytest.mark.anyio
async def test_bank_rest_enforces_issued_statement_scope(account_view):
    bank = Mock(spec=BankingAccountRepository)
    bank.seed.return_value = account_view
    bank.read.return_value = {**account_view, "statementPeriod": "2026-01"}
    path = "/api/banking/v1/contexts/demo/customers/customer-a"
    seed = {key: account_view[key] for key in ("logicalTimeEpochMs", "accounts", "statements")}
    async with bank_client(create_app(lambda: bank)) as client:
        assert (await client.put(path, json=seed)).json() == account_view
        result = await client.get(path + "/accounts", params={"statementPeriod": "2026-01"})
        assert result.status_code == 200
        assert result.json()["statementPeriod"] == "2026-01"
        bank.seed.assert_called_once_with("demo", "customer-a", seed)
        bank.read.assert_called_once_with("demo", "customer-a", "2026-01")

        for query in ("contextId=a", "contextId=a&resourceVersion=1&logicalTimeEpochMs=1",
                      "readContext=bad", "statementPeriod=2026-01&statementPeriod=2026-02"):
            assert (await client.get(path + "/accounts?" + query)).status_code == 400
        bank.read.assert_called_once()
        bank.seed.side_effect = BankingAccountError(409, "Customer is already populated")
        assert (await client.put(path, json=seed)).status_code == 409
        bank.read.side_effect = ValueError("Invalid statementPeriod")
        assert (await client.get(path + "/accounts", params={"statementPeriod": "2026-13"})).status_code == 400
        for route in ("/api/products", "/api/remote-domain/v1/manifest"):
            assert (await client.get(route)).status_code == 404
    bank.close.assert_called_once()


@pytest.mark.anyio
async def test_rejects_invalid_or_oversize_seed_before_writing():
    bank = Mock(spec=BankingAccountRepository)
    path = "/api/banking/v1/contexts/demo/customers/customer-a"
    async with bank_client(create_app(lambda: bank)) as client:
        for content in (b"[]", b"not JSON", b'{"balance":NaN}'):
            assert (await client.put(path, content=content)).status_code == 400
        assert (await client.put(path, content=b" " * (4 * 1024 * 1024 + 1))).status_code == 413
    bank.seed.assert_not_called()


@pytest.mark.anyio
async def test_official_mcp_client_discovers_and_uses_only_trusted_customer_context(account_view):
    bank = Mock(spec=BankingAccountRepository)
    bank.read.return_value = account_view
    guard = {"contextId": "native-demo", "resourceVersion": 1, "logicalTimeEpochMs": account_view["logicalTimeEpochMs"]}
    binding = {"contextRef": "demo", "subjectRef": "customer-a"}

    async with mcp_session(create_app(lambda: bank)) as session:
        tools = (await session.list_tools()).tools
        assert [tool.name for tool in tools] == ["get_customer_accounts"]
        assert tools[0].inputSchema == {"type": "object", "properties": {}, "additionalProperties": False}
        assert tools[0].annotations.readOnlyHint is True
        assert tools[0].annotations.destructiveHint is False
        assert tools[0].outputSchema["properties"]["statements"]["maxItems"] == 100
        result = await session.call_tool("get_customer_accounts", {}, meta={"astraform.customerContext": binding})
        assert not result.isError
        assert result.structuredContent == account_view
        bank.read.assert_called_once_with("demo", "customer-a")

        for arguments, meta in [
            ({"subjectRef": "customer-b"}, {"astraform.customerContext": binding}),
            ({"accountId": "customer-b-credit"}, {"astraform.customerContext": binding}),
            ({}, {}),
            ({}, {"astraform.customerContext": {**binding, "accountId": "customer-b-credit"}}),
            ({}, {"astraform.customerContext": {**binding, "readContext": None}}),
            ({}, {"astraform.customerContext": {**binding, "readContext": guard}}),
        ]:
            rejected = await session.call_tool("get_customer_accounts", arguments, meta=meta)
            assert rejected.isError
            assert rejected.structuredContent is None
        bank.read.assert_called_once()

        bank.read.side_effect = BankingAccountError(404, "Banking customer context not found")
        missing = await session.call_tool("get_customer_accounts", {}, meta={"astraform.customerContext": binding})
        assert missing.isError
        assert "not found" in missing.content[0].text


@pytest.mark.anyio
async def test_unconfigured_bank_does_not_expose_read_or_mcp_transport(monkeypatch):
    monkeypatch.delenv("BANKING_BACKEND_ENABLED", raising=False)
    async with bank_client(app) as client:
        assert (await client.get("/actuator/health")).json() == {"status": "UP"}
        assert (await client.put("/api/banking/v1/contexts/demo/customers/customer-a", json={})).status_code == 404
        assert (await client.get("/api/banking/v1/contexts/demo/customers/customer-a/accounts")).status_code == 404
        assert (await client.post("/mcp", json={})).status_code == 404
