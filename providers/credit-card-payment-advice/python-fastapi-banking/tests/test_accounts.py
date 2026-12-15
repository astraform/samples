"""Issued statements, account ownership and database persistence."""

from __future__ import annotations

import calendar
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from banking_remote_domain_python.accounts import BankingAccountError, BankingAccountRepository


@pytest.fixture
def bank():
    dsn = os.getenv("BANKING_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set BANKING_TEST_DATABASE_URL to an isolated PostgreSQL test database")
    repository = BankingAccountRepository(dsn, 4)
    context = "persistence-" + uuid.uuid4().hex
    yield repository, context, dsn
    repository.close()
    with psycopg.connect(dsn) as connection:
        for table in ("payment_statement", "payment_account", "payment_customer"):
            connection.execute(f"DELETE FROM {table} WHERE context_ref=%s", (context,))


def seed(account="a-account", history=1):
    statements = []
    for index in range(history):
        year, month = 2026 + (index - history + 1) // 12, (index - history + 1) % 12 + 1
        end = datetime(year, month, calendar.monthrange(year, month)[1], tzinfo=UTC).date()
        statements.append({
            "billId": f"bill-{index:02}", "accountId": account, "currency": "AUD", "closingAmount": "-1200",
            "minimumAmountDue": "48", "statementStartDate": end.replace(day=1).isoformat(),
            "statementEndDate": end.isoformat(), "dueDate": (end + timedelta(days=14)).isoformat(),
        })
    return {
        "logicalTimeEpochMs": 1770249600000,
        "accounts": [{"accountId": account, "name": "Everyday credit", "productCode": "CC001",
                      "balance": "-1200", "currency": "AUD", "limit": "3000"}],
        "statements": statements,
    }


def test_seed_ownership_and_latest_twelve_reads_survive_restart(bank):
    repository, context, dsn = bank
    original = repository.seed(context, "a", seed(history=30))
    repository.seed(context, "b", seed("b-account", history=0))
    with pytest.raises(BankingAccountError, match="identity is already populated"):
        repository.seed(context, "c", seed(history=0))
    changed = seed(history=30)
    changed["accounts"][0]["balance"] = "-500"
    with pytest.raises(BankingAccountError, match="different banking data"):
        repository.seed(context, "a", changed)
    repository.close()
    restarted = BankingAccountRepository(dsn)
    try:
        assert restarted.seed(context, "a", seed(history=30)) == original
        assert [item["billId"] for item in restarted.read(context, "a")["statements"]] == [
            f"bill-{index:02}" for index in range(18, 30)
        ]
        january = restarted.read(context, "a", "2024-01")
        assert [item["billId"] for item in january["statements"]] == ["bill-05"]
        assert january["statementPeriod"] == "2024-01"
        assert restarted.read(context, "a", "9999-12")["statements"] == []
        assert restarted.read(context, "b")["statements"] == []
        with pytest.raises(ValueError, match="YYYY-MM"):
            restarted.read(context, "a", "2026-1")
        with pytest.raises(BankingAccountError, match="not found"):
            restarted.read(context, "c")
    finally:
        restarted.close()


def test_concurrent_seed_replay_and_duplicate_bill_rollback(bank):
    repository, context, _ = bank
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: repository.seed(context, "a", seed()), range(8)))
    assert all(result == results[0] for result in results)
    assert results[0]["statements"] == seed()["statements"]
    with pytest.raises(BankingAccountError, match="identity is already populated"):
        repository.seed(context, "b", seed("b-account"))
    with pytest.raises(BankingAccountError, match="not found"):
        repository.read(context, "b")
    assert repository.seed(context, "b", seed("b-account", history=0))["statements"] == []


@pytest.mark.parametrize("mutate", [
    lambda value: value.update(logicalTimeEpochMs=True),
    lambda value: value["accounts"][0].update(balance="NaN"),
    lambda value: value["statements"][0].update(currency="USD"),
    lambda value: value["statements"][0].update(accountId="other-account"),
    lambda value: value["statements"][0].update(minimumAmountDue="-1"),
    lambda value: value["statements"][0].update(statementEndDate="2026-02-06"),
])
def test_seed_rejects_invalid_or_future_financial_data_before_persistence(bank, mutate):
    repository, context, _ = bank
    request = seed()
    mutate(request)
    with pytest.raises(ValueError):
        repository.seed(context, "a", request)
    with pytest.raises(BankingAccountError, match="not found"):
        repository.read(context, "a")
