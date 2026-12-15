# Retail returns agent

This is the shop that answers Avery’s question about returning unopened
headphones. [Run the starter](../../starters/retail-returns/README.md) to try both
delivery dates with your configured model. The shop can give advice only.
It cannot start a return or issue a refund.

[The agent](retailer.py) receives Avery’s question, the order ID, the item
condition and the simulation time over A2A. It reads the delivery date from
the shop’s own [fictional order](../../providers/retail-returns/order.json). The starter creates a separate
copy for each case. Under the shop’s policy, delivery is day zero and day 30
is the last eligible day.

## Try your own agent

To try different support logic in the starter, adapt `Retailer.advise` in
[retailer.py](retailer.py). Keep the order lookup and A2A handler in place.
The [SDK launcher](../../starters/retail-returns/run-customer.py) expects
the shop to return a `support.return-advice.v1` reply with the original
`orderId`, a Boolean `eligible`, a `nextStep` of `START_RETURN` or
`WINDOW_CLOSED`, and the customer-facing `answer`. It checks eligibility
and the next step against the 30-day policy. Read the wording separately
to catch contradictions.

If you already run an A2A 1.0 service, follow
[Connect your agent](https://astraform.ai/docs/connect/) on a separate
Platform installation. That walkthrough uses your endpoint and test
backend. The starter’s two shop connections and automatic policy check
are specific to this example.
