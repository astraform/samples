"""Connect the bank and run independent monthly statement reviews."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import runpy
import secrets
import sys
import subprocess

ROOT = Path(__file__).resolve().parent


def env(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith("#"))


def starter_configuration():
    path = ROOT / "starter-config.json"
    configuration = json.loads(path.read_text())
    if (configuration.get("schemaVersion") != "astraform.banking-starter.configuration.v1"
            or configuration.get("bankImplementation") != "java"
            or configuration.get("scenario") != "monthly"
            or configuration.get("bankPort") != 8094
            or configuration.get("domainId") != "banking"
            or configuration.get("nativeDomainEnabled") is not True
            or type(configuration.get("requiresUnreleasedPlatform")) is not bool):
        raise ValueError("Invalid packaged banking starter configuration; preserve the original archive metadata")
    return configuration


def initialize(platform, model=None):
    platform = platform.resolve()
    if (ROOT / ".env").exists():
        raise ValueError("Starter is already initialized; existing credentials and connections were preserved")
    if not (ROOT / "release.env").is_file() or not (ROOT / "image-lock.json").is_file():
        raise ValueError("Use the packaged starter archive, which includes its image lock")
    configuration = starter_configuration()
    profiles = runpy.run_path(str(ROOT / "customers.py"))
    customers, customer_hash = profiles["load_customers"](ROOT / "customers.json")
    scenario = (ROOT / "scenario.json").read_bytes()
    shared = json.loads(scenario)
    quarterly = shared["bankCustomerSeed"].get("quarterActivity") is True
    if quarterly:
        for customer in customers:
            profiles["configure_quarter"](json.loads(scenario), customer, None, customers)
    port = configuration["bankPort"]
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
    conflicts = ("simulation.event.runtime.mcp.bindings.banking.",
                 "simulation.event.runtime.a2a.targets.banking-advice.",
                 "simulation.event.runtime.domain.bindings.banking-reference.")
    if any(line.startswith(conflicts) for line in active):
        raise ValueError("Platform already has banking bindings; use a fresh bundle or configure connections manually")
    timeout_key = "simulation.event.runtime.a2a.request-timeout"
    if any(line.startswith(timeout_key) for line in active):
        raise ValueError("Platform already has an A2A timeout; preserve it and configure this starter manually")
    poll_timeout_key = "simulation.event.runtime.a2a.poll-timeout"
    if any(line.startswith(poll_timeout_key) for line in active):
        raise ValueError("Platform already has an A2A poll timeout; preserve it and configure this starter manually")
    profile_path = ROOT / f"models/{model}.env.example"
    partner = profile_path.read_text()
    profile = env(profile_path)
    partner_timeout = float(profile.get("BANKING_LLM_TIMEOUT_SECONDS", "120"))
    if not 1 <= partner_timeout <= 840:
        raise ValueError("BANKING_LLM_TIMEOUT_SECONDS must be between 1 and 840 to leave 60s within the 900s A2A limit")
    # Reserve time for the bank read and A2A response around the model deadline.
    timeout = f"{math.ceil(partner_timeout) + 60}s"
    name = "astraform-bank-" + secrets.token_hex(5)
    schema = json.dumps(json.loads((ROOT / "bank-backend.input.schema.json").read_text()), separators=(",", ":"))
    schema = schema.replace(chr(92), chr(92) * 2)
    revision = profile["BANKING_LLM_BINDING_REVISION"]
    if not re.fullmatch(r"[A-Za-z0-9._:/-]{1,160}", revision):
        raise ValueError("Invalid partner binding revision in selected model profile")
    bindings = "\n# Banking starter: " + name + "\n" + "\n".join([
        f"simulation.event.runtime.mcp.bindings.banking.endpoint=http://{name}-bank:{port}/mcp",
        f"simulation.event.runtime.mcp.bindings.banking.binding-revision={revision}",
        "simulation.event.runtime.mcp.bindings.banking.allowed-tool-names=get_customer_accounts",
        "simulation.event.runtime.mcp.bindings.banking.allow-insecure-http=true",
        f"simulation.event.runtime.a2a.targets.banking-advice.base-url=http://{name}-advice:8099",
        f"simulation.event.runtime.a2a.targets.banking-advice.binding-revision={revision}",
        "simulation.event.runtime.a2a.targets.banking-advice.allow-insecure-http=true",
        "simulation.event.runtime.a2a.targets.banking-advice.customer-reply-pointer=/message",
        "simulation.event.runtime.a2a.targets.banking-advice.input-schema-json=" + schema,
        f"simulation.event.runtime.domain.bindings.banking-reference.base-url=http://{name}-bank:{port}",
        f"simulation.event.runtime.domain.bindings.banking-reference.domain-id={configuration['domainId']}",
        f"simulation.event.runtime.domain.bindings.banking-reference.binding-revision={revision}",
        "simulation.event.runtime.domain.bindings.banking-reference.allow-insecure-http=true",
        f"{timeout_key}={timeout}",
        f"{poll_timeout_key}={timeout}",
    ]) + "\n"
    private = ROOT / "private"
    private.mkdir(mode=0o700, exist_ok=True)
    private.chmod(0o700)
    (ROOT / "runs").mkdir(mode=0o700, exist_ok=True)
    deployment = {
        "COMPOSE_PROJECT_NAME": name,
        "ASTRAFORM_NETWORK": project + "_default",
        "BANKING_DB_PASSWORD": secrets.token_hex(24),
        "BANKING_SERVICE_PORT": str(port),
        "BANKING_NATIVE_ENABLED": "true",
        "LOCAL_UID": str(os.getuid()), "LOCAL_GID": str(os.getgid()),
    }
    # Fail before changing anything if an old partial initialization exists.
    paths = [ROOT / ".env", private / "partner.env", private / "runtime.properties.before-starter",
             private / "runtime-bindings.properties", private / "connection.json"]
    if any(path.exists() for path in paths):
        raise ValueError("Partial starter configuration exists; inspect private/ before retrying")
    contents = ["".join(f"{key}={value}\n" for key, value in deployment.items()),
                partner, existing, bindings,
                json.dumps({"platformDirectory": str(platform), "project": project,
                            "starterProject": name, "partnerModelProfile": model,
                            "customersSha256": customer_hash, "scenarioSha256": sha256(scenario).hexdigest(),
                            "starterConfiguration": configuration}, indent=2) + "\n"]
    for path, content in zip(paths, contents):
        with open(path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
            file.write(content)
    # Preserve the file inode because a running Runtime may already bind-mount it.
    with runtime.open("a", encoding="utf-8") as file:
        file.write(bindings)
    print(f"Initialized {name} with the {model} partner profile. Saved the previous Runtime connections in private/.")
    print("Configure private/partner.env, then follow README.md to start the bank and recreate Runtime.")
    if quarterly:
        print(f"Once services are ready, use ./starter.sh run {next(iter(customers))} or ./starter.sh run all.")
    else:
        print("Use ./starter.sh run --rm customer --output /runs/single --wait for the single statement.")
    if configuration["requiresUnreleasedPlatform"]:
        print("Check requiredPlatformCapabilities in starter-config.json against your Platform version before launch.")
    print("No services were started and no simulation was launched.")


def evaluation_options(settings):
    """Read the operator pin once per batch and pass only variable names to Compose."""
    supplied = os.environ.get("ASTRAFORM_EVALUATION_BINDING_FILE")
    token = os.environ.get("ASTRAFORM_EVALUATION_TOKEN")
    if supplied is None and token is None:
        return []
    if not supplied or not token or not token.strip():
        raise ValueError("Provide both the installed evaluation binding file and evaluation token")
    data = Path(supplied).read_bytes()
    if not 0 < len(data) <= 4096:
        raise ValueError("Invalid evaluation binding file")
    settings["ASTRAFORM_EVALUATION_BINDING"] = data.decode("utf-8")
    settings["ASTRAFORM_EVALUATION_TOKEN"] = token
    return ["-e", "ASTRAFORM_EVALUATION_BINDING", "-e", "ASTRAFORM_EVALUATION_TOKEN"]


def compose_settings():
    images = env(ROOT / "release.env")
    local = env(ROOT / ".env")
    partner = env(ROOT / "private/partner.env")
    lock = json.loads((ROOT / "image-lock.json").read_text())
    expected = {"BANKING_IMAGE": lock["banking"], "ADVICE_IMAGE": lock["advice"],
                "POSTGRES_IMAGE": lock["postgres"]}
    if images != expected or set(local).intersection(images) or set(partner).intersection({*images, *local}):
        raise ValueError("Keep image references in release.env and deployment identity in .env")
    settings = {**images, **local, **partner, "MONTHLY_RUN_SUFFIX": ""}
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", local.get("COMPOSE_PROJECT_NAME", "")):
        raise ValueError("Invalid initialized starter project name")
    # Persisted settings take precedence over the caller's shell, including on down.
    command = ["docker", "compose", "--project-name", local["COMPOSE_PROJECT_NAME"],
               "--env-file", str(ROOT / "release.env"), "--env-file", str(ROOT / ".env"),
               "--env-file", str(ROOT / "private/partner.env"), "-f", str(ROOT / "compose.yaml")]
    return command, {**os.environ, **settings}


def compose(arguments):
    command, settings = compose_settings()
    if arguments[:1] == ["run"] and "customer" in arguments:
        index = arguments.index("customer")
        arguments = [*arguments[:index], *evaluation_options(settings), *arguments[index:]]
    return subprocess.run([*command, *arguments], cwd=ROOT, env=settings).returncode


def resume_options(folder, customer, settings):
    """Only the original SDK request may be replayed, and only before confirmation."""
    def read(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    if not (folder / "session.json").is_file() or not (folder / "launch-request.json").is_file():
        raise ValueError(f"No saved launch request in runs/{folder.name}. Check the original setup and output.")
    session, request = read("session.json"), read("launch-request.json")
    scenario = session["scenario"]
    template = scenario["launchRequestTemplate"]
    bank = f"http://{settings['COMPOSE_PROJECT_NAME']}-bank:{settings['BANKING_SERVICE_PORT']}"
    if (session["bankBase"] != bank or scenario["profile"] != folder.name
            or template["facts"]["customerName"] != customer["name"]
            or request["requestId"] != template["requestId"]):
        raise ValueError("Use the original customer, deployment and launch request")
    if not (folder / "launch.json").exists():
        if any((folder / f).exists() for f in ("manifest.json", "run.json", "evidence.zip")):
            raise ValueError("Missing launch.json for an existing run. Preserve the original records.")
        return ["--resume-launch"]
    accepted = read("launch.json")
    identity = ("requestId", "catalogAgentId", "catalogRevisionId", "catalogDefinitionDigest")
    if (not isinstance(accepted["runId"], str) or not accepted["runId"]
            or any(accepted[k] != request[k] for k in identity)):
        raise ValueError("The launch response does not match the request")
    return ["--inspect", accepted["runId"]]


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
    evaluation = evaluation_options(settings)
    resume = args.action == "resume"
    options = resume_options(runs / args.customer, customers[args.customer], settings) if resume else []
    if args.timeout is not None:
        options.extend(["--timeout", str(args.timeout)])
    if not resume and args.check_ins:
        options.extend(["--check-ins", args.check_ins])
    subprocess.run([*command, "up", "-d", "--wait", "advice"], cwd=ROOT, env=settings, check=True)

    def execute(name):
        print(f"Starting {name}. See runs/{name}/launch.json for the run ID.", flush=True)
        (runs / name).mkdir(mode=0o700, exist_ok=True)
        env = dict(settings, MONTHLY_RUN_SUFFIX="/" + name)
        job = [*command, "run", "--rm", "-T", "--no-deps", *evaluation]
        if not resume:
            record = json.dumps({"id": name, **customers[name]}, ensure_ascii=True).replace("$", r"\u0024")
            env.update(BANKING_CUSTOMER_JSON=record, BANKING_SCENARIO_SHA256=connection["scenarioSha256"])
            job.extend(["-e", "BANKING_CUSTOMER_JSON", "-e", "BANKING_SCENARIO_SHA256"])
        job.append("customer")
        if not resume:
            job.extend(["--profile", name])
        job.extend(["--output", "/runs/" + name, "--wait", *options])
        return subprocess.run(job, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL if batch else None).returncode

    # Keep only the active jobs submitted, leaving unused customers untouched on interruption.
    names = iter(pending)
    with ThreadPoolExecutor(max_workers=limit) as pool:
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
    bank = f"http://{connection['starterProject']}-bank:{connection['starterConfiguration']['bankPort']}"
    return runpy.run_path(str(ROOT / "review.py"))["compare"](ROOT / "runs", customers, bank)


def starter(arguments):
    if (arguments[:3] == ["run", "--rm", "customer"]
            or arguments[:4] in (["run", "--rm", "-T", "customer"], ["run", "-T", "--rm", "customer"])
            or arguments and arguments[0] not in ("run", "resume", "compare", "-h", "--help")):
        return compose(arguments)
    parser = argparse.ArgumentParser(prog="./starter.sh", description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("run", "resume", "compare"))
    parser.add_argument("customer", nargs="?", help="Customer ID in customers.json, or all for a batch")
    parser.add_argument("--concurrency", type=int, help="Simultaneous customers for run all (default 1)")
    parser.add_argument("--check-ins", choices=["off", *map(str, range(1, 13))], metavar="off|DAYS")
    parser.add_argument("--timeout", type=float, help="Maximum wait in seconds for each customer")
    args = parser.parse_args(arguments)
    if args.concurrency is not None and (args.action != "run" or args.customer != "all"):
        parser.error("Only run all accepts --concurrency")
    if args.check_ins is not None and args.action != "run":
        parser.error("Only new runs accept --check-ins")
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
        if json.loads((ROOT / "scenario.json").read_bytes())["bankCustomerSeed"].get("quarterActivity") is not True:
            raise ValueError("Customer commands require the quarterly scenario. Use run --rm customer for a single statement.")
        if args.concurrency is not None and not 1 <= args.concurrency <= len(customers):
            parser.error(f"Choose --concurrency between 1 and {len(customers)}")
        if args.customer is not None and args.customer != "all":
            if args.customer not in customers:
                parser.error("Choose an ID from customers.json")
            customers = {args.customer: customers[args.customer]}
        success = args.action == "compare" or run_customers(args, customers, connection)
        return 0 if compare(customers, connection) and success else 1


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "starter":
        try:
            sys.exit(starter(sys.argv[2:]))
        except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
            print("Starter command stopped: " + str(error), file=sys.stderr)
            sys.exit(1)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", type=Path, required=True, help="Extracted, initialized Astraform bundle")
    parser.add_argument("--model", choices=("gemini", "ollama"),
                        help="Partner profile (defaults to ASTRAFORM_MODEL_PROFILE in the platform .env)")
    args = parser.parse_args()
    try:
        initialize(args.platform, args.model)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print("Initialization stopped: " + str(error), file=sys.stderr)
        sys.exit(1)
