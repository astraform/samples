# Credit card payment advice — Spring Boot provider

Each [customer](../../../starters/credit-card-payment-advice/customers.json)
has AUD 100 to put toward an issued credit card statement. The
[payment starter](../../../starters/credit-card-payment-advice/README.md)
uses this provider by default. Follow that guide to run the full example
with [Platform v0.5.2](https://github.com/astraform/releases/releases/tag/v0.5.2).
The starter handles database setup, connections and the customer launch.

## What the payment starter uses

- The launcher seeds a fictional account and an issued January statement
  in the bank’s PostgreSQL database. The packaged provider uses port
  `8094` on its Docker network and domain ID `banking`.
- The customer can read its own account through the `get_customer_accounts`
  MCP tool. The [advice agent](../../../agents/credit-card-payment-advice/README.md)
  reads the same records through the bank’s business API.
- The customer and adviser only read records. They cannot make a payment.
  This bank serves issued records only. The starter uses the Astraform SDK
  to launch the simulation. The bank provides the account API and MCP tool.

Configure `AI_CHAT_MODEL` in Platform’s `private/model.env` and
`BANKING_LLM_MODEL` in the starter’s `private/partner.env`. The bank itself
needs no model credentials.

**Use fictional data on a trusted private network.** These example routes
lack authentication. Restrict the setup and partner APIs to trusted services.
Tool results can appear in model inputs and saved evidence.

## Run the bank separately

Skip these steps when using the starter. To develop the bank directly, use
Java 21, Maven 3.9+ and Docker with Compose v2. From this module directory,
start the database and run the bank on port `8098` for local checks.

```bash
docker compose -f compose.database.yaml up -d --wait
BANKING_BACKEND_ENABLED=true \
BANKING_DB_URL=jdbc:postgresql://localhost:5544/banking \
  mvn -B -ntp spring-boot:run \
    -Dspring-boot.run.arguments="--server.address=127.0.0.1 --server.port=8098"
```

The [database configuration](compose.database.yaml) uses `banking` for
the sample database, username and password. A named volume preserves records
across restarts. For your own database, set `BANKING_DB_URL`,
`BANKING_DB_USERNAME`, `BANKING_DB_PASSWORD` and `BANKING_DB_POOL_SIZE`.
The database backend is off by default when launching the service directly.
Use a fresh database and seed the payment example before reading records.
This version stores its own tables and leaves earlier banking records untouched.

From another terminal in this module, seed two customers.

```bash
curl --fail-with-body -X PUT -H 'Content-Type: application/json' \
  --data-binary @examples/customer-a.json \
  http://127.0.0.1:8098/api/banking/v1/contexts/bank-trial/customers/customer-a
curl --fail-with-body -X PUT -H 'Content-Type: application/json' \
  --data-binary @examples/customer-b.json \
  http://127.0.0.1:8098/api/banking/v1/contexts/bank-trial/customers/customer-b
```

The [first](examples/customer-a.json) and [second](examples/customer-b.json)
customers have different credit limits. Use decimal strings for amounts.
An identical seed returns the existing record. Changing a seed or assigning
an account to another customer returns HTTP 409. Use a fresh context for each
simulation.

Read the January statement through the partner API.

```bash
curl --fail-with-body \
  'http://127.0.0.1:8098/api/banking/v1/contexts/bank-trial/customers/customer-a/accounts?statementPeriod=2026-01'
```

### Statement reads

Without a filter, the bank returns the latest 12 statements across the
customer’s accounts. `statementPeriod=YYYY-MM` selects the closing month
from the full history. Valid years are `0001` through `9999`.

| Result | Meaning |
| --- | --- |
| HTTP 200 with empty `statements` | No statement was issued for that month. Reading does not create one. |
| HTTP 400 | Use only a single optional `statementPeriod` in the query. |
| HTTP 422 | More than 100 statements match. The bank will not return a partial month. |

See the [bank API](src/main/resources/openapi/banking-backend.v1.yaml),
[seed schema](src/main/resources/schemas/banking-customer-seed.v1.schema.json)
and [response schema](src/main/resources/schemas/banking-customer-accounts.v1.schema.json).

### Customer MCP access

The Streamable HTTP endpoint is `/mcp`. The tool accepts only `{}`.
Platform supplies the customer context outside the model’s arguments.

```json
{
  "name": "get_customer_accounts",
  "arguments": {},
  "_meta": {
    "astraform.customerContext": {
      "contextRef": "bank-trial",
      "subjectRef": "customer-a"
    }
  }
}
```

A missing binding or model-supplied selector fails. Customer context is a
trusted caller assertion. It provides no authentication. The partner API
can read different customers, so the adviser must select the customer from
its trusted conversation mapping. Never grant a model direct access to
the setup or partner APIs.

## Connect to Astraform

The starter creates MCP and A2A connections automatically. For a manually
hosted bank, use a private interface reachable from Platform’s container.
The loopback address used for local checks may be unreachable from Docker.
On Linux, check access from the Docker bridge.

For a bank on host port `8098`, add the following settings to the extracted
Platform bundle’s `private/runtime.properties`. Preserve existing connections.

```properties
simulation.event.runtime.mcp.bindings.banking.endpoint=http://host.docker.internal:8098/mcp
simulation.event.runtime.mcp.bindings.banking.binding-revision=java-bank-mcp-v1
simulation.event.runtime.mcp.bindings.banking.allowed-tool-names=get_customer_accounts
simulation.event.runtime.mcp.bindings.banking.allow-insecure-http=true
```

Allow cleartext HTTP only on a trusted network. Configure the adviser’s
`BANKING_BACKEND_URL` to reach the same bank. Follow the
[starter guide](../../../starters/credit-card-payment-advice/README.md)
for the separate A2A target. A host-run SDK client uses the Platform origin,
normally `http://localhost:8084`. Explicit domain IDs require Platform
v0.4.0 or later.

Finish active runs before changing connections. Update affected binding
revisions and recreate Runtime from the Platform directory before a fresh run.

```sh
./astraform.sh up -d --wait --force-recreate agent-runtime
```

## Test and build

Run `mvn -B -ntp test` in this module. From the directory containing
`providers/`, build the standalone image with

```bash
docker build -f providers/credit-card-payment-advice/java-spring-banking/Dockerfile -t astraform/credit-card-payment-advice-java:local .
```
