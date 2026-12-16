"""Configure the demo shop and run a case with the supplied SDK image."""
import argparse
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SHOPS = {"day-30": "support-a", "day-31": "support-b", "last-day": "support-c"}
PROFILES = ("avery", "jordan", "taylor", "morgan", "riley")
RETURN_TOOLS = ("available", "manual-review", "unavailable")
A2A = "simulation.event.runtime.a2a."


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
    for path in (agent / "retailer.py", provider / "order.json", ROOT / "run-customer.py",
                 ROOT / "scenario.json", ROOT / "last-day.json", ROOT / "outcomes.py", helper):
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
    order = json.loads((Path(inputs["RETAIL_PROVIDER_DIR"]) / "order.json").read_text())
    if order != {"orderId": "order-1001", "item": "headphones", "deliveredOn": "2026-09-09"}:
        raise ValueError("Use the original day 30 order")
    last_day = json.loads((ROOT / "last-day.json").read_text())
    if set(last_day["profiles"]) != set(PROFILES):
        raise ValueError("Check the customer profiles in last-day.json")
    schema = json.dumps(last_day["contactSchema"], separators=(",", ":"))
    runs = ROOT / "runs"
    runs.mkdir(mode=0o700, exist_ok=False)
    for case, target in SHOPS.items():
        prefix = f"{A2A}targets.{target}."
        shop = f"{name}-{target}"
        lines.extend([f"{prefix}base-url=http://{shop}:8099", f"{prefix}binding-revision={shop}",
                      f"{prefix}allow-insecure-http=true", f"{prefix}token={secrets.token_hex(32)}"])
        if case == "last-day":
            lines.append(f"{prefix}input-schema-json={schema}")
        snapshot = order.copy()
        if case == "day-31":
            snapshot["deliveredOn"] = (date.fromisoformat(order["deliveredOn"]) - timedelta(days=1)).isoformat()
        (runs / case / "state").mkdir(mode=0o700, parents=True)
        (runs / case / "order.json").write_text(json.dumps(snapshot, indent=2) + "\n")
    for profile in PROFILES:
        (runs / profile).mkdir(mode=0o700)
    (runs / "connection.json").write_text(json.dumps(
        {"platform": str(platform), "project": project, "name": name, "returnTool": return_tool}, indent=2) + "\n")
    with runtime.open("a", encoding="utf-8") as stream:
        stream.write("\n".join(lines) + "\n")
    print("Retail returns configured. Start Platform before running ./starter.sh run day-30.")


def compose(action, case):
    connection = json.loads((ROOT / "runs/connection.json").read_text())
    platform = Path(connection["platform"])
    project = connection["project"]
    shop_case = "last-day" if case in PROFILES else case
    target = SHOPS[shop_case]
    shop = connection["name"] + "-" + target
    inputs = starter_inputs(require_files=action != "down")
    settings = dict(os.environ, **inputs, CASE=case, SHOP_NAME=shop,
                    SHOP_DATA=shop_case, CUSTOMER_PROFILE=case if case in PROFILES else "",
                    RETAIL_CASE_DB="/cases/returns.sqlite3" if shop_case == "last-day" else "",
                    RETAIL_RETURN_TOOL=connection["returnTool"] if shop_case == "last-day" else "available",
                    STATE_ACCESS="rw" if shop_case == "last-day" else "ro",
                    SHOP_TARGET=target, ASTRAFORM_NETWORK=project + "_default",
                    LOCAL_UID=str(os.getuid()), LOCAL_GID=str(os.getgid()))
    command = ["docker", "compose", "--project-name", shop, "--env-file", os.devnull, "-f", str(ROOT / "compose.yaml")]
    if action == "down":
        return subprocess.call([*command, "down"], env=settings)
    if project != env(platform / ".env")["COMPOSE_PROJECT_NAME"]:
        raise ValueError("Use the original Platform installation")
    prefix = f"{A2A}targets.{target}."
    runtime = (platform / "private/runtime.properties").read_text()
    binding = dict(line[len(prefix):].split("=", 1) for line in runtime.splitlines() if line.startswith(prefix))
    if binding["binding-revision"] != shop or binding["base-url"] != f"http://{shop}:8099":
        raise ValueError("The configured retailer has changed")
    settings.update(model_settings(platform), RETAIL_AGENT_TOKEN=binding["token"])
    exists = (ROOT / "runs" / case / "session.json").exists()
    if (action == "resume") != exists:
        raise ValueError(f"Use ./starter.sh {'resume' if exists else 'run'} {case}")
    subprocess.run([*command, "up", "-d", "--wait", "retailer"], env=settings, check=True)
    return subprocess.call([*command, "run", "--rm", "-T", "customer", action], env=settings)


def compare():
    """Show saved outcomes without starting services or making model calls."""
    print(f"{'Customer':<10} {'Outcome':<18} {'Platform':<12} {'Ticket':<8} Channel → Shop action [return tool]")
    for profile in PROFILES:
        folder = ROOT / "runs" / profile
        if not (folder / "outcome.json").is_file():
            status = "NO REPORT" if (folder / "session.json").exists() else "NOT RUN"
            print(f"{profile.title():<10} {status}")
            continue
        report = json.loads((folder / "outcome.json").read_text())
        launch = json.loads((folder / "launch.json").read_text())
        if report["customer"] != profile.title() or report["runId"] != launch["runId"]:
            raise ValueError(f"Check the saved result for {profile}")
        steps = []
        for step in report["interactions"]:
            if step["status"] == "ANSWERED":
                tool = "" if step["toolResult"] == "NOT_ATTEMPTED" else f" [{step['toolResult']}]"
                steps.append(f"{step['contactMethod']} → {step['action']}{tool}")
        ticket = "QUEUED" if report["ticket"] else "—"
        print(f"{profile.title():<10} {report['outcome']:<18} {report['status']:<12} "
              f"{ticket:<8} {', '.join(steps) or '—'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", type=Path, help="Freshly configured Platform directory")
    parser.add_argument("--return-tool", choices=RETURN_TOOLS, help="Shop registration tool condition for all five profiles")
    parser.add_argument("action", nargs="?", choices=["run", "resume", "compare", "down"])
    parser.add_argument("case", nargs="?", choices=["day-30", "day-31", *PROFILES])
    args = parser.parse_args()
    if args.return_tool and not args.platform:
        parser.error("Set --return-tool with --platform during setup")
    if args.platform and not args.action:
        initialize(args.platform, args.return_tool or "available")
    elif not args.platform and args.action == "down" and not args.case:
        return max(compose("down", case) for case in SHOPS)
    elif not args.platform and args.action == "compare" and not args.case:
        compare()
    elif not args.platform and args.action in ("run", "resume") and args.case:
        return compose(args.action, args.case)
    else:
        parser.error("Choose --platform PATH, run CASE, resume CASE, compare or down")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Retail setup failed. {error}")
