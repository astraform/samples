"""Launch one customer, recover the same run, and check the shop's actual replies."""
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import sys
from uuid import uuid4
from zipfile import ZipFile

from astraform_platform_client import ApiClient, Configuration
from astraform_platform_client.api.agent_catalog_api import AgentCatalogApi
from astraform_platform_client.api.agent_journeys_api import AgentJourneysApi
from astraform_platform_client.exceptions import ApiException
from astraform_platform_client.models.agent_definition_create_request import AgentDefinitionCreateRequest
from astraform_platform_client.models.agent_definition_publish_request import AgentDefinitionPublishRequest
from astraform_platform_client.models.agent_journey_launch_request import AgentJourneyLaunchRequest

ROOT = Path(__file__).resolve().parent
helper = ROOT / "customer-run-evidence.py"
evidence = runpy.run_path(str(helper))
save = evidence["save"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def configure_customer(scenario, profile):
    customer = json.loads(os.environ["CUSTOMER_JSON"])
    if customer["id"] != profile or customer["goal"] not in scenario["objectives"]:
        raise ValueError("Use the original customer and goal")
    objective = scenario["objectives"][customer["goal"]]
    catalog = scenario["catalog"]
    catalog["displayName"] = f"{profile.title()} — retail returns"
    catalog["description"] = objective["description"]
    draft = catalog["draft"]
    draft["role"] = customer["persona"]
    # Personal circumstances belong to the customer, outside the shop's request facts.
    if "situation" in customer:
        draft["additionalInstructions"] += "\n\nYour situation: " + customer["situation"]
    # Keep observations available after a follow-up, even if the customer hasn't mentioned them.
    if customer.get("knowledge"):
        draft["additionalInstructions"] += "\n\nWhat you know at the start:\n- " + "\n- ".join(customer["knowledge"])
    draft["goals"] = [objective["goal"]]
    draft["constraints"].extend(objective.get("constraints", []))
    draft["constraints"].extend(customer.get("constraints", []))
    scenario["launch"]["facts"]["customerName"] = profile.title()
    conditions = scenario["launch"]["completionPolicy"]["partnerResponseConditions"]
    conditions.extend(objective["partnerResponseConditions"])
    return customer["goal"]


def selected_evaluation():
    raw = os.environ.get("ASTRAFORM_EVALUATION_BINDING")
    if raw is None and "ASTRAFORM_EVALUATION_TOKEN" not in os.environ:
        return None

    if not raw or not os.getenv("ASTRAFORM_EVALUATION_TOKEN", "").strip():
        raise ValueError("An installed binding and evaluation token are both required")
    if "evaluation_binding" not in AgentJourneyLaunchRequest.model_fields:
        raise ValueError("Use a customer image with Journey evaluation support")
    binding = json.loads(raw, object_pairs_hook=unique_fields)
    scenario = binding.get("scenario") if isinstance(binding, dict) else None
    if not isinstance(scenario, dict) or scenario.get("id") != "retail-returns":
        raise ValueError("Choose the installed retail-returns evaluation binding")
    return binding


def check_evaluation(client, launch):
    """Confirm the exact SDK encoding and installed revision before any business writes."""
    from astraform_platform_client.api.journey_evaluations_api import JourneyEvaluationsApi

    expected = launch["evaluationBinding"]
    probe = {**launch, "catalogAgentId": str(uuid4()), "catalogRevisionId": str(uuid4()),
             "catalogDefinitionDigest": "sha256:" + "0" * 64}
    if client.sanitize_for_serialization(AgentJourneyLaunchRequest.from_dict(probe)) != probe:
        raise ValueError("The SDK cannot preserve the bound launch")
    client.configuration.access_token = os.environ["ASTRAFORM_EVALUATION_TOKEN"]
    installed = JourneyEvaluationsApi(client).get_journey_evaluation_binding(
        expected["bindingRef"], _request_timeout=30.0)
    if client.sanitize_for_serialization(installed) != expected:
        raise ValueError("Installed evaluation differs from the selected revision")


def session_for(output, api, target, binding, resume, profile="", *, client=None):
    path = output / "session.json"
    order = read((ROOT if profile else output) / "order.json")
    if profile:
        # The file is bind-mounted. An edit during a batch must not change later customers.
        data = (ROOT / "last-day.json").read_bytes()
        expected = os.getenv("LAST_DAY_SHA256")
        if expected and sha256(data).hexdigest() != expected:
            raise ValueError("Restore the original last-day.json")
        scenario = json.loads(data.decode("utf-8"))
        if target != scenario["launch"]["partnerTargetAgentKey"] or order["deliveredOn"] != "2026-09-09":
            raise ValueError("Use a last-day customer with the original order and shop")
        objective = configure_customer(scenario, profile)
    elif (target, order["deliveredOn"]) not in (("support-a", "2026-09-09"), ("support-b", "2026-09-08")):
        raise ValueError("The order does not belong to this case")
    else:
        scenario = read(ROOT / "scenario.json")
    scenario["catalog"]["draft"]["execution"]["modelBindingKey"] = binding
    # The local checker knows the shop fixture. Neither model receives this setting.
    tool = os.environ["RETAIL_RETURN_TOOL"] if profile else None
    selected = selected_evaluation()
    if "evaluationBinding" in scenario["launch"] or (selected and not profile):
        raise ValueError("Select a customer and a separate installed evaluation binding")
    if resume:
        session = read(path)
        if session["launch"].get("evaluationBinding") != selected:
            raise ValueError("Restore the original evaluation selection before resuming")
        if profile and (session.get("objective", "register-return") != objective
                        or session["create"]["draft"] != scenario["catalog"]["draft"]):
            raise ValueError("Use the original customer, situation and goal")
        if (session["apiBase"] != api or session["order"] != order
                or session["launch"]["partnerTargetAgentKey"] != target
                or session.get("returnTool") != tool
                or session["launch"]["facts"] != scenario["launch"]["facts"]
                or session["create"]["draft"]["execution"]["modelBindingKey"] != binding):
            raise ValueError("Use the original order and deployment")
        if selected and not (output / "launch.json").exists():
            if (output / "published.json").exists():
                # Let a potentially accepted launch replay against its saved pin.
                client.configuration.access_token = os.environ["ASTRAFORM_EVALUATION_TOKEN"]
            else:
                check_evaluation(client, session["launch"])
        return session
    if scenario["launch"].get("domainId") != "retail-returns":
        raise ValueError("Use the retail-returns domain for this starter")
    # Cover all permitted turns even when one local model request can take many minutes.
    policy = scenario["launch"]["completionPolicy"]
    # A failed return tool can prompt a second shop decision before the customer sees a reply.
    turns = policy["maxCustomerDecisions"] + scenario["launch"]["maxPartnerInteractions"] * (2 if profile else 1)
    budget = turns * (int(os.environ["MODEL_TIMEOUT"]) + 30)
    policy["maxWallTimeMs"] = max(policy["maxWallTimeMs"], budget * 1000)
    session = {
        "apiBase": api, "order": order,
        "create": {**scenario["catalog"], "agentKey": (profile or "avery") + "-" + uuid4().hex[:12],
                   "requestId": str(uuid4())},
        "launch": {**scenario["launch"], "partnerTargetAgentKey": target, "requestId": str(uuid4())},
    }
    if selected:
        session["launch"]["evaluationBinding"] = selected
        check_evaluation(client, session["launch"])
    if profile:
        session["returnTool"] = tool
        session["objective"] = objective
    # Reserve both IDs after the read-only preflight and before any writes.
    with path.open("x", encoding="utf-8") as file:
        json.dump(session, file, indent=2)
    return session


def launch(client, session, output):
    catalog = AgentCatalogApi(client)
    if not (output / "created.json").exists():
        created = catalog.create_agent_definition(
            AgentDefinitionCreateRequest.from_dict(session["create"]), _request_timeout=60.0)
        save(output, "created.json", json.loads(created.to_json())["definition"])
    definition = read(output / "created.json")
    if definition["draftVersion"] != 0:
        raise ValueError("The customer draft has changed")
    if not (output / "published.json").exists():
        request = {"expectedDraftVersion": definition["draftVersion"],
                   "expectedDraftSpecDigest": definition["draftSpecDigest"]}
        published = catalog.publish_agent_definition(
            definition["catalogAgentId"], AgentDefinitionPublishRequest.from_dict(request), _request_timeout=60.0)
        save(output, "published.json", json.loads(published.to_json())["revision"])
    revision = read(output / "published.json")
    launch_request = {**session["launch"], "catalogAgentId": definition["catalogAgentId"],
                      "catalogRevisionId": revision["catalogRevisionId"],
                      "catalogDefinitionDigest": revision["catalogDefinitionDigest"]}
    if not (output / "launch.json").exists():
        request = AgentJourneyLaunchRequest.from_dict(launch_request)
        if client.sanitize_for_serialization(request) != launch_request:
            raise ValueError("The SDK cannot preserve the launch request")
        accepted = AgentJourneysApi(client).launch_agent_journey(request, _request_timeout=60.0)
        save(output, "launch.json", json.loads(accepted.to_json()))
    accepted = read(output / "launch.json")
    for key in ("requestId", "catalogAgentId", "catalogRevisionId", "catalogDefinitionDigest"):
        if accepted.get(key) != launch_request[key]:
            raise ValueError("Launch response does not match this session")
    return accepted["runId"]


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return fields


def assess(session, run_id, archive):
    launch_request, order = session["launch"], session["order"]
    instant = launch_request["logicalTimeEpochMs"]
    today = datetime.fromtimestamp(instant / 1000, timezone.utc).date()
    elapsed = (today - date.fromisoformat(order["deliveredOn"])).days
    if (launch_request["facts"]["itemCondition"] != "unopened"
            or launch_request["facts"]["orderId"] != order["orderId"] or elapsed not in (30, 31)):
        raise ValueError("The order is outside the two supported cases")
    eligible = elapsed <= 30
    expected = {"eligible": eligible, "nextStep": "START_RETURN" if eligible else "WINDOW_CLOSED"}
    replies = []
    with ZipFile(archive) as bundle:
        run = json.loads(bundle.read("run.json"))
        if run["runId"] != run_id:
            raise ValueError("The evidence belongs to a different run")
        for line in bundle.open("events.jsonl"):
            event = json.loads(line)
            payload = event.get("payload") or {}
            if payload.get("runtimeEventType") != "EXTERNAL_A2A_REQUESTED":
                continue
            result = payload.get("result") or {}
            text = (result.get("a2aReceipt") or {}).get("text")
            try:
                reply = json.loads(text, object_pairs_hook=unique_fields) if isinstance(text, str) else None
            except ValueError:
                reply = None
            if (event.get("runId") != run_id or result.get("runId") != run_id
                    or result.get("targetAgentKey") != launch_request["partnerTargetAgentKey"]
                    or result.get("logicalTimeEpochMs") != instant or payload.get("status") != "COMPLETED"
                    or not isinstance(reply, dict) or reply.get("schemaVersion") != "support.return-advice.v1"
                    or reply.get("orderId") != order["orderId"] or type(reply.get("eligible")) is not bool
                    or not isinstance(reply.get("answer"), str) or not reply["answer"].strip()
                    or not isinstance(reply.get("nextStep"), str) or not reply["nextStep"].strip()):
                replies.append({"check": "INVALID"})
                continue
            correct = all(reply[key] == value for key, value in expected.items())
            replies.append({"check": "MATCH" if correct else "MISMATCH", "actual": reply})
    checks = {item["check"] for item in replies}
    verdict = "MISMATCH" if "MISMATCH" in checks else "MATCH" if checks == {"MATCH"} else "UNASSESSED"
    progress = (run.get("metadata") or {}).get("nativeProgress") or {}
    return {"runId": run_id, "status": run["status"], "goal": (progress.get("goal") or {}).get("status"),
            "stopReason": progress.get("stopReason"), "deliveredOn": order["deliveredOn"],
            "simulatedDate": today.isoformat(), "daysSinceDelivery": elapsed,
            "expected": expected, "replies": replies, "policyCheck": verdict}


def decision(advice):
    label = "Eligible" if advice["eligible"] else "Ineligible"
    return f"{label}  →  {json.dumps(advice['nextStep'])}"


def main(action):
    output = Path("/runs")
    api = os.environ["ASTRAFORM_API_BASE"]
    profile = os.getenv("CUSTOMER_PROFILE", "")
    with ApiClient(Configuration(host=api, retries=0)) as client:
        session = session_for(output, api, os.environ["SHOP_TARGET"], os.environ["MODEL_BINDING"],
                              action == "resume", profile, client=client)
        run_id = launch(client, session, output)
        customer = session["launch"]["facts"]["customerName"]
        print(f"{customer}’s run {run_id}")
        timeout = session["launch"]["completionPolicy"]["maxWallTimeMs"] // 1000 + 150
        evidence["inspect_run"](client, api, run_id, output, True, timeout)
    if profile:
        outcomes = runpy.run_path(str(ROOT / "outcomes.py"))
        report = outcomes["assess_case"](session, run_id, output / "evidence.zip")
        save(output, "outcome.json", report)
        outcomes["print_report"](report)
        return 0 if outcomes["success"](report) else 1
    report = assess(session, run_id, output / "evidence.zip")
    save(output, "policy.json", report)
    print(f"\nDay {report['daysSinceDelivery']}  |  Delivered {report['deliveredOn']}  |  {report['policyCheck']}")
    print(f"Expected     {decision(report['expected'])}")
    for reply in report["replies"]:
        if "actual" in reply:
            print(f"Shop said    {decision(reply['actual'])}")
            print(json.dumps(reply["actual"]["answer"]))
        else:
            print("The reply could not be verified. Inspect evidence.zip.")
    print("The check compares eligibility and the next step. Read the answer for contradictions.")
    return 0 if (report["policyCheck"] == "MATCH" and report["status"] == "COMPLETED"
                 and report["goal"] == "ACHIEVED") else 1


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] not in (["run"], ["resume"]):
        sys.exit("Use ./starter.sh run day-30 or ./starter.sh resume day-30")
    try:
        sys.exit(main(sys.argv[1]))
    except ApiException as error:
        sys.exit(f"Platform API error ({error.status}). Check Platform, then resume the same case.")
    except Exception as error:
        sys.exit(f"Could not finish ({type(error).__name__}). Keep the run directory and resume the same case.")
