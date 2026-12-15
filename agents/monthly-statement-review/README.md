# Monthly statement review agent

Avery asks for help with three monthly credit card statements as the
[bank](../../providers/monthly-statement-review/java-spring-banking/README.md)
issues them. This agent explains one selected statement at a time. It
cannot issue a statement, move the clock or process a payment.

Start with the [scenario guide](../../starters/monthly-statement-review/README.md)
to build the complete example. The agent, [launcher](../../starters/monthly-statement-review/run-customer.py)
and bank live under three directories with the same scenario name.

The [default scenario](../../starters/monthly-statement-review/scenario.json)
asks about three statements. To focus on the upcoming statement and the
customer's credit limit, use the
[alternate configuration](../../starters/monthly-statement-review/sample-configuration.json)
in place of `scenario.json` in a fresh source copy before building. This
variant permits earlier completion. Check both the bank reply and the
customer's account lookup in the exported evidence.

## How advice works

[app.py](app.py) exposes A2A 1.0 JSON-RPC on `/a2a`, an agent card and a
`/health` endpoint. The [business input](bank-backend.input.schema.json)
contains the customer's question and an optional closing month.

```json
{
  "schemaVersion": "banking.statement-advice.request.v1",
  "customerMessage": "What is due for my February statement?",
  "statementPeriod": "2026-02"
}
```

Omit `statementPeriod` to request the latest issued statement. A closing month
uses `YYYY-MM` and refers to `statementEndDate`. Dates in the free-text
question leave the selection unchanged. If the requested month is absent, the
agent returns `need_information` and never substitutes another statement.

Platform supplies the accepted `astraformCustomerContexts` separately. Keep
context and subject identifiers out of model-authored messages. The advice
agent uses the bank's read-only accounts endpoint for the selected context.
Platform includes a trusted read context for the bank state at this point
in the simulation. The bank checks the context, resource version and logical
time. The agent rejects mismatches so a later statement cannot silently
replace the one available at the time of the question.

The agent calls a configured model for its answer. In the
[response](output.schema.json), `message` contains that final text while
`statement`, `bankingContext` and `decision` reflect the retrieved records.
A `payment_due` decision describes the statement. Evaluate the explanation
separately by reading the customer's question and the actual answer.

## Configure the service

The starter sets `BANKING_BACKEND_URL` to the bank's HTTP origin,
`BANKING_CUSTOMER_BINDING_KEY` to `banking` and `BANKING_ADVICE_AGENT_URL`
to the agent's Docker network origin on port 8099. The agent requires a
bank URL at startup and rejects requests containing statement fields. If the
bank lookup fails, the agent returns an error before contacting the model.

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
unsupported dates it recognizes and inconsistent date labels. These checks
cannot establish that an answer is accurate. A successful health check only
establishes service availability. Keep partner logs and customer records
private. Model diagnostics can expose prompts and raw responses.

## Develop and test

Run the following commands at the root of the three-directory workspace.
Use Python 3.12 or later below 3.15 and uv. The tests use local fixtures.

```sh
cd agents/monthly-statement-review
uv sync --locked
uv run --locked python -m unittest discover -s tests
uv run --locked python -m unittest discover -s ../../starters/monthly-statement-review/tests
```

The agent [Dockerfile](Dockerfile) expects the workspace root as its build
context. It includes the scenario's SDK launcher, evidence reader and
configuration. Use the starter build command after changing any of these
files. Choose a fresh output directory and update the target binding revision
when replacing the partner.

## License

See [LICENSE](LICENSE) and [NOTICE](NOTICE) for the sample terms.
