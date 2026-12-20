# Monthly statement review provider

This Java service stores each fictional customer’s account in PostgreSQL and issues a statement
when each billing period closes. Follow the [monthly statement starter](../../../starters/monthly-statement-review/README.md)
to run the full simulation. The [advice agent](../../../agents/monthly-statement-review/README.md)
reads the bank’s records and can post confirmed fictional repayments in the
starter. The bank itself needs no model or API key.

## Run the bank on its own

Use Java 21, Maven 3.9+ and Docker with Compose v2. Run these commands in
this directory.
Use fictional records on a trusted machine. The bank API has no authentication.
Keep it private and never connect it to real accounts or payment services.

```sh
mvn -B -ntp clean package
docker compose -f compose.database.yaml up -d --wait
BANKING_BACKEND_ENABLED=true \
BANKING_DB_URL=jdbc:postgresql://127.0.0.1:5546/banking \
ASTRAFORM_NATIVE_SIMULATION_ENABLED=true \
ASTRAFORM_NATIVE_SIMULATION_PROFILE=remote-domain.native-reference-state.v1 \
java -jar target/monthly-statement-bank.jar --server.address=127.0.0.1 --server.port=8098
```

With no configuration the server exposes health checks and leaves the bank
database, MCP tool and statement simulation disabled.

The local database listens on port 5546. The full starter uses a separate
database and connects to the bank on port 8094 inside Docker.

In a second terminal, from the same directory, seed a customer and confirm
that the January statement has not been issued yet.

```sh
base=http://127.0.0.1:8098
curl -fsS "$base/actuator/health"
customer="$base/api/banking/v1/contexts/bank-trial/customers/customer-a"
curl -fsS -X PUT -H 'Content-Type: application/json' \
  --data-binary @examples/customer-a.json "$customer"
curl -fsS "$customer/accounts?statementPeriod=2026-01"
```

The account starts on 15 January. Expect an empty `statements` array.
Reading the account never issues a statement. Repeating the same seed is safe.
Changing an existing seed or assigning its account to another customer returns
HTTP 409. Stop the Java process with Ctrl+C and run
`docker compose -f compose.database.yaml down` to stop PostgreSQL.
The volume retains your records.

## Follow the billing cycle

The starter seeds a fresh customer context and uses the SDK’s
[reference state profile](https://github.com/astraform/contracts/blob/v1.3.0/remote-domain/v1/profiles/native-reference-state/README.md).
The bank closes the previous calendar month on 1 February, 1 March and
1 April 2026 as the simulation advances. At each `credit_card_statement_close`,
only credit cards with at least one cent of debt after rounding receive a
statement. The minimum payment is 4% of that debt, due 14 days after the
period ends. The bank rounds both amounts to the nearest cent, rounding
half a cent up. A one-cent debt therefore has a zero minimum payment.
Retrying the same operation returns its saved outcome.

- The customer can read the opening or most recent statement snapshot using
  `get_customer_accounts({})` at `/mcp`. The trusted binding supplies the customer
  identity. This tool cannot change the account.
- The advice agent uses the [bank API](src/main/resources/openapi/banking-backend.v1.yaml).
  Request `statementPeriod=YYYY-MM` to select a closing month. Omitting it
  returns the latest 12 statements.
- Once a run owns the record, both reads require the current `contextId`,
  `resourceVersion` and `logicalTimeEpochMs`. A stale read fails so the
  customer cannot see a statement from a later point in the run.

## Simulate purchases and repayments

The monthly starter sets `quarterActivity` to `true` in the
[customer seed](src/main/resources/schemas/banking-customer-seed.v1.schema.json).
Use exactly one AUD credit card with a product code starting with `CC`.
The standalone example omits this setting, so it adds no purchases and
accepts no repayments. Use a new customer context to change the setting.

The bank adds AUD 150 of purchases at the February close and AUD 250 at the
March close. It models no interest or fees. A confirmed payment reduces the
live debt immediately. The next statement includes that credit once and
recalculates the minimum. Earlier statements keep their original figures.

The partner agent obtains a separate confirmation for the amount and
statement before calling `POST /repayments` under the customer’s bank URL.
The bank accepts one whole-dollar payment against January’s bill during
February and one against February’s bill during March. The amount cannot
exceed the issued debt or the current debt. A retry with the same amount
and current guard during that month returns the original receipt. A different
amount returns HTTP 409.

Use the guarded `GET /accounts` to check the live balance and posted
`repayments` before retrying. The live balance already includes these
credits. The customer’s read-only snapshot catches up at the next close.
No real funds move.

For a new provider build, check the revision returned by
`GET /api/remote-domain/v1/manifest`. A request pinned to another revision
returns HTTP 412. Use a fresh run when changing the bank implementation.
