"""Connect a local image-only marketing starter to a fresh initialized platform bundle."""
import argparse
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
                            "starterConfiguration": configuration}, indent=2) + "\n"]
    for path, content in zip(paths, contents):
        with open(path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
            file.write(content)
    with runtime.open("a", encoding="utf-8") as file:
        file.write(bindings)
    print(f"Initialized {name} with the {model} partner profile. Configure private/partner.env, then follow README.md.")
    if "ollama" in (customer_profile, model):
        print("For slow Ollama calls, review scenario.json before launch. Consider maxWallTimeMs=7200000 and --timeout 8220.")
    print("The matching agency/Runtime token remains in private configuration. No services or simulations started.")


def compose(arguments):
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
               "--env-file", str(ROOT / "private/partner.env"), "-f", str(ROOT / "compose.yaml"), *arguments]
    return subprocess.run(command, cwd=ROOT, env={**os.environ, **images, **local, **partner}).returncode


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "compose":
            raise SystemExit(compose(sys.argv[2:]))
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--platform", type=Path, required=True)
        parser.add_argument("--model", choices=("gemini", "ollama"),
                            help="Partner profile (defaults to ASTRAFORM_MODEL_PROFILE in the platform .env)")
        arguments = parser.parse_args()
        initialize(arguments.platform, arguments.model)
    except (OSError, ValueError, KeyError) as error:
        print("Marketing starter stopped: " + str(error), file=sys.stderr)
        raise SystemExit(1) from None
