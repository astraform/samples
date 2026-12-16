# Credit card payment advice — FastAPI provider

The [payment starter](../../../starters/credit-card-payment-advice/README.md)
can use this provider to answer [customers’ questions](../../../starters/credit-card-payment-advice/customers.json)
about an issued credit card statement. To select Python, run the build from the directory
containing `starters/`, `agents/` and `providers/`.

```sh
python3 starters/credit-card-payment-advice/build.py --bank python --output ../python-payment
```

Use a new output directory and follow the generated starter’s README with a
fresh [Platform v0.5.2 bundle](https://github.com/astraform/releases/releases/tag/v0.5.2).
Keep the packaged `banking-python` domain ID and matching connections.
Use a fresh starter and Platform directory when switching implementations.

## What the payment starter uses

The launcher seeds a fictional customer, account and issued statement in
the bank’s PostgreSQL database. The bank listens on port `8092` inside
Docker. It serves issued statements and does not schedule new ones.
The customer and [advice agent](../../../agents/credit-card-payment-advice/README.md)
can read the issued records. Neither can make a payment.

| Interface | Access |
| --- | --- |
| `PUT /api/banking/v1/contexts/{contextRef}/customers/{subjectRef}` | Trusted setup tool seeds the records before launch. |
| `GET /api/banking/v1/contexts/{contextRef}/customers/{subjectRef}/accounts` | The adviser reads the customer’s records using the trusted conversation mapping. |
| `/mcp`, tool `get_customer_accounts({})` | The customer reads only the account context supplied by Platform. The tool rejects selector arguments. |

**Keep these routes on a trusted private network.** The service lacks
authentication. Platform supplies `contextRef` and `subjectRef` in
`_meta["astraform.customerContext"]`. This metadata does not authenticate
the caller. Restrict setup and partner APIs to trusted services. Use
fictional data because model inputs and saved evidence can include tool results.

Configure `AI_CHAT_MODEL` in Platform’s `private/model.env` and
`BANKING_LLM_MODEL` in the starter’s `private/partner.env`. The bank
needs no model credentials.

## Run the bank separately

Skip this section for the full starter. To develop the bank directly, use
Python 3.12+, `uv` and Docker with Compose v2. In this module directory,
start PostgreSQL and launch the bank on loopback.

```bash
docker compose -f compose.database.yaml up -d --wait
uv sync --locked
BANKING_BACKEND_ENABLED=true \
BANKING_BACKEND_DATABASE_URL=postgresql://banking:banking@127.0.0.1:5545/banking_python \
  uv run --locked uvicorn banking_remote_domain_python.main:app --host 127.0.0.1 --port 8092
```

The [database configuration](compose.database.yaml) uses a named volume,
database `banking_python` and sample credentials `banking`/`banking`.
If you change `PYTHON_BANKING_DB_HOST_PORT`, update the URL as well.
`BANKING_BACKEND_MAX_POOL_SIZE` defaults to `8`. The backend is off by
default when you launch the service directly. Use a fresh database for this
bank. It stores records in separate `payment_*` tables and leaves existing
banking data untouched. Seed a new context before reading an account.

From a second terminal in this module, use the payment
[scenario](../../../starters/credit-card-payment-advice/scenario.json)
to seed a test account, then read the January statement.

```bash
customer=http://127.0.0.1:8092/api/banking/v1/contexts/bank-trial/customers/customer-a
python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["bankCustomerSeed"]))' \
  < ../../../starters/credit-card-payment-advice/scenario.json |
  curl --fail-with-body -X PUT -H 'Content-Type: application/json' --data-binary @- "$customer"
curl --fail-with-body "$customer/accounts?statementPeriod=2026-01"
```

The January statement has an AUD 48 minimum due on 14 February 2026.
Identical seeds are safe to repeat. Use a new context to change the data.
Unfiltered reads return the latest 12 statements. `statementPeriod=YYYY-MM`
selects the closing month from the full history. An unissued month returns
an empty list. The only supported query parameter is `statementPeriod`.
Use the monthly statement starter for scheduled account changes.
See the [account response schema](src/banking_remote_domain_python/schemas/banking-customer-accounts.v1.schema.json).

### Connect to Platform

The starter configures the MCP and A2A connections. For a manual deployment,
set the bank’s MCP endpoint and the adviser’s A2A target in Platform’s
`private/runtime.properties`. Point the adviser’s `BANKING_BACKEND_URL`
at the same bank. The host-run SDK client uses `ASTRAFORM_API_BASE` with the
Platform origin, normally `http://localhost:8084`, without an `/api` suffix.
Explicit domain IDs require Platform v0.4.0 or later.

For `http://host.docker.internal:8092/mcp`, check that Platform’s container
can reach the service. On Linux, replace the loopback binding with a trusted
interface reachable from the Docker bridge. Finish active runs before
changing connections. Update the affected binding revisions, then recreate
Runtime in the Platform directory before a fresh run.

```sh
./astraform.sh up -d --wait --force-recreate agent-runtime
```

## Tests

From the repository root, use a dedicated test database. Database checks are
skipped when `BANKING_TEST_DATABASE_URL` is unset.

```bash
cd providers/credit-card-payment-advice/python-fastapi-banking
docker compose -f compose.database.yaml up -d --wait
uv sync --locked --extra test
BANKING_TEST_DATABASE_URL=postgresql://banking:banking@127.0.0.1:5545/banking_python \
  uv run --locked --extra test pytest
```
