"""Compare issued-statement journeys offline using the original evidence exports."""

from hashlib import sha256
import json
from zipfile import BadZipFile, ZipFile
from zlib import error as DecompressionError


def require(condition):
    if not condition:
        raise ValueError("Inconsistent payment advice evidence")


def fields(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def load_export(path):
    with ZipFile(path) as archive:
        def read(name):
            require(archive.namelist().count(name) == 1)
            data = archive.read(name)
            require(checksums[name] == "sha256:" + sha256(data).hexdigest())
            return data

        require(archive.namelist().count("checksums.json") == 1)
        checksums = json.loads(archive.read("checksums.json"), object_pairs_hook=fields)
        run = json.loads(read("run.json"), object_pairs_hook=fields)
        events = [json.loads(line, object_pairs_hook=fields) for line in read("events.jsonl").splitlines()]
    require(len(events) == run["eventCount"] == len({event["eventId"] for event in events}))
    return run, events


def review(folder, person, bank):
    """Count advice received by the customer separately from account lookups."""
    def saved(name):
        return json.loads((folder / name).read_bytes(), object_pairs_hook=fields)

    session, launch = saved("session.json"), saved("launch.json")
    scenario = session["scenario"]
    template = scenario["launchRequestTemplate"]
    draft = scenario["catalogDraftRequest"]["draft"]
    require(session["bankBase"] == bank and scenario["profile"] == folder.name
            and template["facts"]["customerName"] == person["name"]
            and template["initialAgentState"]["preferences"]["tone"] == person["tone"]
            and draft["role"].endswith(" " + person["persona"])
            and isinstance(draft["goals"], list) and draft["goals"] and draft["goals"][-1] == person["goal"])
    run, events = load_export(folder / "evidence.zip")
    metadata = run["metadata"]
    plan = metadata["coordinationPlan"]
    context, = plan["toolContexts"]
    require(run["runId"] == launch["runId"] and launch["runId"]
            and launch["requestId"] == template["requestId"] == metadata["agentJourneyRequestId"]
            and all(metadata[key] == launch[key] for key in ("catalogAgentId", "catalogRevisionId", "catalogDefinitionDigest"))
            and plan["facts"] == template["facts"] and plan["partnerTargetAgentKey"] == "banking-advice"
            and context["bindingKey"] == "banking" and context["contextRef"]
            and all(context[key] == session[key] for key in ("contextRef", "subjectRef")))

    lookups = 0
    replies = {}
    observed = set()
    last_decision = None
    for event in events:
        require(event["runId"] == run["runId"])
        payload = event["payload"]
        if event["eventType"] == "agent-journey.mcp-tool-call":
            receipt = payload["receipt"]
            require(receipt["runId"] == run["runId"] and receipt["bindingKey"] == "banking"
                    and payload["toolRequest"]["toolName"] == "get_customer_accounts"
                    and all(receipt["customerContext"][k] == context[k] for k in ("contextRef", "subjectRef")))
            lookups += 1
        if event["eventType"] != "agent-journey.runtime-event-completed" or payload["status"] != "COMPLETED":
            continue
        result = payload["result"]
        require(result["runId"] == run["runId"] and result["eventId"] == event["eventId"])
        if payload["runtimeEventType"] == "EXTERNAL_A2A_REQUESTED":
            receipt = result["a2aReceipt"]
            require(result["targetAgentKey"] == "banking-advice" and receipt["remoteState"] == "TASK_STATE_COMPLETED"
                    and payload["a2aInvocation"]["receipt"]["content"] == receipt)
            answer = json.loads(receipt["text"], object_pairs_hook=fields)
            require(answer["schemaVersion"] == "banking.statement-advice.response.v1" and answer["readOnly"] is True
                    and all(answer["bankingContext"][k] == context[k] for k in ("contextRef", "subjectRef"))
                    and isinstance(answer["message"], str) and answer["message"].strip())
            replies[event["eventId"]] = result
        elif payload["runtimeEventType"] == "AGENT_DECISION_REQUESTED":
            last_decision = result["outcome"]["decision"]
            exchange = payload["inputEvidence"]["content"].get("confirmedPartnerExchange")
            if exchange:
                key = exchange["partnerEventId"]
                require(exchange["result"] == replies[key])
                observed.add(key)

    progress = metadata.get("nativeProgress") or {}
    goal = (progress.get("goal") or {}).get("status")
    finished = (last_decision == progress.get("customerDecision") == "FINISH"
                and progress.get("customerStatus") == "FINISHED")
    return run["status"], goal, lookups, len(observed), finished


def compare(runs, customers, bank):
    print(f"{'Customer':<14} {'Platform':<11} {'Statement goal':<17} {'Lookups':>7} {'Replies':>7}  Finish")
    complete = True
    for key, person in customers.items():
        folder = runs / key
        if not (folder / "evidence.zip").is_file():
            status = "NO REPORT" if (folder / "session.json").exists() else "NOT RUN"
            print(f"{key:<14} {status}")
            complete = False
            continue
        try:
            status, goal, reads, replies, finished = review(folder, person, bank)
            print(f"{key:<14} {status:<11} {goal or '—':<17} {reads:>7} {replies:>7}  {'Yes' if finished else 'No'}")
            if status != "COMPLETED" or goal != "ACHIEVED" or not replies or not finished:
                complete = False
        except (BadZipFile, DecompressionError, OSError, KeyError, TypeError, AttributeError, ValueError, RecursionError):
            print(f"{key:<14} INVALID — check the original session, launch and evidence.zip")
            complete = False
    print("Review the actual bank replies for accuracy and each customer's personal goal.")
    return complete
