"""Configure the demo shop and run a case with the supplied SDK image."""
import argparse
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SHOPS = {"day-30": "support-a", "day-31": "support-b", "last-day": "support-c"}
POLICY_GOALS = runpy.run_path(str(ROOT / "outcomes.py"))["POLICY_GOALS"]
records = runpy.run_path(str(ROOT / "shop-records.py"))
evaluate = records["evaluate"]
OBJECTIVES = ("register-return", "request-review", *POLICY_GOALS)
RETURN_TOOLS = ("available", "manual-review", "unavailable")
A2A = "simulation.event.runtime.a2a."


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Use unique JSON fields and customer IDs")
    return fields


def check_profile_ids(names):
    # IDs are both directory names and registry keys with a generated 13-character suffix.
    if not names:
        raise ValueError("Set at least one customer in customers.json")
    for name in names:
        if (not isinstance(name, str) or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,114}", name)
                or name in SHOPS or name == "all"):
            raise ValueError("Use lowercase customer IDs in customers.json without reserved case names")


def load_customers(path):
    data = path.read_bytes()
    customers = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(customers, dict):
        raise ValueError("Specify a JSON object keyed by customer ID in customers.json")
    check_profile_ids(customers)
    for name, customer in customers.items():
        if not isinstance(customer, dict) or set(customer) - {"situation", "knowledge", "constraints"} != {"persona", "goal"}:
            raise ValueError(f"Check persona, goal and optional situation, knowledge and constraints for {name} in customers.json")
        fields = [("persona", customer["persona"], 255)]
        if "situation" in customer:
            fields.append(("situation", customer["situation"], 500))
        for key in ("knowledge", "constraints"):
            entries = customer.get(key, [])
            if not isinstance(entries, list) or len(entries) > 8:
                raise ValueError(f"Use a list of up to eight entries for {name}'s {key} in customers.json")
            fields.extend((key, text, 300) for text in entries)
        for field, value, limit in fields:
            if (not isinstance(value, str) or not value.strip() or len(value) > limit
                    or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", value)):
                raise ValueError(f"Give {name} a nonblank {field} of up to {limit} characters in customers.json")
        if customer["goal"] not in OBJECTIVES:
            raise ValueError(f"Choose one of {', '.join(OBJECTIVES)} for {name} in customers.json")
    return customers, sha256(data).hexdigest()


def load_last_day(path):
    data = path.read_bytes()
    scenario = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(scenario, dict) or "profiles" in scenario:
        raise ValueError("Use the shared last-day.json and define customers in customers.json")
    objectives = scenario.get("objectives")
    if not isinstance(objectives, dict) or set(objectives) != set(OBJECTIVES):
        raise ValueError(f"Define {', '.join(OBJECTIVES)} in last-day.json")
    for name, objective in objectives.items():
        if (not isinstance(objective, dict)
                or not all(isinstance(objective.get(k), str) and objective[k].strip() for k in ("goal", "description"))
                or not isinstance(objective.get("constraints", []), list)
                or any(not isinstance(c, str) or not c.strip() for c in objective.get("constraints", []))):
            raise ValueError(f"Check the {name} objective in last-day.json")
        conditions = objective.get("partnerResponseConditions")
        if (not isinstance(conditions, list) or not conditions
                or any(not isinstance(c, dict) or set(c) != {"pointer", "oneOf"}
                       or not isinstance(c["pointer"], str) or not c["pointer"].startswith("/")
                       or not isinstance(c["oneOf"], list) or not c["oneOf"] for c in conditions)):
            raise ValueError(f"Check the {name} response conditions in last-day.json")
        # A general policy question needs no proof of purchase. Actions must target the navy pair.
        if name in POLICY_GOALS:
            required = {"/policyTopic": POLICY_GOALS[name], "/action": "ANSWER", "/registered": False}
        elif name == "request-review":
            required = {"/orderMatched": True, "/orderColour": "navy", "/action": "ESCALATE", "/registered": False}
        else:
            required = {"/orderMatched": True, "/orderColour": "navy", "/action": "REGISTER",
                        "/toolResult": "REGISTERED", "/registered": True}
        values = {c["pointer"]: c["oneOf"] for c in conditions}
        if (len(values) != len(conditions) or values.keys() != required.keys()
                or any(values[key] != [value] or type(values[key][0]) is not type(value)
                       for key, value in required.items())):
            raise ValueError(f"Check the {name} evidence in last-day.json")
    launch = scenario.get("launch")
    schema = scenario.get("contactSchema")
    if not isinstance(launch, dict) or not isinstance(schema, dict):
        raise ValueError("Check launch and contactSchema in last-day.json")
    policy = launch.get("completionPolicy")
    if not isinstance(policy, dict):
        raise ValueError("Check the completion policy in last-day.json")
    if (policy.get("requestFactBindingMode") != "VALIDATE" or policy.get("requestFactBindings") != []
            or launch.get("facts") != {"itemCondition": "unopened"}
            or not isinstance(schema.get("properties"), dict) or set(schema["properties"]) != {"contactMethod", "intent"}
            or not isinstance(schema.get("required"), list) or set(schema["required"]) != {"contactMethod", "intent"}
            or schema.get("additionalProperties") is not False):
        raise ValueError("Keep purchase details out of shared facts and automatic requests in last-day.json")
    conditions = policy.get("partnerResponseConditions")
    if conditions != [{"pointer": "/schemaVersion", "oneOf": ["support.return-case.v1"]}]:
        raise ValueError("Check the shared reply schema in last-day.json")
    return scenario, sha256(data).hexdigest()


def saved_objectives(connection):
    profiles = connection.get("profiles")
    if profiles is None:
        # Original installations stored one directory per customer, all seeking registration.
        profiles = sorted(p.name for p in (ROOT / "runs").iterdir() if p.is_dir() and p.name not in SHOPS)
    if not isinstance(profiles, (dict, list)):
        raise ValueError("Check the customer list in runs/connection.json")
    check_profile_ids(profiles)
    if isinstance(profiles, list):
        if len(set(profiles)) != len(profiles):
            raise ValueError("Duplicate customer IDs in runs/connection.json")
        return dict.fromkeys(profiles, "register-return")
    if any(goal not in OBJECTIVES for goal in profiles.values()):
        raise ValueError("Check customer goals in runs/connection.json")
    return profiles


def configured_customers(connection):
    customers, digest = load_customers(ROOT / "customers.json")
    if (connection.get("customersSha256", digest) != digest
            or saved_objectives(connection) != {key: value["goal"] for key, value in customers.items()}):
        raise ValueError("Restore the original customers.json or configure a fresh installation")
    if ("lastDaySha256" in connection
            and sha256((ROOT / "last-day.json").read_bytes()).hexdigest() != connection["lastDaySha256"]):
        raise ValueError("Restore the original last-day.json or configure a fresh installation")
    return customers


def env(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or key in values or not re.fullmatch("[A-Z][A-Z0-9_]*", key):
            raise ValueError(f"Check entries in {path.name}")
        values[key] = value
    return values


def starter_inputs(*, require_files=True):
    """Use the same files from their source directories or the self-contained archive."""
    if (ROOT / "release.env").exists():
        image = env(ROOT / "release.env")["TOOLS_IMAGE"]
        if json.loads((ROOT / "image-lock.json").read_text()) != {"tools": image}:
            raise ValueError("The tools image does not match image-lock.json")
        if not re.fullmatch(r"ghcr\.io/astraform/[a-z0-9-]+@sha256:[0-9a-f]{64}", image):
            manifest = json.loads((ROOT / "bundle-manifest.json").read_text())
            if manifest.get("localVerificationOnly") is not True or not re.fullmatch(
                    r"astraform/retail-returns-tools:local-[a-f0-9]{12}", image):
                raise ValueError("Use a digest-pinned Astraform tools image")
            if require_files:
                installed = subprocess.check_output(
                    ["docker", "image", "inspect", image, "--format", "{{.Id}}"], text=True).strip()
                if installed != manifest["localImageIds"]["tools"]:
                    raise ValueError("The locally built tools image has changed")
        agent = provider = ROOT
    else:
        repo = ROOT.parents[1]
        image = "astraform/retail-returns-tools:source"
        agent = repo / "agents/retail-returns"
        provider = repo / "providers/retail-returns"
    helper = ROOT / "customer-run-evidence.py"
    for path in (agent / "retailer.py", provider / "order.json", provider / "lookup.py", ROOT / "run-customer.py",
                 ROOT / "scenario.json", ROOT / "last-day.json", ROOT / "outcomes.py", ROOT / "shop-records.py", helper):
        if require_files and not path.is_file():
            raise ValueError(f"Missing starter file {path}. Include all three retail returns folders or extract the archive.")
    return {"TOOLS_IMAGE": image, "RETAIL_AGENT_DIR": str(agent), "RETAIL_PROVIDER_DIR": str(provider),
            "RETAIL_INTEGRATION_DIR": str(ROOT), "EVIDENCE_HELPER": str(helper)}


def model_settings(platform):
    profile = env(platform / ".env")["ASTRAFORM_MODEL_PROFILE"]
    model = env(platform / "private/model.env")
    endpoint = model["AI_BASE_URL"].rstrip("/")
    timeout = model["AI_RESPONSE_TIMEOUT"]
    if not re.fullmatch(r"[1-9][0-9]{0,2}s", timeout) or int(timeout[:-1]) > 900:
        raise ValueError("Use an AI_RESPONSE_TIMEOUT of 1s to 900s")
    invocation = model["AGENT_RUNTIME_MODEL_INVOCATION_TIMEOUT"]
    if not re.fullmatch(r"[1-9][0-9]{0,2}s", invocation) or int(invocation[:-1]) > 900:
        raise ValueError("Use a model invocation timeout of 1s to 900s")
    key = ""
    effort = model.get("AI_CHAT_REASONING_EFFORT", "")
    if profile == "gemini":
        key = model["GEMINI_API_KEY"]
        if not key or not endpoint.startswith("https://"):
            raise ValueError("Set the Platform model key and use an HTTPS model endpoint")
    elif profile == "ollama":
        if not endpoint.endswith("/v1"):
            endpoint += "/v1"
        # The shop uses Ollama's OpenAI-compatible endpoint, which ignores the native think flag.
        if model.get("AI_CHAT_THINK", "").lower() == "false":
            effort = "none"
    else:
        raise ValueError("Choose a supported Platform model profile")
    return {
        "MODEL_TIMEOUT": str(max(int(invocation[:-1]), int(timeout[:-1]))),
        "MODEL_BINDING": model["AI_MODEL_BINDING_KEY"],
        "RETAIL_LLM_BASE_URL": endpoint,
        "RETAIL_LLM_MODEL": model["AI_CHAT_MODEL"],
        "RETAIL_LLM_AUTH_TYPE": "bearer" if key else "none",
        "RETAIL_LLM_API_KEY": key,
        "RETAIL_LLM_TIMEOUT_SECONDS": timeout[:-1],
        "RETAIL_LLM_MAX_OUTPUT_TOKENS": model["AI_CHAT_MAX_OUTPUT_TOKENS"],
        "RETAIL_LLM_REASONING_EFFORT": effort,
    }


def initialize(platform, return_tool="available"):
    if return_tool not in RETURN_TOOLS:
        raise ValueError("Choose a supported return tool setting")
    customers, digest = load_customers(ROOT / "customers.json")
    last_day, scenario_digest = load_last_day(ROOT / "last-day.json")
    platform = platform.resolve()
    project = env(platform / ".env")["COMPOSE_PROJECT_NAME"]
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,62}", project):
        raise ValueError("Use an initialized Platform directory")
    inputs = starter_inputs()
    model = model_settings(platform)
    runtime = platform / "private/runtime.properties"
    original = runtime.read_text(encoding="utf-8")
    if any(line.lstrip().startswith(A2A) for line in original.splitlines()):
        raise ValueError("Existing A2A settings preserved. Use a fresh Platform installation.")
    name = "astraform-retail-" + secrets.token_hex(5)
    # A blocked registration gives the shop AI one further decision in the same exchange.
    timeout = min(900, max(150, 2 * int(model["RETAIL_LLM_TIMEOUT_SECONDS"]) + 30))
    lines = ["", f"# Retail returns {name}", f"{A2A}request-timeout={timeout}s", f"{A2A}poll-timeout={timeout}s"]
    provider = Path(inputs["RETAIL_PROVIDER_DIR"])
    order = json.loads((provider / "order.json").read_text(), object_pairs_hook=unique_fields)
    if (not runpy.run_path(str(provider / "lookup.py"))["valid_references"](order)
            or not order.get("otherOrders")
            or {k: v for k, v in order.items() if k not in ("colour", "references", "otherOrders")} != {
                "orderId": "order-1001", "item": "headphones", "deliveredOn": "2026-09-09"}):
        raise ValueError("Use the original day 30 order")
    schema = json.dumps(last_day["contactSchema"], separators=(",", ":"))
    runs = ROOT / "runs"
    runs.mkdir(mode=0o700, exist_ok=False)
    for case, target in SHOPS.items():
        prefix = f"{A2A}targets.{target}."
        shop = f"{name}-{target}"
        lines.extend([f"{prefix}base-url=http://{shop}:8099", f"{prefix}binding-revision={shop}",
                      f"{prefix}allow-insecure-http=true", f"{prefix}customer-reply-pointer=/answer",
                      f"{prefix}token={secrets.token_hex(32)}"])
        if case == "last-day":
            lines.append(f"{prefix}input-schema-json={schema}")
        snapshot = order.copy()
        if case != "last-day":
            snapshot.pop("otherOrders")
            snapshot.pop("colour")
        if case == "day-31":
            snapshot["deliveredOn"] = (date.fromisoformat(order["deliveredOn"]) - timedelta(days=1)).isoformat()
        (runs / case / "state").mkdir(mode=0o700, parents=True)
        (runs / case / "order.json").write_text(json.dumps(snapshot, indent=2) + "\n")
    for profile in customers:
        (runs / profile).mkdir(mode=0o700)
    connection = {"platform": str(platform), "project": project, "name": name, "returnTool": return_tool,
                  "profiles": {key: value["goal"] for key, value in customers.items()},
                  "customersSha256": digest, "lastDaySha256": scenario_digest}
    (runs / "connection.json").write_text(json.dumps(connection, indent=2) + "\n")
    with runtime.open("a", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    first = next(iter(customers))
    print(f"Retail returns configured. Start Platform, then use ./starter.sh run {first} or ./starter.sh run all.")


def evaluation_options(settings):
    """Read the operator pin once per batch and pass only variable names to Compose."""
    supplied = os.environ.get("ASTRAFORM_EVALUATION_BINDING_FILE")
    token = os.environ.get("ASTRAFORM_EVALUATION_TOKEN")
    if supplied is None and token is None:
        return []
    if not supplied or not token or not token.strip():
        raise ValueError("Provide both the installed evaluation binding file and evaluation token")
    if token == os.environ.get("ASTRAFORM_OBSERVATION_TOKEN"):
        raise ValueError("Use a separate shop reader credential")
    data = Path(supplied).read_bytes()
    if not 0 < len(data) <= 4096:
        raise ValueError("Invalid evaluation binding file")
    settings["ASTRAFORM_EVALUATION_BINDING"] = data.decode("utf-8")
    settings["ASTRAFORM_EVALUATION_TOKEN"] = token
    return ["-e", "ASTRAFORM_EVALUATION_BINDING", "-e", "ASTRAFORM_EVALUATION_TOKEN"]


def compose_settings(connection, action, shop_case):
    platform = Path(connection["platform"])
    project = connection["project"]
    target = SHOPS[shop_case]
    shop = connection["name"] + "-" + target
    inputs = starter_inputs(require_files=action != "down")
    settings = dict(os.environ, **inputs, CASE=shop_case, SHOP_NAME=shop,
                    SHOP_DATA=shop_case, CUSTOMER_PROFILE="", CUSTOMER_JSON="",
                    LAST_DAY_SHA256=connection.get("lastDaySha256", ""),
                    RETAIL_CASE_DB="/cases/returns.sqlite3" if shop_case == "last-day" else "",
                    RETAIL_RETURN_TOOL=connection["returnTool"] if shop_case == "last-day" else "available",
                    STATE_ACCESS="rw" if shop_case == "last-day" else "ro",
                    SHOP_TARGET=target, ASTRAFORM_NETWORK=project + "_default",
                    LOCAL_UID=str(os.getuid()), LOCAL_GID=str(os.getgid()))
    command = ["docker", "compose", "--project-name", shop, "--env-file", os.devnull, "-f", str(ROOT / "compose.yaml")]
    if action != "refresh":
        settings.pop("ASTRAFORM_OBSERVATION_TOKEN", None)
    if action in ("down", "refresh"):
        return command, settings
    binding = shop_binding(connection, target)
    settings.update(model_settings(platform), RETAIL_AGENT_TOKEN=binding["token"])
    return command, settings


def shop_binding(connection, target):
    platform = Path(connection["platform"])
    shop = connection["name"] + "-" + target
    if connection["project"] != env(platform / ".env")["COMPOSE_PROJECT_NAME"]:
        raise ValueError("Use the original Platform installation")
    prefix = f"{A2A}targets.{target}."
    runtime = (platform / "private/runtime.properties").read_text()
    binding = dict(line[len(prefix):].split("=", 1) for line in runtime.splitlines() if line.startswith(prefix))
    if binding["binding-revision"] != shop or binding["base-url"] != f"http://{shop}:8099":
        raise ValueError("The configured retailer has changed")
    return binding


def refresh_tickets(connection, case, *, required=False):
    """Run the authorised reader separately from both the shop and customer."""
    token = os.environ.get("ASTRAFORM_OBSERVATION_TOKEN", "")
    if not token.strip():
        if required:
            raise ValueError("Set ASTRAFORM_OBSERVATION_TOKEN for the independent shop reader")
        if "ASTRAFORM_EVALUATION_BINDING_FILE" in os.environ:
            print("No shop reader configured. Use ./starter.sh refresh later for bound tickets.")
        return True
    if token == os.environ.get("ASTRAFORM_EVALUATION_TOKEN"):
        raise ValueError("Use a separate shop reader credential")
    profiles = saved_objectives(connection)
    if case != "all":
        if case not in profiles:
            raise ValueError("Choose a saved customer ID or all")
        profiles = {case: profiles[case]}
    command, settings = compose_settings(connection, "refresh", "last-day")
    settings["SHOP_BINDING"] = shop_binding(connection, SHOPS["last-day"])["binding-revision"]
    settings.pop("ASTRAFORM_EVALUATION_TOKEN", None)
    complete = True
    for profile, objective in profiles.items():
        folder = ROOT / "runs" / profile
        if not (folder / "launch.json").is_file():
            if case != "all" and required:
                raise ValueError("No saved launch for this customer")
            continue
        session = json.loads((folder / "session.json").read_bytes(), object_pairs_hook=unique_fields)
        if "evaluationBinding" not in session["launch"]:
            if case != "all" and required:
                raise ValueError("No evaluation configured for this journey")
            continue
        if not required:
            if not (folder / "outcome.json").is_file():
                continue
            report = json.loads((folder / "outcome.json").read_bytes(), object_pairs_hook=unique_fields)
            if not report.get("ticket"):
                continue
        code = subprocess.call([*command, "run", "--rm", "-T", "--no-deps",
                                "-e", "ASTRAFORM_OBSERVATION_TOKEN", "ticket-reader"],
                               env=dict(settings, CASE=profile, OBJECTIVE=objective))
        if code:
            complete = False
            print(f"{profile.title()} — Check the original ticket. Retry ./starter.sh refresh {profile}.")
    return complete


def customer_settings(settings, name, customer):
    # Pass one record to the customer container and keep literal dollars out of Compose interpolation.
    payload = json.dumps({"id": name, **customer}, ensure_ascii=True).replace("$", r"\u0024")
    return dict(settings, CASE=name, CUSTOMER_PROFILE=name, CUSTOMER_JSON=payload)


def compose(action, case):
    connection = json.loads((ROOT / "runs/connection.json").read_text())
    customer = None
    if case not in SHOPS:
        customer = configured_customers(connection).get(case)
        if customer is None:
            raise ValueError("Choose a configured customer ID from customers.json")
    command, settings = compose_settings(connection, action, "last-day" if customer else case)
    if action == "down":
        return subprocess.call([*command, "down"], env=settings)
    exists = (ROOT / "runs" / case / "session.json").exists()
    if (action == "resume") != exists:
        raise ValueError(f"Use ./starter.sh {'resume' if exists else 'run'} {case}")
    options = evaluation_options(settings)
    if options and not customer:
        raise ValueError("Choose a customer from customers.json for a handoff evaluation")
    subprocess.run([*command, "up", "-d", "--wait", "retailer"], env=settings, check=True)
    if customer:
        settings = customer_settings(settings, case, customer)
    code = subprocess.call([*command, "run", "--rm", "-T", *options, "customer", action], env=settings)
    if customer and not refresh_tickets(connection, case):
        return code or 1
    return code


def run_all(concurrency):
    """Launch only fresh profiles. A saved session always requires explicit recovery."""
    connection = json.loads((ROOT / "runs/connection.json").read_text())
    profiles = configured_customers(connection)
    if not 1 <= concurrency <= len(profiles):
        raise argparse.ArgumentTypeError(f"Choose --concurrency between 1 and {len(profiles)}")
    pending = deque()
    for profile in profiles:
        folder = ROOT / "runs" / profile
        if (folder / "session.json").is_file():
            print(f"{profile.title()} already started. Keeping the saved session.")
        elif any(folder.iterdir()):
            raise ValueError(f"Check runs/{profile} before continuing. Files exist without a session.")
        else:
            pending.append(profile)

    failed = False
    if pending:
        command, settings = compose_settings(connection, "run", "last-day")
        options = evaluation_options(settings)
        subprocess.run([*command, "up", "-d", "--wait", "retailer"], env=settings, check=True)
        customer = [*command, "run", "--rm", "-T", "--no-deps", *options, "customer", "run"]

        def execute(profile):
            code = subprocess.call(customer, env=customer_settings(settings, profile, profiles[profile]),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            # Keep the reader in this customer's slot. A long queue must not consume
            # the evidence window or resubmit observations for previously saved runs.
            if options and not refresh_tickets(connection, profile):
                return code or 1
            return code

        # Queue no extra work. Interrupting the batch must leave unstarted customers untouched.
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            active = {}
            while pending or active:
                while pending and len(active) < concurrency:
                    profile = pending.popleft()
                    print(f"Starting {profile.title()}. See runs/{profile}/launch.json for the run ID.", flush=True)
                    child = pool.submit(execute, profile)
                    active[child] = profile
                for child in wait(active, return_when=FIRST_COMPLETED).done:
                    profile = active.pop(child)
                    try:
                        code = child.result()
                    except OSError:
                        code = 1
                    if code:
                        failed = True
                        print(f"{profile.title()} did not succeed. Check runs/{profile} and the summary.", flush=True)
    return 0 if compare(batch=True) and not failed else 1


def display_code(value, *choices):
    """Keep saved free text and private identifiers out of the comparison."""
    return value if value in choices else "UNKNOWN"


def compare(*, batch=False):
    """Show saved outcomes without starting services or making model calls."""
    passed = True
    invalid = []
    outcomes = runpy.run_path(str(ROOT / "outcomes.py"))
    connection = json.loads((ROOT / "runs/connection.json").read_text())
    print(f"{'Customer':<10} {'Objective':<16} {'Outcome':<18} {'Platform':<12} "
          f"{'Check':<11} {'Reported ticket':<16} Channel → Shop action [return tool]")
    for profile, objective in saved_objectives(connection).items():
        folder = ROOT / "runs" / profile
        label = f"{profile.title():<10} {objective:<16}"
        if not (folder / "outcome.json").is_file():
            status = "NO REPORT" if (folder / "session.json").exists() else "NOT RUN"
            passed = False
            if batch:
                action = "resume" if status == "NO REPORT" else "run"
                status += f" — Check setup, then use ./starter.sh {action} {profile}"
            print(f"{label} {status}")
            continue
        try:
            report = json.loads((folder / "outcome.json").read_text(), object_pairs_hook=unique_fields)
            launch = json.loads((folder / "launch.json").read_text(), object_pairs_hook=unique_fields)
            if (report["customer"] != profile.title() or report["runId"] != launch["runId"]
                    or report.get("objective", "register-return") != objective):
                raise ValueError(f"Check the saved result for {profile}")
            if batch:
                session = json.loads((folder / "session.json").read_text())
                if (session["launch"]["requestId"] != launch["requestId"]
                        or session.get("objective", "register-return") != objective):
                    raise ValueError(f"Check the saved session for {profile}")
            customer, shop = evaluate(folder, launch, report, outcomes)
            if not outcomes["success"](report) or "ISSUE" in (customer[0], shop[0]):
                check = "FAIL"
            elif (customer[0], shop[0]) == ("CLEAR", "MATCH"):
                check = "PASS"
            else:
                check = "INCOMPLETE"
            if check != "PASS":
                passed = False
            steps = []
            for step in report["interactions"]:
                if step["status"] == "ANSWERED":
                    result = display_code(step["toolResult"], "NOT_ATTEMPTED", "NOT_AUTHORISED",
                                          "ALREADY_REGISTERED", *outcomes["TOOL_RESULTS"].values())
                    tool = "" if result == "NOT_ATTEMPTED" else f" [{result}]"
                    closing = " (CLOSE)" if step.get("intent") == "CLOSE" else ""
                    channel = display_code(step["contactMethod"], "CHAT", "CALL_STORE")
                    action = display_code(step["action"], "ANSWER", "REGISTER", "ESCALATE")
                    steps.append(f"{channel}{closing} → {action}{tool}")
            ticket = "QUEUED" if report["ticket"] else "—"
            outcome = display_code(report["outcome"], "ANSWERED", "REGISTERED", "ESCALATED", "ABANDONED",
                                   "LIMIT_REACHED", "FAILED", "UNRESOLVED", "INVALID_EVIDENCE")
            status = display_code(report["status"], "COMPLETED", "FAILED", "CANCELLED", "STOPPED", "TIMED_OUT")
            goal = display_code(report.get("goal"), "ACHIEVED", "ABANDONED", "NO_PROGRESS", "LIMIT_REACHED",
                                "TIMED_OUT", "EXECUTION_FAILED")
            print(f"{label} {outcome:<18} {status:<12} "
                  f"{check:<11} {ticket:<16} {', '.join(steps) or '—'}")
            print(f"  Goal {goal}  |  Customer {customer[0]} — {customer[1]}")
            print(f"  Shop records {shop[0]} — {shop[1]}")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            passed = False
            invalid.append(profile)
            print(f"{label} Invalid saved result. Check runs/{profile} before resuming.")
    if invalid and not batch:
        raise ValueError(f"Check the saved results for {', '.join(invalid)}")
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", type=Path, help="Freshly configured Platform directory")
    parser.add_argument("--return-tool", choices=RETURN_TOOLS, help="Shop registration tool condition for all profiles")
    parser.add_argument("action", nargs="?", choices=["run", "resume", "compare", "refresh", "down"])
    parser.add_argument("case", nargs="?", help="Customer ID from customers.json, all, day-30 or day-31")
    parser.add_argument("--concurrency", type=int,
                        help="Maximum simultaneous customers for run all (1 through profile count, default 1)")
    args = parser.parse_args()
    if (args.action == "refresh" and args.case and not args.platform and not args.return_tool
            and args.concurrency is None):
        connection = json.loads((ROOT / "runs/connection.json").read_text(), object_pairs_hook=unique_fields)
        return 0 if refresh_tickets(connection, args.case, required=True) else 1
    if args.case == "all" or args.concurrency is not None:
        if args.action != "run" or args.case != "all" or args.platform or args.return_tool:
            parser.error("Use ./starter.sh run all [--concurrency N]")
        try:
            return run_all(1 if args.concurrency is None else args.concurrency)
        except argparse.ArgumentTypeError as error:
            parser.error(str(error))
    if args.return_tool and not args.platform:
        parser.error("Set --return-tool with --platform during setup")
    if args.platform and not args.action:
        initialize(args.platform, args.return_tool or "available")
    elif not args.platform and args.action == "down" and not args.case:
        return max(compose("down", case) for case in SHOPS)
    elif not args.platform and args.action == "compare" and not args.case:
        compare()
    elif not args.platform and args.action in ("run", "resume") and args.case:
        if args.case == "last-day":
            parser.error("Choose a configured customer ID from customers.json")
        return compose(args.action, args.case)
    else:
        parser.error("Choose --platform PATH, run CASE, resume CASE, refresh CASE, compare or down")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Interrupted. Runs may still be active. Check the dashboard and saved sessions before resuming.")
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Retail setup failed. {error}")
