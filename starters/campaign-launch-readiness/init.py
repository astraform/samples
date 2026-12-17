"""Connect the campaign starter and run independent launch-readiness reviews."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from hashlib import sha256
import math
import runpy
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def env(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith("#"))


def initialize(platform, model=None):
    platform = platform.resolve()
    if (ROOT / ".env").exists():
        raise ValueError("Starter is already initialized; existing credentials and connections were preserved")
    if not all((ROOT / name).is_file() for name in ("release.env", "image-lock.json", "starter-config.json")):
        raise ValueError("Use the packaged marketing starter archive with its image lock and configuration")
    configuration = json.loads((ROOT / "starter-config.json").read_text())
    if (configuration.get("schemaVersion") != "astraform.marketing-starter.configuration.v1"
            or configuration.get("scenario") not in {"scheduled", "current"}
            or configuration.get("domainId") != "marketing-ops"
            or configuration.get("domainPort") != 8090 or configuration.get("agencyPort") != 8091):
        raise ValueError("Invalid packaged marketing starter configuration")
    profiles = runpy.run_path(str(ROOT / "customers.py"))
    customers, customer_hash = profiles["load_customers"](ROOT / "customers.json")
    scenario = (ROOT / "scenario.json").read_bytes()
    for name, person in customers.items():
        profiles["apply_customer"](json.loads(scenario, object_pairs_hook=profiles["unique_fields"]), name, person)
    settings = env(platform / ".env")
    project = settings.get("COMPOSE_PROJECT_NAME", "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", project):
        raise ValueError("Platform .env has no valid initialized Compose project name")
    customer_profile = settings.get("ASTRAFORM_MODEL_PROFILE")
    if model is None:
        model = customer_profile
    if model not in ("gemini", "ollama"):
        raise ValueError("Cannot select a partner profile from platform .env. Specify --model gemini or --model ollama")
    runtime = platform / "private/runtime.properties"
    existing = runtime.read_text()
    active = [line.strip() for line in existing.splitlines()
              if line.strip() and not line.lstrip().startswith(("#", "!"))]
    conflicts = ("simulation.event.runtime.domain.bindings.marketing-ops.",
                 "simulation.event.runtime.a2a.targets.creative-agency.",
                 "simulation.event.runtime.a2a.request-timeout", "simulation.event.runtime.a2a.poll-timeout")
    if any(line.startswith(conflicts) for line in active):
        raise ValueError("Platform already has marketing bindings or an A2A timeout; preserve it and configure manually")
    profile_path = ROOT / f"models/{model}.env.example"
    partner = profile_path.read_text()
    profile = env(profile_path)
    agent_timeout = int(profile.get("CREATIVE_AGENCY_A2A_AGENT_TIMEOUT_SECONDS", "140"))
    if not 5 <= agent_timeout <= 900:
        raise ValueError("CREATIVE_AGENCY_A2A_AGENT_TIMEOUT_SECONDS must be between 5 and 900")
    # Allow time to return a slow local reply within Runtime's 15-minute limit.
    transport_timeout = min(900, agent_timeout + 30) if model == "ollama" else agent_timeout
    timeout = f"{max(150, transport_timeout)}s"
    name = "astraform-marketing-" + secrets.token_hex(5)
    token = secrets.token_hex(32)
    revision = profile.get("CREATIVE_AGENCY_LLM_BINDING_REVISION", name + "-v1")
    if not re.fullmatch(r"[A-Za-z0-9._:/-]{1,160}", revision):
        raise ValueError("Invalid partner binding revision in selected model profile")
    schema = json.dumps(json.loads((ROOT / "input.schema.json").read_text()), separators=(",", ":"))
    schema = schema.replace(chr(92), chr(92) * 2)
    bindings = "\n# Marketing starter: " + name + "\n" + "\n".join([
        f"simulation.event.runtime.domain.bindings.marketing-ops.base-url=http://{name}-domain:8090",
        "simulation.event.runtime.domain.bindings.marketing-ops.domain-id=marketing-ops",
        f"simulation.event.runtime.domain.bindings.marketing-ops.binding-revision={revision}",
        "simulation.event.runtime.domain.bindings.marketing-ops.allow-insecure-http=true",
        f"simulation.event.runtime.a2a.targets.creative-agency.base-url=http://{name}-agency:8091",
        f"simulation.event.runtime.a2a.targets.creative-agency.binding-revision={revision}",
        "simulation.event.runtime.a2a.targets.creative-agency.allow-insecure-http=true",
        "simulation.event.runtime.a2a.targets.creative-agency.customer-reply-pointer=/responseText",
        "simulation.event.runtime.a2a.targets.creative-agency.input-schema-json=" + schema,
        "simulation.event.runtime.a2a.targets.creative-agency.token=" + token,
        "simulation.event.runtime.a2a.request-timeout=" + timeout,
        "simulation.event.runtime.a2a.poll-timeout=" + timeout,
    ]) + "\n"
    private = ROOT / "private"
    private.mkdir(mode=0o700, exist_ok=True)
    private.chmod(0o700)
    (ROOT / "runs").mkdir(mode=0o700, exist_ok=True)
    paths = [ROOT / ".env", private / "partner.env", private / "runtime.properties.before-starter",
             private / "runtime-bindings.properties", private / "connection.json"]
    if any(path.exists() for path in paths):
        raise ValueError("Partial starter configuration exists; inspect private/ before retrying")
    deployment = {"COMPOSE_PROJECT_NAME": name, "ASTRAFORM_NETWORK": project + "_default",
                  "LOCAL_UID": str(os.getuid()), "LOCAL_GID": str(os.getgid())}
    partner += f"\nCREATIVE_AGENCY_A2A_TOKEN={token}\n"
    if "CREATIVE_AGENCY_LLM_BINDING_REVISION" not in profile:
        partner += f"CREATIVE_AGENCY_LLM_BINDING_REVISION={revision}\n"
    contents = ["".join(f"{key}={value}\n" for key, value in deployment.items()), partner, existing, bindings,
                json.dumps({"platformDirectory": str(platform), "project": project,
                            "starterProject": name, "partnerModelProfile": model,
                            "customersSha256": customer_hash, "scenarioSha256": sha256(scenario).hexdigest(),
                            "starterConfiguration": configuration}, indent=2) + "\n"]
    for path, content in zip(paths, contents):
        with open(path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
            file.write(content)
    with runtime.open("a", encoding="utf-8") as file:
        file.write(bindings)
    print(f"Initialized {name} with the {model} partner profile. Configure private/partner.env, then follow README.md.")
    print(f"Once services are ready, use ./starter.sh run {next(iter(customers))} or ./starter.sh run all.")
    print("The matching agency/Runtime token remains in private configuration. No services or simulations started.")


def compose_settings():
    images = env(ROOT / "release.env")
    local = env(ROOT / ".env")
    partner = env(ROOT / "private/partner.env")
    lock = json.loads((ROOT / "image-lock.json").read_text())
    expected = {"DOMAIN_IMAGE": lock["domain"], "AGENCY_IMAGE": lock["agency"], "TOOLS_IMAGE": lock["tools"]}
    if images != expected or set(local).intersection(images) or set(partner).intersection({*images, *local}):
        raise ValueError("Keep image references in release.env and deployment identity in .env")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", local.get("COMPOSE_PROJECT_NAME", "")):
        raise ValueError("Invalid initialized starter project name")
    command = ["docker", "compose", "--project-name", local["COMPOSE_PROJECT_NAME"],
               "--env-file", str(ROOT / "release.env"), "--env-file", str(ROOT / ".env"),
               "--env-file", str(ROOT / "private/partner.env"), "-f", str(ROOT / "compose.yaml")]
    return command, {**os.environ, **images, **local, **partner, "CAMPAIGN_RUN_SUFFIX": ""}


def compose(arguments):
    command, settings = compose_settings()
    return subprocess.run([*command, *arguments], cwd=ROOT, env=settings).returncode


def resume_options(folder, person, project):
    if not (folder / "launch-request.json").is_file():
        raise ValueError(f"No saved launch request in runs/{folder.name}. Check the original setup and output.")
    profiles = runpy.run_path(str(ROOT / "customers.py"))
    _, accepted = profiles["saved_launch"](folder, project, person)
    return ["--inspect", accepted["runId"]] if accepted else ["--resume-launch"]


def run_customers(args, customers, connection):
    runs = ROOT / "runs"
    batch = args.customer == "all"
    limit = args.concurrency or 1
    success = True

    def occupies_slot(name):
        # Stopping the SDK's wait does not stop a journey. Only a matching terminal
        # observation releases its slot, even if the evidence export is still pending.
        folder = runs / name
        if not (folder / "launch-request.json").exists() and not (folder / "launch.json").exists():
            return False
        try:
            launch = json.loads((folder / "launch.json").read_bytes())
            run = json.loads((folder / "run.json").read_bytes())
            if (launch["runId"] and run["runId"] == launch["runId"]
                    and run["status"] in ("COMPLETED", "FAILED", "CANCELLED")):
                return False
        except (OSError, ValueError, TypeError, KeyError):
            pass
        print(f"{name} may still be active. Holding one slot. Use ./starter.sh resume {name} "
              "before retrying the batch.", file=sys.stderr)
        return True

    pending = []
    for name in customers:
        folder = runs / name
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise ValueError(f"Expected a directory at runs/{name}")
        if args.action == "run" and (folder / "session.json").exists():
            if not batch:
                if not (folder / "launch-request.json").is_file():
                    raise ValueError(f"Check runs/{name}. A session exists without a saved launch request.")
                raise ValueError(f"Session already saved. Use ./starter.sh resume {name}")
            print(f"{name} already started. Keeping the saved session.")
            if occupies_slot(name):
                limit -= 1
                success = False
            continue
        if args.action == "run" and folder.exists() and any(folder.iterdir()):
            raise ValueError(f"Check runs/{name}. Files exist without a session.")
        pending.append(name)
    if not pending or limit <= 0:
        return success

    command, settings = compose_settings()
    if (settings["COMPOSE_PROJECT_NAME"] != connection["starterProject"]
            or settings["ASTRAFORM_NETWORK"] != connection["project"] + "_default"):
        raise ValueError("Restore the original starter and Platform settings")
    resume = args.action == "resume"
    options = resume_options(runs / args.customer, customers[args.customer], connection["starterProject"]) if resume else []
    if args.timeout is not None:
        options.extend(["--timeout", str(args.timeout)])
    subprocess.run([*command, "up", "-d", "--wait", "agency"], cwd=ROOT, env=settings, check=True)

    def execute(name):
        print(f"Starting {name}. See runs/{name}/launch.json for the run ID.", flush=True)
        (runs / name).mkdir(mode=0o700, exist_ok=True)
        env = dict(settings, CAMPAIGN_RUN_SUFFIX="/" + name)
        job = [*command, "run", "--rm", "-T", "--no-deps"]
        if not resume:
            record = json.dumps({"id": name, **customers[name]}, ensure_ascii=True).replace("$", r"\u0024")
            env.update(CAMPAIGN_CUSTOMER_JSON=record, CAMPAIGN_SCENARIO_SHA256=connection["scenarioSha256"])
            job.extend(["-e", "CAMPAIGN_CUSTOMER_JSON", "-e", "CAMPAIGN_SCENARIO_SHA256"])
        job.append("customer")
        if not resume:
            job.extend(["--profile", name])
        job.extend(["--output", "/runs/" + name, "--wait", *options])
        return subprocess.run(job, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL if batch else None).returncode

    # Keep only the active jobs submitted, leaving unused customers untouched on interruption.
    names = iter(pending)
    with ThreadPoolExecutor(max_workers=min(limit, len(pending))) as pool:
        active = {}
        while True:
            while len(active) < limit and (name := next(names, None)) is not None:
                active[pool.submit(execute, name)] = name
            if not active:
                break
            for task in wait(active, return_when=FIRST_COMPLETED).done:
                name = active.pop(task)
                try:
                    code = task.result()
                except OSError as error:
                    print(error, file=sys.stderr)
                    code = 1
                if code:
                    success = False
                    if batch and occupies_slot(name):
                        limit -= 1
                    elif (runs / name / "launch-request.json").is_file():
                        print(f"To recover the saved launch, use ./starter.sh resume {name}.", file=sys.stderr)
                    else:
                        print(f"Check service health and runs/{name} before retrying.", file=sys.stderr)
    return success


def compare(customers, connection):
    return runpy.run_path(str(ROOT / "review.py"))["compare"](ROOT / "runs", customers, connection["starterProject"])


def starter(arguments):
    if (arguments[:3] == ["run", "--rm", "customer"]
            or arguments[:4] in (["run", "--rm", "-T", "customer"], ["run", "-T", "--rm", "customer"])
            or arguments and arguments[0] not in ("run", "resume", "compare", "-h", "--help")):
        return compose(arguments)
    parser = argparse.ArgumentParser(prog="./starter.sh", description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("run", "resume", "compare"))
    parser.add_argument("customer", nargs="?", help="Customer ID in customers.json, or all for a batch")
    parser.add_argument("--concurrency", type=int, help="Simultaneous customers for run all (default 1)")
    parser.add_argument("--timeout", type=float, help="Maximum wait in seconds for each customer")
    args = parser.parse_args(arguments)
    if args.concurrency is not None and (args.action != "run" or args.customer != "all"):
        parser.error("Only run all accepts --concurrency")
    if args.timeout is not None and (args.action == "compare" or not math.isfinite(args.timeout) or args.timeout <= 0):
        parser.error("Use a positive finite --timeout with run or resume")
    if (args.action == "compare") != (args.customer is None) or (args.action == "resume" and args.customer == "all"):
        parser.error("Use run ID, run all, resume ID or compare")

    with (ROOT / "private/connection.json").open(encoding="utf-8") as file:
        if args.action != "compare":
            # Avoid racing another launcher or replaying a request while its reply is in flight.
            import fcntl
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Another customer command is running. Wait for it to finish.") from None
        connection = json.load(file)
        profiles = runpy.run_path(str(ROOT / "customers.py"))
        customers, digest = profiles["load_customers"](ROOT / "customers.json")
        if (digest != connection["customersSha256"]
                or sha256((ROOT / "scenario.json").read_bytes()).hexdigest() != connection["scenarioSha256"]):
            raise ValueError("Restore the original customers.json and scenario.json or use a fresh installation")
        if args.concurrency is not None and not 1 <= args.concurrency <= len(customers):
            parser.error(f"Choose --concurrency between 1 and {len(customers)}")
        if args.customer is not None and args.customer != "all":
            if args.customer not in customers:
                parser.error("Choose an ID from customers.json")
            customers = {args.customer: customers[args.customer]}
        success = args.action == "compare" or run_customers(args, customers, connection)
        return 0 if compare(customers, connection) and success else 1


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "starter":
            raise SystemExit(starter(sys.argv[2:]))
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--platform", type=Path, required=True)
        parser.add_argument("--model", choices=("gemini", "ollama"),
                            help="Partner profile (defaults to ASTRAFORM_MODEL_PROFILE in the platform .env)")
        arguments = parser.parse_args()
        initialize(arguments.platform, arguments.model)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as error:
        print("Marketing starter stopped: " + str(error), file=sys.stderr)
        raise SystemExit(1) from None
