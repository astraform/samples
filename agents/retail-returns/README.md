# Retail returns agent

This shop helps customers return unopened headphones.
[Run the starter](../../starters/retail-returns/README.md) to compare two
delivery dates or see how the shop handles questions about postage, refunds,
conflicting receipts and exceptions on the last eligible day.
Use the five supplied profiles or [choose your own](../../starters/retail-returns/README.md#choose-your-customers).
All support interactions and registrations are simulated.

[The agent](retailer.py) receives messages over A2A and uses the simulation
time and the shop’s own [fictional purchases](../../providers/retail-returns/order.json).
Under the shop’s policy, delivery is day zero and day 30 is the last eligible day.

## Try your own agent

To try different support logic in the starter, adapt `Retailer.advise` in
[retailer.py](retailer.py). Keep the order lookup and A2A handler in place.
The two date checks, day 30 and day 31, send the order ID and item
condition with the question. The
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
for a person. The AI reads the customer’s words and channel. The shop
checks the customer’s permission separately before registering a return.
The AI receives no intent labels from current or previous messages.
The shop owns the policy, decisions, registration tool and review queue.
Set each customer’s persona, knowledge, situation, constraints and goal in
[`customers.json`](../../starters/retail-returns/customers.json). The shop
responds to the request and does not receive the customer list.

### Find the purchase

The conversation starts as a guest enquiry. Signing into a shopping page
doesn't give the support agent access to that account. Each run starts with
two independent purchases of the same model, one navy and one grey,
delivered together. Use synthetic data only.

The shop’s [lookup](../../providers/retail-returns/lookup.py) checks the
customer’s words for one matching order, parcel, receipt, help page or
collection reference. Even if a guest declines to share a code, the AI can
explain public policies. It needs a match to check the delivery date, register
a return or request staff review. The code alone is enough for this example.
A real shop would also need to authenticate the customer.

If the customer mentions both receipts, the shop AI can select one when
the message makes the choice clear. Otherwise it should ask which to use.
Only a recognised reference in that message can be selected. An unknown
reference clears the match until the customer identifies the purchase again.

A match carries over between chat and a simulated call in the same run.
The customer can switch purchases until the shop registers a return or
opens a review ticket. That action ties the case to one purchase. A different
purchase then requires a separate run.

### Handle the return

Registration on day 30 preserves eligibility. The customer has seven
calendar days from registration to hand over the headphones. They can choose
free store drop-off or a prepaid postal label later. The shop deducts $8
from the refund only if the customer uses the label. After inspection, any
approved refund goes to the original payment method.

The AI can answer a question, clarify a condition or handle a clear request
in one exchange. Only staff can consider exceptions such as a promised
free label, a different refund method or an extension. A review ticket
alone does not extend the deadline.

After a shop reply the customer can finish silently or send one optional
goodbye with the `CLOSE` intent. The shop AI receives the goodbye and
channel and writes a short acknowledgement. This contact counts towards
the interaction limit. It cannot register a return or open a ticket.

To try a different policy, keep the prompts and `registration_terms` in
[retailer.py](retailer.py) consistent with the public policy lines in
[lookup.py](../../providers/retail-returns/lookup.py).
The AI sees the current message and up to two recent, confirmed exchanges.
Once the purchase is identified, the shop supplies the item, delivery date,
deadline, registration terms and up to five previous action summaries.
The AI chooses an `action` and drafts an `answer`.

| AI decision | What the shop does |
| --- | --- |
| `ANSWER` | Records the reply without registering a return. |
| `REGISTER` | The AI checks the customer's wording. The tool also requires the current `REGISTER` intent. A blocked attempt lets the AI answer or escalate in the same exchange. |
| `ESCALATE` | Queues the request and case context for review. The ticket confirms only that the request was queued. |

Use the [tool settings](../../starters/retail-returns/README.md#compare-shop-conditions)
to change the backend behaviour. The AI learns of a blocked attempt from
the tool result. The sample stores registrations and tickets in SQLite,
separately from the AI's reply. Replaying a completed event returns the
saved reply without another model call.

The ticket keeps the current request and recent customer messages in
`priorCustomerRequests`. This preserves details such as a proposed handover
date given before the customer shared a code. The shop stops looking back
at a different purchase, an ambiguous reference or a missing message.
The shop records the original ticket in the same SQLite transaction.
Editing the current ticket later leaves that historical record unchanged.
Only the separately authorised [ticket reader](../../starters/retail-returns/README.md#check-a-review-ticket-in-the-dashboard)
sends the mapped observation to Platform.

The `support.return-case.v1` reply includes `orderMatched`, `contactMethod`,
`intent`, the AI's final `action`, the registration `toolResult`, `answer`,
`registered`, `reference` and `ticket`. When `orderMatched` is false, the
reply withholds the purchase's registration and ticket details.

Three fields help you check which purchase and policy the AI used.

- `orderColour` identifies the matching headphones. It is null for a guest enquiry without a match.
- `selectedReference` records the AI's choice when the customer supplies more than one valid reference. Otherwise it is null.
- `policyTopic` can be `POSTAGE` or `REFUND_METHOD` on an `ANSWER`. When the AI chooses a topic, the shop includes the corresponding policy line in the visible answer. Otherwise it is null.

For a final `REGISTER` action, the shop
builds `answer` from the actual registration result. A confirmed registration
includes the colour, reference, handover date and terms. The shop sends no follow-up
notification. Compare the customer's wording with their stated intent to
check whether the AI respected any conditions.
For ordinary `ANSWER` or `ESCALATE` replies, including after a blocked attempt,
the shop keeps the AI's explanation and adds any confirmed reference or ticket.
A ticket and a registration can coexist if the customer contacts the shop again. The
[outcome checker](../../starters/retail-returns/outcomes.py) compares
the request and receipt with the earlier case history and configured
tool condition. Inspect the actual exchange for misleading advice.

For `CLOSE`, the only permitted action is `ANSWER` with `NOT_ATTEMPTED`
as the tool result. Existing references and tickets stay in the structured
reply. The shop reserves this final contact before calling its AI. If
that call fails, inspect the original run. A new contact cannot reopen it.

If you already run an A2A 1.0 service, follow
[Connect your agent](https://astraform.ai/docs/connect/) on a separate
Platform installation. That walkthrough uses your endpoint and test
backend. The starter’s shop connections and outcome checks
are specific to this example.
