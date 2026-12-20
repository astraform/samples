"""Prepare or launch one banking customer, or inspect its run through the typed SDK."""

import argparse
import importlib.util
import json
import math
import random
import re
import sys
import os
import time
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib3.exceptions import HTTPError as TransportError
from uuid import uuid4

from astraform_platform_client import ApiClient, Configuration
from astraform_platform_client.exceptions import ApiException
from astraform_platform_client.api.agent_catalog_api import AgentCatalogApi
from astraform_platform_client.api.agent_journeys_api import AgentJourneysApi
from astraform_platform_client.models.agent_definition_create_request import AgentDefinitionCreateRequest
from astraform_platform_client.models.agent_definition_publish_request import AgentDefinitionPublishRequest
from astraform_platform_client.models.agent_journey_launch_request import AgentJourneyLaunchRequest
from astraform_platform_client.api.simulation_events_api import SimulationEventsApi
from astraform_platform_client.models.agent_journey_goal_completion_policy import AgentJourneyGoalCompletionPolicy


def _sibling(name):
    path = Path(__file__).resolve().with_name(name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


customers = _sibling("customers")
evidence = _sibling("customer-run-evidence")


def bank_request(method, url, body=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    try:
        with urlopen(Request(url, data=data, headers=headers, method=method), timeout=60) as response:
            return json.load(response)
    except HTTPError as error:
        error.close()
        raise SystemExit(f"Bank customer setup failed (HTTP {error.code}). "
                         "Check the bank service and seed configuration before retrying.") from None


def _retryable_preflight(error, *, discovery):
    if error.status != 503:
        return False
    # Journey preflight returns a typed code and message. Discovery wraps the error
    # document in a string. Check the original body for an explicit retry refusal.
    code = getattr(error.data, "code", None)
    try:
        detail = json.loads(error.body) if error.body is not None else {"code": code}
        if isinstance(detail, dict) and "error" in detail:
            if detail.get("retryable", True) is not True or "code" in detail:
                return False
            detail = detail["error"]
            if isinstance(detail, str):
                detail = json.loads(detail)
    except (TypeError, ValueError):
        return False
    if not isinstance(detail, dict) or detail.get("retryable", not discovery) is not True:
        return False
    if code is not None and code != detail.get("code"):
        return False
    allowed = ("MCP_CAPABILITIES_UNAVAILABLE", "MCP_TOOL_CAPACITY_UNAVAILABLE",
               "MCP_TOOL_TRANSPORT_UNAVAILABLE", "AGENT_RUNTIME_UNAVAILABLE")
    if not discovery:
        allowed += ("AGENT_RUNTIME_EVENT_TIMEOUT", "NATIVE_DOMAIN_CAPABILITIES_UNAVAILABLE",
                    "NATIVE_DOMAIN_CAPACITY_UNAVAILABLE", "NATIVE_DOMAIN_PROVIDER_UNAVAILABLE")
    return detail.get("code") in allowed


def _preflight(operation, *, discovery):
    # Only repeat a capability read or the exact saved Journey request after a
    # recognised preflight rejection. Stagger retries across available slots.
    for delay in (5, 10, None):
        try:
            return operation()
        except ApiException as error:
            if delay is None or not _retryable_preflight(error, discovery=discovery):
                raise
        step = "MCP discovery" if discovery else "Journey preflight"
        print(f"{step} temporarily unavailable (HTTP 503). Retrying the same request.", file=sys.stderr)
        time.sleep(random.uniform(delay * 0.75, delay))


def _bind_launch(template, context, subject):
    binding = os.environ.get("BANKING_CUSTOMER_BINDING_KEY", "banking")
    template["toolContexts"] = [{"bindingKey": binding, "contextRef": context, "subjectRef": subject}]
    partner_target = os.environ.get("BANKING_PARTNER_TARGET_AGENT_KEY")
    if partner_target:
        template["partnerTargetAgentKey"] = partner_target
    if "domain" in template:
        template["domain"].update({"bindingKey": os.environ.get("BANKING_DOMAIN_BINDING_KEY", "banking-reference"),
                                   "toolContextBindingKey": binding})
    for condition in template["completionPolicy"]["partnerResponseConditions"]:
        if condition["pointer"] == "/bankingContext/subjectRef":
            condition["oneOf"] = [subject]
    return template


def _select_revision(request, definition, published):
    request.update({"catalogAgentId": definition["catalogAgentId"],
                    "catalogRevisionId": published["catalogRevisionId"],
                    "catalogDefinitionDigest": published["catalogDefinitionDigest"]})


def _load_scenario(path, profile, check_ins):
    data = path.read_bytes()
    digest = os.environ.get("BANKING_SCENARIO_SHA256")
    payload = os.environ.get("BANKING_CUSTOMER_JSON")
    if (digest or payload) and (not payload or sha256(data).hexdigest() != digest):
        raise ValueError("Use the original scenario.json and selected customer for this run")
    sample = json.loads(data.decode("utf-8"))
    if sample.get("bankCustomerSeed", {}).get("quarterActivity") is not True:
        if payload or profile is not None or check_ins is not None:
            raise ValueError("--profile and --check-ins require the quarterly scenario")
        return sample
    if payload:
        roster = customers.selected_customer(payload, profile)
    else:
        source = path.with_name("customers.json")
        if not source.exists():
            source = Path(__file__).resolve().with_name("customers.json")
        roster, _ = customers.load_customers(source)
    customers.configure_quarter(sample, profile, check_ins, roster)
    return sample


def selected_evaluation():
    raw = os.environ.get("ASTRAFORM_EVALUATION_BINDING")
    if raw is None and "ASTRAFORM_EVALUATION_TOKEN" not in os.environ:
        return None

    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("Duplicate evaluation binding field")
        return value

    if not raw or not os.getenv("ASTRAFORM_EVALUATION_TOKEN", "").strip():
        raise ValueError("An installed binding and evaluation token are both required")
    if "evaluation_binding" not in AgentJourneyLaunchRequest.model_fields:
        raise ValueError("Use a customer image with Journey evaluation support")
    binding = json.loads(raw, object_pairs_hook=unique)
    scenario = binding.get("scenario") if isinstance(binding, dict) else None
    if not isinstance(scenario, dict) or scenario.get("id") != "monthly-statement-review":
        raise ValueError("Choose the installed monthly-statement-review evaluation binding")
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


def launch(client, api, output, prepare_only=False, *, profile=None, check_ins=None):
    if prepare_only and output is None:
        raise ValueError("--prepare-only requires --output")
    directory = Path(__file__).resolve().parent
    bank = os.environ.get("BANKING_BACKEND_URL", "http://localhost:8098").rstrip("/")
    binding = os.environ.get("BANKING_CUSTOMER_BINDING_KEY", "banking")
    context = os.environ.get("BANKING_CONTEXT_REF", "bank-statement-" + uuid4().hex)
    subject = os.environ.get("BANKING_SUBJECT_REF", "customer-a")
    sample_path = Path(os.environ.get("BANKING_SAMPLE_FILE", directory / "scenario.json"))
    sample = _load_scenario(sample_path, profile, check_ins)
    template = sample["launchRequestTemplate"]
    selected = selected_evaluation()
    if "evaluationBinding" in template or (selected and not sample["bankCustomerSeed"].get("quarterActivity")):
        raise ValueError("Choose the quarterly scenario and a separate installed evaluation binding")
    if selected:
        template["evaluationBinding"] = selected
    if "domainId" in template:
        domain_id = template["domainId"]
        if type(domain_id) is not str or re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", domain_id) is None:
            raise ValueError("launch.domainId must be a lowercase domain identifier of 1 to 128 characters")
    options = {key: template[key] for key in ("domainId", "decisionSchedule") if key in template}
    if options:
        # Probe the real generated model before any bank, Catalog or Journey writes.
        probe = AgentJourneyLaunchRequest.from_dict({
            "requestId": str(uuid4()), "catalogAgentId": str(uuid4()),
            "catalogRevisionId": str(uuid4()), "catalogDefinitionDigest": "sha256:" + "0" * 64,
            "instruction": "Validate launch options", **options})
        encoded = client.sanitize_for_serialization(probe)
        if encoded.get("decisionSchedule") != options.get("decisionSchedule"):
            raise ValueError("Use a compatible SDK that preserves decisionSchedule")
        if encoded.get("domainId") != options.get("domainId"):
            raise ValueError(
                "The selected Python SDK cannot preserve launch.domainId. "
                "Install astraform-sdk==0.3.7 or a newer compatible release, "
                "or deliberately omit domainId in a custom scenario; this launcher "
                "refuses to remove or manually reinsert the configured value.")
    policy = sample["launchRequestTemplate"].get("completionPolicy", {})
    if "requireCustomerFinish" in policy:
        required_finish = policy["requireCustomerFinish"]
        if type(required_finish) is not bool:
            raise ValueError("completionPolicy.requireCustomerFinish must be a Boolean")
        serialized = client.sanitize_for_serialization(AgentJourneyGoalCompletionPolicy.from_dict(policy))
        if serialized.get("requireCustomerFinish") is not required_finish:
            raise ValueError(
                "The selected Python SDK cannot preserve completionPolicy.requireCustomerFinish. "
                "Install astraform-sdk==0.3.7 or a newer compatible release; "
                "this launcher refuses to remove or change the configured value.")
    configured_tools = [tool for tool in sample["catalogDraftRequest"]["draft"]["tools"]
                        if tool.get("kind") == "MCP" and tool.get("toolName") == "get_customer_accounts"]
    if len(configured_tools) != 1:
        raise SystemExit("Sample must configure exactly one get_customer_accounts MCP grant")
    max_calls = configured_tools[0].get("maxCalls")
    if type(max_calls) is not int or not 1 <= max_calls <= 100:
        raise SystemExit("get_customer_accounts maxCalls must be an integer between 1 and 100")
    seed_path = os.environ.get("BANKING_SEED_FILE")
    seed = json.loads(Path(seed_path).read_text()) if seed_path else sample["bankCustomerSeed"]
    if seed["logicalTimeEpochMs"] != sample["launchRequestTemplate"]["logicalTimeEpochMs"]:
        raise SystemExit("Bank seed and simulation must start at the same logicalTimeEpochMs")
    catalog = sample["catalogDraftRequest"]
    catalog["requestId"] = str(uuid4())
    catalog["agentKey"] = "banking-customer-" + uuid4().hex[:12]
    sample["launchRequestTemplate"]["requestId"] = str(uuid4())
    if selected:
        check_evaluation(client, _bind_launch(template, context, subject))
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
        if any(output.iterdir()):
            raise ValueError("Launch output directory is not empty; inspect the existing run or choose a new directory")

    events = SimulationEventsApi(client)
    capabilities = json.loads(_preflight(lambda: events.inspect_public_customer_mcp_capabilities(
        binding, _request_timeout=60.0), discovery=True).to_json())
    descriptors = [tool for tool in capabilities["tools"] if tool.get("name") == "get_customer_accounts"]
    if len(descriptors) != 1 or capabilities.get("bindingKey") != binding:
        raise ValueError("Expected one get_customer_accounts descriptor for the configured MCP binding")
    descriptor = descriptors[0]
    if descriptor.get("effectClass") != "READ_ONLY" or descriptor.get("scope") != "CUSTOMER_CONTEXT":
        raise ValueError("get_customer_accounts must be READ_ONLY and CUSTOMER_CONTEXT scoped")
    binding_fields = ("bindingKey", "bindingRevision", "bindingDigest")
    descriptor_fields = ("descriptorDigest", "inputSchemaDigest", "outputSchemaDigest", "effectClass", "scope")
    for metadata, names in ((capabilities, binding_fields), (descriptor, descriptor_fields)):
        if any(not isinstance(metadata.get(name), str) or not metadata[name] or "<" in metadata[name]
               for name in names):
            raise ValueError("MCP capability metadata must contain resolved binding and descriptor identities")
    grant = {"kind": "MCP", "toolName": descriptor["name"], "maxCalls": max_calls,
             **{key: capabilities[key] for key in binding_fields},
             **{key: descriptor[key] for key in descriptor_fields}}

    if output is not None:
        # Persist operation identities before the first write. A transport error must not
        # cause this helper to generate a replacement customer or simulation.
        with (output / "session.json").open("x", encoding="utf-8") as record:
            json.dump({"apiBase": api, "bankBase": bank, "contextRef": context,
                       "subjectRef": subject, "scenario": sample}, record, indent=2)
            record.write("\n")
        evidence.save(output, "capabilities.json", capabilities)
        evidence.save(output, "bank-seed-request.json", {"contextRef": context, "subjectRef": subject, "body": seed})
    seeded = bank_request("PUT", bank + "/api/banking/v1/contexts/" + quote(context, safe="")
            + "/customers/" + quote(subject, safe=""), seed)
    evidence.save(output, "bank-seed-response.json", seeded)

    catalog["draft"]["tools"] = [grant]
    launch_request = _bind_launch(template, context, subject)
    if prepare_only:
        # The normal Java SDK caller owns all subsequent Catalog and Journey writes.
        prepared = {"catalog": catalog, "launch": launch_request}
        evidence.save(output, "prepared-scenario.json", prepared)
        print(json.dumps({"preparedScenario": str(output / "prepared-scenario.json"),
                          "catalogOrJourneyWrites": 0}, indent=2))
        return prepared

    catalog_api = AgentCatalogApi(client)
    evidence.save(output, "create-request.json", catalog)
    definition = json.loads(catalog_api.create_agent_definition(
        AgentDefinitionCreateRequest.from_dict(catalog), _request_timeout=60.0).to_json())["definition"]
    evidence.save(output, "created.json", definition)
    publish_request = {"expectedDraftVersion": definition["draftVersion"],
                       "expectedDraftSpecDigest": definition["draftSpecDigest"]}
    evidence.save(output, "publish-request.json", publish_request)
    published = json.loads(catalog_api.publish_agent_definition(
        definition["catalogAgentId"], AgentDefinitionPublishRequest.from_dict(publish_request),
        _request_timeout=60.0).to_json())["revision"]
    evidence.save(output, "published.json", published)
    _select_revision(launch_request, definition, published)
    evidence.save(output, "launch-request.json", launch_request)
    if output is None:
        # Retain a recovery ID even if the launch response never arrives.
        print(f"Launch request ID {launch_request['requestId']}", file=sys.stderr, flush=True)
    return _submit_launch(client, api, output, launch_request)


def resume_launch(client, api, output):
    if any((output / name).exists() for name in ("launch.json", "manifest.json", "run.json")):
        raise ValueError("This directory already has a run. Use --inspect with its run ID.")

    def read(name):
        return json.loads((output / name).read_text(encoding="utf-8"))

    try:
        session = read("session.json")
        saved = read("launch-request.json")
        bank = os.environ.get("BANKING_BACKEND_URL", "http://localhost:8098").rstrip("/")
        if session["apiBase"] != api or session["bankBase"] != bank:
            raise ValueError("Deployment changed")
        expected = _bind_launch(session["scenario"]["launchRequestTemplate"],
                                session["contextRef"], session["subjectRef"])
        _select_revision(expected, read("created.json"), read("published.json"))
        if json.dumps(saved, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise ValueError("Saved request changed")
    except (KeyError, AttributeError, TypeError, ValueError, OSError):
        raise ValueError("Expected the original deployment and unchanged launch files in --output.") from None
    if saved.get("evaluationBinding") != selected_evaluation():
        raise ValueError("Restore the original evaluation selection before resuming")
    if "evaluationBinding" in saved:
        client.configuration.access_token = os.environ["ASTRAFORM_EVALUATION_TOKEN"]
    return _submit_launch(client, api, output, saved)


def _submit_launch(client, api, output, launch_request):
    request = AgentJourneyLaunchRequest.from_dict(launch_request)
    if client.sanitize_for_serialization(request) != launch_request:
        raise ValueError("The SDK cannot preserve the original launch request.")
    journeys = AgentJourneysApi(client)
    result = json.loads(_preflight(lambda: journeys.launch_agent_journey(
        request, _request_timeout=60.0), discovery=False).to_json())
    identity = ("requestId", "catalogAgentId", "catalogRevisionId", "catalogDefinitionDigest")
    if any(result.get(key) != launch_request[key] for key in identity):
        raise ValueError("Launch response does not match the saved request. Inspect the original request ID.")
    tool_context = launch_request["toolContexts"][0]
    evidence.save(output, "launch.json", result)
    evidence.save(output, "manifest.json", {"apiBase": api, "runId": result["runId"],
                                  "catalogAgentId": result["catalogAgentId"],
                                  "catalogRevisionId": result["catalogRevisionId"],
                                  "launchRequestId": launch_request["requestId"],
                                  "contextRef": tool_context["contextRef"], "subjectRef": tool_context["subjectRef"]})
    print(json.dumps({"catalogAgentId": result["catalogAgentId"],
                      "catalogRevisionId": result["catalogRevisionId"],
                      "launch": {"requestId": launch_request["requestId"], "runId": result["runId"]}}, indent=2))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", help="Customer ID from customers.json (defaults to the first entry)")
    parser.add_argument("--check-ins", choices=["off", *map(str, range(1, 13))], metavar="off|DAYS",
                        help="Check in 1–12 days before each in-quarter deadline or turn off (default from scenario.json)")
    parser.add_argument("--output", type=Path, help="Save requests and evidence; use an empty directory for a new launch")
    parser.add_argument("--prepare-only", action="store_true",
                        help="Seed the bank and resolve SDK tool grants for a Java caller; do not create or launch a customer")
    parser.add_argument("--wait", action="store_true", help="Wait for this run and its terminal evidence export")
    parser.add_argument("--inspect", metavar="RUN_ID", help="Read an existing run; never seed, create, publish or launch")
    parser.add_argument("--resume-launch", action="store_true",
                        help="Submit only the original unconfirmed launch from --output to the same installation")
    parser.add_argument("--timeout", type=float, default=8220, help="Maximum inspection/wait seconds (default: 8220)")
    args = parser.parse_args(argv)
    if (args.profile is not None or args.check_ins is not None) and (args.inspect is not None or args.resume_launch):
        parser.error("--profile and --check-ins apply only to a new customer")
    if args.prepare_only and (args.wait or args.inspect):
        parser.error("--prepare-only cannot be combined with --wait or --inspect")
    if args.resume_launch and (args.prepare_only or args.inspect is not None):
        parser.error("--resume-launch cannot be combined with --prepare-only or --inspect")
    if (args.wait or args.inspect or args.prepare_only or args.resume_launch) and args.output is None:
        parser.error("--wait, --inspect, --prepare-only and --resume-launch require --output")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be a positive finite number of seconds")
    api = os.environ.get("ASTRAFORM_API_BASE", "http://localhost:8484").rstrip("/")
    # Preserve the earlier helper's accepted API bases.
    for suffix in ("/api/dashboard", "/api"):
        if api.endswith(suffix):
            api = api[:-len(suffix)]
            break
    with ApiClient(Configuration(host=api, retries=0)) as client:
        if args.prepare_only:
            launch(client, api, args.output, prepare_only=True, profile=args.profile, check_ins=args.check_ins)
            return 0
        run_id = args.inspect
        if run_id is None:
            if args.resume_launch:
                accepted = resume_launch(client, api, args.output)
            else:
                accepted = launch(client, api, args.output, profile=args.profile, check_ins=args.check_ins)
            run_id = accepted["runId"] if args.wait else None
        if run_id is not None:
            try:
                return evidence.inspect_run(client, api, run_id, args.output, args.wait, args.timeout)
            except TimeoutError as error:
                print(f"Wait stopped: {error}. Continue with --inspect {run_id} --output {args.output}.", file=sys.stderr)
                return 3
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ApiException as error:
        print(f"Astraform API/client failure: HTTP {error.status}. "
              "Keep the saved requests; do not launch a replacement after an uncertain response.", file=sys.stderr)
        raise SystemExit(1) from None
    except (TransportError, URLError, OSError, ValueError) as error:
        # SDK validation and transport errors can include request data and URLs.
        detail = str(error) if type(error) is ValueError else type(error).__name__
        print(f"Client failure: {detail}. Keep the saved requests and inspect an accepted run instead of relaunching.", file=sys.stderr)
        raise SystemExit(1) from None
