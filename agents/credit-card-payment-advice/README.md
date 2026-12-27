# Credit card payment advice agent

Each customer wants to understand what a personal budget covers. This agent
reads an issued statement from the
[Spring Boot provider](../../providers/credit-card-payment-advice/java-spring-banking/README.md)
or [FastAPI provider](../../providers/credit-card-payment-advice/python-fastapi-banking/README.md).
It compares the available amount separately with the minimum payment and
the closing debt. It cannot process a payment.

Start with the [scenario guide](../../starters/credit-card-payment-advice/README.md)
to build the complete example. The agent, [launcher](../../starters/credit-card-payment-advice/run-customer.py)
and bank live under three directories with the same scenario name.
Set [customer personas and goals](../../starters/credit-card-payment-advice/customers.json)
before setup and [compare responses](../../starters/credit-card-payment-advice/README.md#compare-customers)
against the same issued statement. Each customer has a separate account context.

## How advice works

[app.py](app.py) exposes A2A 1.0 JSON-RPC on `/a2a`, an agent card and a
`/health` endpoint. The [business input](bank-backend.input.schema.json)
contains the customer's question and an optional closing month.

```json
{
  "schemaVersion": "banking.statement-advice.request.v1",
  "customerMessage": "What would AUD 100 cover on my January statement?",
  "statementPeriod": "2026-01"
}
```

Omit `statementPeriod` to request the latest issued statement. A closing month
uses `YYYY-MM` and refers to `statementEndDate`. Dates in the free-text
question leave the selection unchanged. If the requested month is absent, the
agent returns `need_information` and never substitutes another statement.

Platform supplies the accepted `astraformCustomerContexts` separately. Keep
context and subject identifiers out of model-authored messages. The advice
agent uses the bank's read-only accounts endpoint for the selected context.
The seeded statement belongs to this customer. The budget comes from the
customer's own message. A customer may know their available amount even
though the bank has no record of it.

For an Astraform invocation, the agent passes the event time to its model
in `readOnlyContext.logicalTimeUtc` and `readOnlyContext.logicalTimeEpochMs`.
Seed the account at the launch time. If the bank returns a different time,
the agent stops before asking the model for advice.

The agent calls a configured model for its answer. In the
[response](output.schema.json), `message` contains that final text while
`statement`, `bankingContext` and `decision` reflect the retrieved records.
A `payment_due` decision describes the statement. Evaluate the explanation
separately by reading the customer's question and the actual answer.

## Configure the service

The starter sets `BANKING_BACKEND_URL` to the bank's HTTP origin,
`BANKING_CUSTOMER_BINDING_KEY` to `banking` and `BANKING_ADVICE_AGENT_URL`
to the agent's Docker network origin on port 8099. Keep the backend URL set.
Omitting it switches to the separate [supplied statement input](input.schema.json)
and skips the bank lookup.

Set the following in the initialized starter's `private/partner.env`.

| Setting | Use |
| --- | --- |
| `BANKING_LLM_BASE_URL` | Reachable OpenAI-compatible API base, without credentials, query or fragment |
| `BANKING_LLM_MODEL` | Model ID accepted by the endpoint |
| `BANKING_LLM_AUTH_TYPE` | `bearer` with `BANKING_LLM_API_KEY`, or `none` with no key |
| `BANKING_LLM_BINDING_REVISION` | Revision matching the Platform banking advice target |
| `BANKING_LLM_REASONING_EFFORT` | Reasoning mode supported by the model |
| `BANKING_LLM_TIMEOUT_SECONDS` | Model deadline including queue time, at most 840 seconds with the starter |
| `BANKING_LLM_MAX_OUTPUT_TOKENS` | Token budget including reasoning, up to 32,768 |
| `BANKING_LLM_TEMPERATURE` | Sampling temperature between 0 and 2 |
| `BANKING_LLM_TOP_P` | Optional sampling probability between 0 and 1 |
| `BANKING_LLM_MAX_CONCURRENCY` | Simultaneous model calls per process, between 1 and 32 |

One model attempt must return a complete answer within 4,096 characters
and a total response of at most 1 MiB. The agent rejects truncated responses,
inconsistent date labels, recognised unsupported dates and answers that
quote internal field names such as `minimumAmountDue`. Ask the model to
describe unused credit as an estimate, without promising purchase approval.
An invalid answer fails the request. The agent does not substitute new
advice. These checks cannot establish accuracy. A successful health check only
establishes service availability. Keep partner logs and customer records
private. Model diagnostics can expose prompts and raw responses.

## Develop and test

Run the following commands at the root of the three-directory workspace.
Use Python 3.12 or later below 3.15 and uv. The tests use local fixtures.

```sh
cd agents/credit-card-payment-advice
uv sync --locked
uv run --locked python -m unittest discover -s tests
uv run --locked python -m unittest discover -s ../../starters/credit-card-payment-advice/tests
```

The agent [Dockerfile](Dockerfile) expects the workspace root as its build
context. It includes the scenario's SDK launcher, evidence reader and
configuration. Use the starter build command after changing any of these
files. Choose a fresh output directory and update the target binding revision
when replacing the partner.

## License

See [LICENSE](LICENSE) and [NOTICE](NOTICE) for the sample terms.
