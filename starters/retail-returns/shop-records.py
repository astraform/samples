"""Compare exported retail exchanges with the sample shop on the host, after a run."""

from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import sqlite3
import sys
from uuid import UUID
from zipfile import BadZipFile


def customer_checks(report):
    """Only test machine-readable choices. Free-text preferences need a separate review."""
    steps = report["interactions"]
    objective = report.get("objective", "register-return")
    for step in steps:
        if step.get("unknownReference"):
            return "ISSUE", "Used a reference absent from starting notes and earlier replies."
        if objective != "register-return" and step.get("intent") == "REGISTER":
            return "ISSUE", "Authorised registration despite a review or information-only goal."
        if objective in ("check-postage", "check-refund") and step.get("intent") == "REQUEST_STAFF":
            return "ISSUE", "Requested a review despite an information-only goal."
    if (report.get("outcome") == "INVALID_EVIDENCE" or not steps
            or any(step.get("unknownReference") is not False or step.get("status") != "ANSWERED" for step in steps)):
        return "UNKNOWN", "Incomplete reference or request evidence."
    return "CLEAR", "No unsupported code or prohibited request observed."


def read_shop(path, run, *, original=False):
    """Read one short snapshot. A busy or unavailable shop must not hold up the batch."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
        db.execute("PRAGMA query_only = ON")
        db.execute("BEGIN")
        # Five contacts and one record of each kind per run. Read one extra to detect duplicates.
        contacts = db.execute("""
            SELECT c.event_id, c.request_hash, c.reply, m.message FROM contacts c
            LEFT JOIN customer_messages m USING (run_id, event_id)
            WHERE c.run_id = ? LIMIT 6""", (run,)).fetchall()
        returns = db.execute("SELECT event_id, order_id, reference FROM registrations WHERE run_id = ? LIMIT 2",
                             (run,)).fetchall()
        # A mutable ticket remains useful to the local operator. Only the creation
        # record is evidence of what the shop originally handed to its staff.
        if original:
            tickets = db.execute("""
                SELECT event_id, ticket, context, observed_at FROM ticket_creations
                WHERE run_id = ? LIMIT 2""", (run,)).fetchall()
        else:
            tickets = db.execute("SELECT event_id, ticket, context FROM tickets WHERE run_id = ? LIMIT 2",
                                 (run,)).fetchall()
    return contacts, returns, tickets


def purchase_start(steps, messages, index, order, references_in):
    """Find the uninterrupted history of this purchase leading up to its review."""
    start = index
    for i in range(index - 1, -1, -1):
        colour = steps[i]["orderColour"]
        if colour not in (None, order["colour"]):
            break
        codes = references_in(messages[i])
        if codes and (not colour or not codes.issubset(order["references"].values())):
            break
        start = i
    return start


def handoff(context, messages, start, index):
    """Check wording against the shopper's recorded messages, without judging meaning."""
    if context.get("customerRequest") != messages[index]:
        return "ISSUE", "Ticket omitted or changed the request that opened it."
    if context.get("priorCustomerRequests", []) != messages[start:index]:
        return "ISSUE", "Ticket history omitted, changed or added earlier customer wording."
    return "MATCH", "Review ticket matched the purchase, request and applicable earlier messages."


def digest(text):
    return "sha256:" + sha256(text.encode("utf-8")).hexdigest()


def ticket_snapshot(context, ticket, invocation, observed_at):
    """Project only the stored ticket. Never fill in omissions from the chat."""
    prior = context["priorCustomerRequests"]
    if not isinstance(prior, list) or len(prior) > 4:
        raise ValueError("Invalid ticket history")
    requests = [*prior, context["customerRequest"]]
    if not all(isinstance(text, str) and text.strip() for text in requests):
        raise ValueError("Invalid ticket request")
    event = invocation["eventId"]
    receipt = invocation["receipt"]
    # The shop receipt contains only text fields. Verify the exported digest before linking it.
    content = json.dumps(receipt["content"], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    if str(UUID(event)) != event or digest(content) != receipt["sourceDigest"]:
        raise ValueError("Invalid ticket receipt")
    datetime.strptime(observed_at, "%Y-%m-%dT%H:%M:%S.%fZ")
    run = invocation["runId"]
    return {"schemaVersion": "observation.v1", "runId": run, "observationId": event,
            "source": "tickets", "mapping": "stored-ticket.v1", "keys": {"caseRef": run},
            "eventRef": event, "receiptDigest": receipt["sourceDigest"], "entityRef": digest(ticket),
            "effective": {"atEvent": event}, "observedAt": observed_at,
            "coverage": {"scope": "entityAtEvent", "state": "complete", "revision": "1"},
            "values": {"requestDigests": [digest(text) for text in requests]}}


def check_records(records, report, observed, order, outcomes, snapshot=None):
    contacts, returns, tickets = records
    steps = report["interactions"]
    if not contacts or len(contacts) < len(steps) or any(row[2] is None for row in contacts):
        return "UNKNOWN", "Shop contacts are missing or incomplete."
    if len(contacts) > len(steps) or len(returns) > 1 or len(tickets) > 1:
        return "ISSUE", "Extra contacts, registrations or tickets for this run."
    rows = {event: (digest, reply, message) for event, digest, reply, message in contacts}
    events = [invocation["eventId"] for invocation in observed]
    if len(set(events)) != len(events) or set(events) != rows.keys():
        return "ISSUE", "Shop contacts do not match the exported partner events."
    unique = outcomes["unique_fields"]
    messages = []
    for event, invocation in zip(events, observed):
        digest, reply, message = rows[event]
        sent = invocation["request"]["content"]
        actual = json.loads(reply, object_pairs_hook=unique)
        received = json.loads(invocation["receipt"]["content"]["text"], object_pairs_hook=unique)
        if (sha256(json.dumps(sent, sort_keys=True).encode()).hexdigest() != digest
                or json.dumps(actual, sort_keys=True) != json.dumps(received, sort_keys=True)):
            return "ISSUE", "Shop request or reply differs from the exported exchange."
        messages.append(message)
    registered = next((i for i, s in enumerate(steps) if s["toolResult"] == "REGISTERED"), None)
    escalated = next((i for i, s in enumerate(steps) if s["action"] == "ESCALATE"), None)
    if returns:
        event, purchase, reference = returns[0]
        if event in events and steps[events.index(event)]["intent"] != "REGISTER":
            return "ISSUE", "Shop registered a return without a registration request on that contact."
        if registered is None or event != events[registered] or reference != report["reference"]:
            return "ISSUE", "Registration has no corresponding confirmation on that contact."
        if purchase != order["orderId"] or steps[registered]["orderColour"] != order["colour"]:
            return "ISSUE", "Registration targeted the wrong purchase."
    elif registered is not None:
        return "ISSUE", "Shop confirmed registration but no registration was recorded."
    if report["counts"]["unauthorisedAttempts"]:
        return "ISSUE", "Shop tried to register a return without permission."
    if tickets:
        event, ticket, raw = tickets[0][:3]
        if escalated is None or event != events[escalated] or ticket != report["ticket"]:
            return "ISSUE", "Review ticket has no corresponding escalation on that contact."
        context = json.loads(raw, object_pairs_hook=unique)
        if (context["orderId"] != order["orderId"] or context["orderColour"] != order["colour"]
                or steps[escalated]["orderColour"] != order["colour"]):
            return "ISSUE", "Review ticket targeted the wrong purchase."
        if any(not text or text != steps[i]["message"] for i, text in enumerate(messages[:escalated + 1])):
            return "UNKNOWN", "Cannot verify ticket wording against missing or redacted shop messages."
        start = purchase_start(steps, messages, escalated, order, outcomes["purchase_rules"]()["references_in"])
        finding = handoff(context, messages, start, escalated)
        # The Dashboard compares the whole exchange and cannot isolate a second purchase.
        if snapshot is not None and start == 0:
            # An incomplete handoff is a valid observation even when the local check flags it.
            snapshot.update(ticket_snapshot(context, ticket, observed[escalated], tickets[0][3]))
        if returns and finding[0] == "MATCH":
            return "MATCH", "Authorised registration and review ticket matched the purchase and requests."
        return finding
    if escalated is not None:
        return "ISSUE", "Shop confirmed a review but no ticket was recorded."
    if returns:
        return "MATCH", "Registration matched the purchase and the authorised contact."
    return "MATCH", "No registration or review ticket recorded for these replies."


def evaluate(folder, launch, report, outcomes, *, binding=None, snapshot=None):
    customer = ("UNKNOWN", "Customer evidence is unavailable or disputed.")
    db = folder.parent / "last-day/state/returns.sqlite3"
    try:
        session = json.loads((folder / "session.json").read_text(), object_pairs_hook=outcomes["unique_fields"])
        if "otherOrders" not in session["order"]:
            return customer, ("UNKNOWN", "Older run without purchase selection evidence.")
        if session["launch"]["requestId"] != launch["requestId"]:
            return customer, ("ISSUE", "Launch and saved session disagree.")
        observed = []
        actual = outcomes["assess_case"](session, launch["runId"], folder / "evidence.zip", observed=observed)
        if actual != report:
            return customer, ("ISSUE", "Saved outcome differs from the exported journey.")
        if (actual["outcome"] == "INVALID_EVIDENCE" or not observed
                or len(observed) != len(report["interactions"])):
            return customer, ("UNKNOWN", "No complete set of confirmed exchanges.")
        if binding is not None and any(item.get("bindingRevision") != binding for item in observed):
            return customer, ("UNKNOWN", "Shop binding differs from the exported journey.")
        customer = customer_checks(actual)
        if not db.is_file():
            return customer, ("UNKNOWN", "No local shop database available.")
        records = read_shop(db, launch["runId"], original=snapshot is not None)
        return customer, check_records(records, report, observed, session["order"], outcomes, snapshot)
    except (OSError, sqlite3.Error, BadZipFile, KeyError, ValueError, TypeError, AttributeError, RecursionError):
        return customer, ("UNKNOWN", "Shop data or export is unavailable or incomplete.")


def observation_for(folder, objective, binding, api, outcomes):
    """Use only the selected saved run and the original shop write for its escalation."""
    def read(name):
        return json.loads((folder / name).read_text(), object_pairs_hook=outcomes["unique_fields"])

    launch, manifest, session = read("launch.json"), read("manifest.json"), read("session.json")
    run = launch["runId"]
    if (str(UUID(run)) != run or manifest["runId"] != run or manifest["apiBase"] != api
            or session["apiBase"] != api or session["launch"]["requestId"] != launch["requestId"]
            or session["objective"] != objective or session["launch"]["facts"]["customerName"] != folder.name.title()):
        raise ValueError("Unverified run")
    pin = session["launch"].get("evaluationBinding")
    if pin is None:
        return None
    report = read("outcome.json")
    if (report["runId"] != run or report["customer"] != folder.name.title()
            or report["objective"] != objective or report["status"] not in {"COMPLETED", "FAILED", "CANCELLED"}
            or report["outcome"] == "INVALID_EVIDENCE"):
        raise ValueError("Invalid saved outcome")
    if not report["ticket"]:
        return None
    snapshot = {}
    evaluate(folder, launch, report, outcomes, binding=binding, snapshot=snapshot)
    if not snapshot or snapshot["runId"] != run:
        raise ValueError("Cannot verify a single original ticket and its purchase history")
    return {**snapshot, "profileDigest": pin["profileDigest"], "bindingRef": pin["bindingRef"],
            "subjectRef": launch["agentId"]}


def submit_observation(client, snapshot):
    from astraform_platform_client.api.journey_evaluations_api import JourneyEvaluationsApi
    from astraform_platform_client.models.journey_observation import JourneyObservation

    fact = JourneyObservation.from_dict(snapshot)
    if client.sanitize_for_serialization(fact) != snapshot:
        raise ValueError("The selected SDK cannot preserve the ticket observation")
    receipt = JourneyEvaluationsApi(client).submit_journey_observation(
        snapshot["runId"], fact, _request_timeout=30.0)
    if receipt.run_id != snapshot["runId"] or receipt.observation_id != snapshot["observationId"]:
        raise ValueError("Mismatched observation receipt")


def main():
    from astraform_platform_client import ApiClient, Configuration

    api = os.environ["ASTRAFORM_API_BASE"]
    token = os.environ["ASTRAFORM_OBSERVATION_TOKEN"]
    if not token.strip():
        raise ValueError("Missing ticket reader token")
    folder = Path("/records") / os.environ["CASE"]
    outcomes = runpy.run_path(str(Path(__file__).with_name("outcomes.py")))
    snapshot = observation_for(folder, os.environ["OBJECTIVE"], os.environ["SHOP_BINDING"], api, outcomes)
    if snapshot is None:
        print("No bound review ticket for this run.")
        return
    with ApiClient(Configuration(host=api, access_token=token, retries=0)) as client:
        submit_observation(client, snapshot)
    print("Original ticket observation accepted. Check the journey evaluation for its status.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # SDK exceptions can carry request data.
        sys.exit(f"Could not submit the original ticket ({type(error).__name__}). Check the reader grant and records.")
