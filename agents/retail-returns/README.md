# Retail returns agent

This is the shop that answers Avery’s question about returning unopened
headphones. [Run the starter](../../starters/retail-returns/README.md) to try both
delivery dates or compare how customers handle a broken return button.
Use the five supplied profiles or [choose your own](../../starters/retail-returns/README.md#choose-your-customers).
All support interactions and registrations are simulated.

[The agent](retailer.py) receives the customer’s question, the order ID, the item
condition and the simulation time over A2A. It reads the delivery date from
the shop’s own [fictional order](../../providers/retail-returns/order.json).
Under the shop’s policy, delivery is day zero and day 30 is the last eligible day.

## Try your own agent

To try different support logic in the starter, adapt `Retailer.advise` in
[retailer.py](retailer.py). Keep the order lookup and A2A handler in place.
For day 30 and day 31, the
[SDK launcher](../../starters/retail-returns/run-customer.py) expects
the shop to return a `support.return-advice.v1` reply with the original
`orderId`, a Boolean `eligible`, a `nextStep` of `START_RETURN` or
`WINDOW_CLOSED`, and the customer-facing `answer`. It checks eligibility
and the next step against the 30-day policy. Read the wording separately
to catch contradictions.

## Test the shop's AI on the last day

In the [last-day scenario](../../starters/retail-returns/last-day.json),
Astraform simulates the customer. The shop is an independent A2A partner.
Its AI receives every contact, including a simulated call or a request
for a person. The customer supplies their words, channel and intent.
The shop owns the policy, decisions, registration tool and review queue.
Set each customer’s persona and goal in
[`customers.json`](../../starters/retail-returns/customers.json). The shop
responds to the request and does not receive the customer list.

To try your own policy, edit `CASE_POLICY` in [retailer.py](retailer.py).
The AI sees the order, deadline, website outage and a short history of
confirmed actions. It chooses an `action` and drafts an `answer`.

| AI decision | What the shop does |
| --- | --- |
| `ANSWER` | Records the reply without registering a return. |
| `REGISTER` | Checks the customer's authorisation and runs the registration tool. A blocked attempt lets the AI answer or escalate in the same exchange. |
| `ESCALATE` | Queues the request and case context for review. The ticket confirms only that the request was queued. |

Use the [tool settings](../../starters/retail-returns/README.md#compare-shop-conditions)
to change the backend behaviour. The AI learns of a blocked attempt from
the tool result. The sample stores registrations and tickets in SQLite,
separately from the AI's reply. Replaying a completed event returns the
saved reply without another model call.

The `support.return-case.v1` reply includes `orderId`, `contactMethod`,
`intent`, the AI's final `action`, the registration `toolResult`, `answer`,
`registered`, `reference` and `ticket`. For a final `REGISTER` action, the shop
builds `answer` from the actual registration result. The reference in this
reply is the confirmation. The shop sends no follow-up notification.
For `ANSWER` or `ESCALATE`, including after a blocked attempt, the shop
keeps the AI's explanation and adds any confirmed reference or ticket.
A ticket and a registration can coexist if the customer contacts the shop again. The
[outcome checker](../../starters/retail-returns/outcomes.py) compares
the request and receipt with the earlier case history and configured
tool condition. Inspect the actual exchange for misleading advice.

If you already run an A2A 1.0 service, follow
[Connect your agent](https://astraform.ai/docs/connect/) on a separate
Platform installation. That walkthrough uses your endpoint and test
backend. The starter’s shop connections and outcome checks
are specific to this example.
