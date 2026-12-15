"""ASGI entry point for the issued-statement bank."""

import os

from banking_remote_domain_python.accounts import BankingAccountRepository
from banking_remote_domain_python.banking_api import create_app


def open_bank() -> BankingAccountRepository | None:
    if os.getenv("BANKING_BACKEND_ENABLED", "false").lower() != "true":
        return None
    dsn = os.getenv("BANKING_BACKEND_DATABASE_URL", "").strip()
    if not dsn:
        raise ValueError("BANKING_BACKEND_DATABASE_URL is required when the bank backend is enabled")
    return BankingAccountRepository(dsn, max_pool_size=int(os.getenv("BANKING_BACKEND_MAX_POOL_SIZE", "8")))


app = create_app(open_bank)
