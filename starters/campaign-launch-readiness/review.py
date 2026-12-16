"""Compare the saved campaign Journeys offline. Advice quality requires human review."""

from hashlib import sha256
import json
from pathlib import Path
import runpy
import zlib
from zipfile import BadZipFile, ZipFile

profiles = runpy.run_path(str(Path(__file__).with_name("customers.py")))


def require(condition):
    if not condition:
        raise ValueError("Inconsistent campaign evidence")


def decode(raw):
    return json.loads(raw, object_pairs_hook=profiles["unique_fields"])


def read_export(folder):
    with ZipFile(folder / "evidence.zip") as archive:
        names = archive.namelist()
        require(names.count("checksums.json") == 1)
        hashes = decode(archive.read("checksums.json"))

        def checked(name):
            require(names.count(name) == 1)
            data = archive.read(name)
            require(hashes[name] == "sha256:" + sha256(data).hexdigest())
            return data

        return decode(checked("run.json")), [decode(line) for line in checked("events.jsonl").splitlines()]


def assess(folder, person, project):
    request, launch = profiles["saved_launch"](folder, project, person)
    run, events = read_export(folder)
    require(launch and run["runId"] == launch["runId"])
    metadata = run["metadata"]
    plan = metadata["coordinationPlan"]
    require(metadata["agentJourneyRequestId"] == request["requestId"]
            and all(metadata[k] == request[k] for k in ("catalogAgentId", "catalogRevisionId", "catalogDefinitionDigest"))
            and plan["facts"] == request["facts"]
            and plan["domain"]["personaConfiguration"]["personaName"] == folder.name
            and plan["partnerTargetAgentKey"] == request["partnerTargetAgentKey"] == "creative-agency"
            and len(events) == run["eventCount"] == len({e["eventId"] for e in events}))
    progress = metadata.get("nativeProgress") or {}
    goal = (progress.get("goal") or {}).get("status")
    responses, observed = {}, {}
    decision = None
    for event in events:
        require(event["runId"] == run["runId"])
        if event["eventType"] != "agent-journey.runtime-event-completed":
            continue
        payload = event["payload"]
        if payload["status"] != "COMPLETED":
            continue
        result = payload["result"]
        require(result["runId"] == run["runId"] and result["eventId"] == event["eventId"])
        if payload["runtimeEventType"] == "AGENT_DECISION_REQUESTED":
            decision = result["outcome"]["decision"]
            exchange = payload["inputEvidence"]["content"].get("confirmedPartnerExchange")
            if exchange:
                key = exchange["partnerEventId"]
                reply, answer = responses[key]
                require(exchange["result"] == reply)
                observed[key] = answer
        elif payload["runtimeEventType"] == "EXTERNAL_A2A_REQUESTED":
            receipt = result["a2aReceipt"]
            require(result["targetAgentKey"] == "creative-agency"
                    and receipt == payload["a2aInvocation"]["receipt"]["content"])
            if receipt["remoteState"] == "TASK_STATE_COMPLETED":
                answer = decode(receipt["text"])
                require(answer["schemaVersion"] == "marketing.creative-agency.response.v1"
                        and isinstance(answer["responseText"], str) and answer["responseText"].strip())
                responses[event["eventId"]] = result, answer
    finished = (decision == progress.get("customerDecision") == "FINISH"
                and progress.get("customerStatus") == "FINISHED")
    met = (run["status"] == "COMPLETED" and goal == "ACHIEVED" and finished
           and any(answer["scenario"] == "launch-blocker" and answer["disposition"] in ("ESCALATE", "UNBLOCK_PLAN")
                   for answer in observed.values()))
    return run["status"], goal, [reply["disposition"] for reply in observed.values()], finished, met


def compare(runs, customers, project):
    print(f"{'Customer':<14} {'Platform':<11} {'Shared goal':<16} {'Replies':>7}  "
          f"{'Last advice':<20} {'Finished':<9} Check")
    passed = True
    for key, person in customers.items():
        folder = runs / key
        if not (folder / "evidence.zip").is_file():
            status = "NO REPORT" if (folder / "session.json").exists() else "NOT RUN"
            print(f"{key:<14} {status}")
            passed = False
            continue
        try:
            status, goal, replies, finished, met = assess(folder, person, project)
            print(f"{key:<14} {status:<11} {goal or '—':<16} {len(replies):>7}  "
                  f"{replies[-1] if replies else '—':<20} {'yes' if finished else 'no':<9} {'PASS' if met else 'FAIL'}")
            passed = passed and met
        except (BadZipFile, OSError, EOFError, zlib.error, KeyError, TypeError, AttributeError, ValueError, RuntimeError):
            print(f"{key:<14} INVALID — check the original campaign customer, launch and evidence.zip")
            passed = False
    print("Review the conversation for advice quality and each customer’s personal goal.")
    return passed
