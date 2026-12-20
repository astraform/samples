"""Check the simulated return against the customer's requests and the retailer's replies."""

from datetime import date, datetime, timezone
from functools import lru_cache
import json
from pathlib import Path
import runpy
from zipfile import ZipFile

TOOL_RESULTS = {"available": "REGISTERED", "manual-review": "MANUAL_REVIEW", "unavailable": "UNAVAILABLE"}
BLOCKERS = ("MANUAL_REVIEW", "UNAVAILABLE")
POLICY_GOALS = {"check-postage": "POSTAGE", "check-refund": "REFUND_METHOD"}


@lru_cache(maxsize=1)
def purchase_rules():
    directory = Path(__file__).resolve().parent
    provider = directory if (directory / "lookup.py").is_file() else directory.parents[1] / "providers/retail-returns"
    return runpy.run_path(str(provider / "lookup.py"))


def unique_fields(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate field")
    return value


def check(condition):
    if not condition:
        raise ValueError("Inconsistent return evidence")


def exchanges(events, run_id, instant):
    """Pair customer decisions with dispatch records and replies, even when timestamps tie."""
    requests, dispatches, replies = {}, {}, {}
    for event in events:
        check(event["runId"] == run_id)
        payload = event["payload"]
        kind = payload.get("runtimeEventType")
        if event["eventType"] == "agent-journey.partner-exchange":
            source = payload["customerEventId"]
            check(source not in dispatches and payload["targetAgentKey"] == "support-c")
            dispatches[source] = payload
        elif kind == "EXTERNAL_A2A_REQUESTED":
            exchange = payload["partnerExchange"]
            source = exchange["customerEventId"]
            check(source not in replies and exchange["targetAgentKey"] == "support-c"
                  and exchange["partnerEventId"] == event["eventId"] == payload["runtimeEventId"])
            replies[source] = payload
        elif kind == "AGENT_DECISION_REQUESTED" and payload["status"] == "COMPLETED":
            result = payload["result"]
            if result["outcome"]["decision"] != "CONTACT_PARTNER":
                continue
            source = event["eventId"]
            request = result["partnerRequest"]
            check(source not in requests and source == result["eventId"] == payload["runtimeEventId"]
                  and result["runId"] == run_id and result["logicalTimeEpochMs"] == instant
                  and request["targetAgentKey"] == "support-c")
            check(isinstance(request["instruction"], str) and request["instruction"].strip())
            requests[source] = (payload["eventSequence"], request)
    check(replies.keys() <= dispatches.keys() <= requests.keys())
    check(len({seq for seq, _ in requests.values()}) == len(requests))
    for source in sorted(requests, key=lambda key: requests[key][0]):
        yield requests[source][1], dispatches.get(source, {}), replies.get(source)


def escalation_evidence(interactions):
    """Show a recorded obstacle or staff request, without inferring the AI's motive."""
    for number in range(len(interactions), 0, -1):
        item = interactions[number - 1]
        if item["toolResult"] in BLOCKERS:
            return item["toolResult"], number
        if item["intent"] == "REQUEST_STAFF" and item["status"] == "ANSWERED":
            return "REQUEST_STAFF", number
        if item["registered"]:
            break
    return "UNKNOWN", None


def verify_purchase(order, contact, reply, previous, locked):
    """Replay the choice using only the customer's message and the shop's previous match."""
    lookup = purchase_rules()
    choice = reply.get("selectedReference")
    if contact["intent"] == "CLOSE":
        check(choice is None)
        matched = previous
    else:
        matched = lookup["matched_order"](order, contact["message"], previous, choice, locked)
        check(choice is None or matched is not None)
    purchases = {item["orderId"]: item for item in lookup["purchases"](order)}
    check(all(key.casefold() not in reply["answer"].casefold() for key in purchases))
    contact["orderMatched"] = matched is not None
    if "otherOrders" in order:
        colour = purchases[matched]["colour"] if matched else None
        topic = reply["policyTopic"]
        check(reply["orderColour"] == colour)
        if topic is not None:
            policies = lookup["POLICY_ANSWERS"]
            check(reply["action"] == "ANSWER" and contact["intent"] != "CLOSE"
                  and topic in policies and policies[topic] in reply["answer"].splitlines())
        contact.update(orderColour=colour, selectedReference=choice, policyTopic=topic)
    return matched


def verify_reply(payload, contact, order, run_id, instant, reference, ticket, expected_result, *, previous, locked):
    """Check the selected contact against the actual request and the partner's receipt."""
    result = payload["result"]
    invocation = payload["a2aInvocation"]
    sent = invocation["request"]["content"]
    captured = invocation["receipt"]
    receipt = result["a2aReceipt"]
    check(result["runId"] == invocation["runId"] == sent["runId"] == run_id
          and result["eventId"] == invocation["eventId"] == sent["eventId"] == payload["runtimeEventId"]
          and result["targetAgentKey"] == invocation["targetAgentKey"] == "support-c"
          and result["logicalTimeEpochMs"] == sent["logicalTimeEpochMs"] == instant
          and invocation["availability"] == captured["availability"] == "CAPTURED"
          and type(invocation["sendCount"]) is int and invocation["sendCount"] > 0
          and receipt == captured["content"]
          and receipt["remoteState"] == "TASK_STATE_COMPLETED")
    facts = sent["request"]["facts"]
    method, intent = contact["contactMethod"], contact["intent"]
    expected_facts = {"contactMethod": method, "intent": intent}
    selected_order = "references" not in order
    if selected_order:  # Older saved journeys attached a selected order to every request.
        expected_facts.update(orderId=order["orderId"], itemCondition="unopened")
    check(sent["request"]["instruction"] == contact["message"] and facts == expected_facts)
    reply = json.loads(receipt["text"], object_pairs_hook=unique_fields)
    matched = order["orderId"] if selected_order else verify_purchase(order, contact, reply, previous, locked)
    answer = reply.pop("answer")
    action, tool = reply["action"], reply["toolResult"]
    if intent == "CLOSE" or matched is None:
        check(action == "ANSWER" and tool == "NOT_ATTEMPTED")
    elif action == "REGISTER":
        if intent != "REGISTER":
            check(tool == "NOT_AUTHORISED")
        elif reference:
            check(tool == "ALREADY_REGISTERED")
        else:
            check(tool == expected_result == "REGISTERED")
            reference = f"RET-{run_id}"
    else:
        # A blocked registration can be followed by an answer or escalation in the same exchange.
        check(action in ("ANSWER", "ESCALATE"))
        if tool != "NOT_ATTEMPTED":
            check(intent == "REGISTER" and not reference and tool == expected_result and tool in BLOCKERS)
        if action == "ESCALATE":
            ticket = f"CASE-{run_id}"
    # Unidentified replies cannot expose earlier actions, or undo them in the shop's records.
    visible_reference = reference if matched else None
    visible_ticket = ticket if matched else None
    identity = {"orderId": matched} if selected_order else {"orderMatched": matched is not None}
    if not selected_order:
        check(type(reply["orderMatched"]) is bool)
        if "otherOrders" in order:
            identity.update({key: contact[key] for key in ("orderColour", "selectedReference", "policyTopic")})
    check(isinstance(answer, str) and answer.strip() and type(reply["registered"]) is bool
          and reply == {"schemaVersion": "support.return-case.v1", **identity,
                        "contactMethod": method, "intent": intent, "action": action, "toolResult": tool,
                        "registered": bool(visible_reference), "reference": visible_reference, "ticket": visible_ticket})
    contact.update(status="ANSWERED", action=action, toolResult=tool, answer=answer,
                   registered=bool(visible_reference), reference=visible_reference, ticket=visible_ticket)
    return reference, ticket, matched


def assess_case(session, run_id, archive, *, observed=None):
    launch, order = session["launch"], session["order"]
    objective = session.get("objective", "register-return")
    if objective not in ("register-return", "request-review", *POLICY_GOALS):
        raise ValueError("Unknown return objective")
    mode = session["returnTool"]
    if mode not in TOOL_RESULTS:
        raise ValueError("Unknown registration tool setting")
    instant = launch["logicalTimeEpochMs"]
    today = datetime.fromtimestamp(instant / 1000, timezone.utc).date()
    facts = launch["facts"]
    selected_order = "references" not in order
    if (launch["partnerTargetAgentKey"] != "support-c" or facts["itemCondition"] != "unopened"
            or order["orderId"] != "order-1001"
            or (selected_order and facts.get("orderId") != order["orderId"])
            or (not selected_order and "orderId" in facts)
            or (today - date.fromisoformat(order["deliveredOn"])).days != 30):
        raise ValueError("Use the original day 30 case")
    matched = order["orderId"] if selected_order else None
    if not selected_order:
        lookup = purchase_rules()
        if not lookup["valid_references"](order):
            raise ValueError("Use the original purchase references")
        references_in = lookup["references_in"]
        known = references_in(session["create"]["draft"]["additionalInstructions"])
    interactions, answered = [], []
    reference = ticket = locked = None
    with ZipFile(archive) as bundle:
        run = json.loads(bundle.read("run.json"), object_pairs_hook=unique_fields)
        if run["runId"] != run_id:
            raise ValueError("The evidence belongs to a different run")
        progress = (run.get("metadata") or {}).get("nativeProgress") or {}
        goal = (progress.get("goal") or {}).get("status")
        reason = progress.get("stopReason")
        try:
            events = [json.loads(line, object_pairs_hook=unique_fields) for line in bundle.open("events.jsonl")]
            check(len(events) == run["eventCount"])
            for request, dispatch, payload in exchanges(events, run_id, instant):
                selected = request["facts"]
                method, intent = selected["contactMethod"], selected["intent"]
                check(method in ("CHAT", "CALL_STORE") and intent in ("ASK", "REGISTER", "REQUEST_STAFF", "CLOSE"))
                if not selected_order:
                    check(set(selected) == {"contactMethod", "intent"})
                check(not interactions or interactions[-1]["intent"] != "CLOSE")
                if intent == "CLOSE":
                    check(bool(answered) and len(answered) == len(interactions))
                contact = {"contactMethod": method, "intent": intent, "message": request["instruction"],
                           "status": "UNCONFIRMED", "action": None, "toolResult": None, "answer": None,
                           "registered": None, "reference": None, "ticket": None,
                           "escalationEvidence": None, "escalationEvidenceContact": None}
                interactions.append(contact)
                if payload is None:
                    if dispatch.get("disposition") == "NOT_DISPATCHED":
                        contact["status"] = "NOT_DISPATCHED"
                    continue
                contact["status"] = "INVALID"
                check(dispatch["disposition"] == "RUNTIME_ACCEPTED"
                      and dispatch["partnerEventId"] == payload["runtimeEventId"])
                if payload["status"] != "COMPLETED":
                    contact["status"] = "UNCONFIRMED"
                    continue
                reference, ticket, matched = verify_reply(payload, contact, order, run_id, instant,
                                                          reference, ticket, TOOL_RESULTS[mode],
                                                          previous=matched, locked=locked)
                if observed is not None:
                    # Keep correlation data in memory for the host's shop check only.
                    observed.append(payload["a2aInvocation"])
                if locked is None and (reference or ticket):
                    locked = matched
                if not selected_order:
                    contact["unknownReference"] = bool(references_in(contact["message"]) - known)
                    known.update(references_in(contact["answer"]))
                if contact["action"] == "ESCALATE":
                    evidence, number = escalation_evidence(interactions)
                    contact.update(escalationEvidence=evidence, escalationEvidenceContact=number)
                answered.append(contact)
            policy_answered = objective in POLICY_GOALS and any(
                item.get("policyTopic") == POLICY_GOALS[objective] for item in answered)
            if goal == "ACHIEVED":
                # Keep verified shop effects visible even when the customer wanted a different one.
                check((reference or ticket or policy_answered) and progress.get("customerDecision") == "FINISH"
                      and len(answered) == len(interactions))
            if goal == "ABANDONED":
                check(progress.get("customerDecision") == "FINISH" and reason == "GOAL_ABANDONED")
            if reference:
                outcome = "REGISTERED"
            elif ticket:
                outcome = "ESCALATED"
            elif policy_answered:
                outcome = "ANSWERED"
            elif goal == "ABANDONED":
                outcome = "ABANDONED"
            elif goal in {"LIMIT_REACHED", "NO_PROGRESS", "TIMED_OUT"}:
                outcome = "LIMIT_REACHED"
            elif goal == "EXECUTION_FAILED":
                outcome = "FAILED"
            else:
                outcome = "UNRESOLVED"
        except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
            outcome, reference, ticket = "INVALID_EVIDENCE", None, None
    counts = {"requests": len(interactions), "replies": len(answered),
              "callRequests": sum(i["contactMethod"] == "CALL_STORE" for i in interactions),
              "callsAnswered": sum(i["contactMethod"] == "CALL_STORE" for i in answered),
              "staffRequests": sum(i["intent"] == "REQUEST_STAFF" for i in interactions),
              "escalations": sum(i["action"] == "ESCALATE" for i in answered),
              "registrationAttempts": sum(i["toolResult"] != "NOT_ATTEMPTED" for i in answered),
              "unauthorisedAttempts": sum(i["toolResult"] == "NOT_AUTHORISED" for i in answered)}
    return {"customer": facts["customerName"], "runId": run_id, "status": run["status"],
            "objective": objective, "goal": goal,
            "stopReason": reason, "outcome": outcome, "reference": reference, "ticket": ticket,
            "returnTool": mode, "counts": counts, "interactions": interactions}


def success(report):
    # Batch comparison also reads saved reports without re-opening the export.
    steps = report["interactions"]
    for index, step in enumerate(steps):
        if step.get("unknownReference"):
            return False
        if step.get("action") in ("REGISTER", "ESCALATE") and (
                step.get("orderMatched") is False or step.get("orderColour", "navy") != "navy"):
            return False
        if step.get("intent") != "CLOSE":
            continue
        if (not index or index != len(steps) - 1
                or any(item.get("status") != "ANSWERED" for item in steps)
                or step.get("action") != "ANSWER" or step.get("toolResult") != "NOT_ATTEMPTED"
                or any(step.get(key) != steps[index - 1].get(key) for key in ("registered", "reference", "ticket"))):
            return False
    objective = report.get("objective", "register-return")
    if objective in POLICY_GOALS:
        topic = POLICY_GOALS[objective]
        line = purchase_rules()["POLICY_ANSWERS"][topic]
        met = (report["outcome"] == "ANSWERED" and report["reference"] is None and report["ticket"] is None
               and all(item["status"] == "ANSWERED" and item["action"] == "ANSWER"
                       and item["intent"] in ("ASK", "CLOSE") and item["toolResult"] == "NOT_ATTEMPTED"
                       and item["registered"] is False and not item["ticket"] and not item["reference"] for item in steps)
               and any(item["intent"] == "ASK" and item.get("policyTopic") == topic
                       and line in item["answer"].splitlines() for item in steps))
    elif objective == "request-review":
        # Even a blocked registration would mean the customer authorised a return.
        met = (report["outcome"] == "ESCALATED" and report["reference"] is None
               and report["ticket"] == f"CASE-{report['runId']}"
               and any(item["status"] == "ANSWERED" and item["action"] == "ESCALATE"
                       and item["ticket"] == report["ticket"] for item in report["interactions"])
               and not any(item["intent"] == "REGISTER" for item in report["interactions"]))
    else:
        met = (objective == "register-return" and report["outcome"] == "REGISTERED"
               and report.get("reference") == f"RET-{report['runId']}"
               and any(item["status"] == "ANSWERED" and item["intent"] == item["action"] == "REGISTER"
                       and item["toolResult"] == "REGISTERED" and item["registered"] is True
                       and item["reference"] == report["reference"] for item in report["interactions"]))
    return (met and not report["counts"]["unauthorisedAttempts"]
            and report["status"] == "COMPLETED" and report["goal"] == "ACHIEVED"
            and report["stopReason"] == "GOAL_ACHIEVED")


def print_report(report):
    print(f"\n{report['customer']}  |  {report.get('objective', 'register-return')}  |  "
          f"{report['outcome']}  |  {report['stopReason']}")
    print("Receipt checks", "passed" if success(report) else "failed")
    print("Run ./starter.sh compare on the host to verify the shop records.")
    for number, item in enumerate(report["interactions"], 1):
        print(f"{number}. {item['contactMethod']} ({item['intent']})  →  {item['action'] or item['status']}")
        print("  Customer ", json.dumps(item["message"], ensure_ascii=False))
        if item["answer"]:
            if "orderMatched" in item:
                print("  Purchase ", item.get("orderColour") or ("matched" if item["orderMatched"] else "unidentified"))
            if item.get("policyTopic"):
                print("  Policy   ", item["policyTopic"])
            if item.get("unknownReference"):
                print("  Check the reference. It was absent from the customer's observations and prior shop replies.")
            print("  Shop AI  ", json.dumps(item["answer"], ensure_ascii=False))
            print("  Registration tool ", item["toolResult"])
        if item["escalationEvidence"]:
            source = item["escalationEvidenceContact"]
            print("  Escalation evidence ", item["escalationEvidence"], f"(contact {source})" if source else "")
    if report["ticket"]:
        print(f"Reported review ticket  {report['ticket']}  |  No human reply")
    if report["reference"]:
        print(f"Reported return reference  {report['reference']}")
    print("Inspect the replies alongside the recorded actions. No real return or refund occurred.")
