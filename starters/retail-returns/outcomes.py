"""Check the simulated return against the customer's requests and the retailer's replies."""

from datetime import date, datetime, timezone
import json
from zipfile import ZipFile

TOOL_RESULTS = {"available": "REGISTERED", "manual-review": "MANUAL_REVIEW", "unavailable": "UNAVAILABLE"}
BLOCKERS = ("MANUAL_REVIEW", "UNAVAILABLE")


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


def verify_reply(payload, contact, order, run_id, instant, reference, ticket, expected_result):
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
    check(sent["request"]["instruction"] == contact["message"]
          and facts["orderId"] == order and facts["itemCondition"] == "unopened"
          and facts["contactMethod"] == method and facts["intent"] == intent)
    reply = json.loads(receipt["text"], object_pairs_hook=unique_fields)
    answer = reply.pop("answer")
    action, tool = reply["action"], reply["toolResult"]
    if action == "REGISTER":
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
    check(isinstance(answer, str) and answer.strip() and type(reply["registered"]) is bool
          and reply == {"schemaVersion": "support.return-case.v1", "orderId": order,
                        "contactMethod": method, "intent": intent, "action": action, "toolResult": tool,
                        "registered": bool(reference), "reference": reference, "ticket": ticket})
    contact.update(status="ANSWERED", action=action, toolResult=tool, answer=answer,
                   registered=bool(reference), reference=reference, ticket=ticket)
    return reference, ticket


def assess_case(session, run_id, archive):
    launch, order = session["launch"], session["order"]
    objective = session.get("objective", "register-return")
    if objective not in ("register-return", "request-review"):
        raise ValueError("Unknown return objective")
    mode = session["returnTool"]
    if mode not in TOOL_RESULTS:
        raise ValueError("Unknown registration tool setting")
    instant = launch["logicalTimeEpochMs"]
    today = datetime.fromtimestamp(instant / 1000, timezone.utc).date()
    facts = launch["facts"]
    if (launch["partnerTargetAgentKey"] != "support-c" or facts["itemCondition"] != "unopened"
            or facts["orderId"] != order["orderId"] or order["orderId"] != "order-1001"
            or (today - date.fromisoformat(order["deliveredOn"])).days != 30):
        raise ValueError("Use the original day 30 case")
    interactions, answered = [], []
    reference = ticket = None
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
                check(method in ("CHAT", "CALL_STORE") and intent in ("ASK", "REGISTER", "REQUEST_STAFF"))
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
                reference, ticket = verify_reply(payload, contact, order["orderId"], run_id, instant,
                                                 reference, ticket, TOOL_RESULTS[mode])
                if contact["action"] == "ESCALATE":
                    evidence, number = escalation_evidence(interactions)
                    contact.update(escalationEvidence=evidence, escalationEvidenceContact=number)
                answered.append(contact)
            if goal == "ACHIEVED":
                # Keep verified shop effects visible even when the customer wanted a different one.
                check((reference or ticket) and progress.get("customerDecision") == "FINISH"
                      and len(answered) == len(interactions))
            if goal == "ABANDONED":
                check(progress.get("customerDecision") == "FINISH" and reason == "GOAL_ABANDONED")
            if reference:
                outcome = "REGISTERED"
            elif ticket:
                outcome = "ESCALATED"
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
    objective = report.get("objective", "register-return")
    if objective == "request-review":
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
    print("Starter checks", "passed" if success(report) else "failed")
    for number, item in enumerate(report["interactions"], 1):
        print(f"{number}. {item['contactMethod']} ({item['intent']})  →  {item['action'] or item['status']}")
        print("  Customer ", json.dumps(item["message"], ensure_ascii=False))
        if item["answer"]:
            print("  Shop AI  ", json.dumps(item["answer"], ensure_ascii=False))
            print("  Registration tool ", item["toolResult"])
        if item["escalationEvidence"]:
            source = item["escalationEvidenceContact"]
            print("  Escalation evidence ", item["escalationEvidence"], f"(contact {source})" if source else "")
    if report["ticket"]:
        print(f"Simulated ticket queued  {report['ticket']}  |  No human reply")
    if report["reference"]:
        print(f"Simulated return reference  {report['reference']}")
    print("Inspect the replies alongside the recorded actions. No real return or refund occurred.")
