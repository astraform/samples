"""Campaign customers and their shared launch-readiness scenario."""
from hashlib import sha256
import json
from pathlib import Path
import re


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Use unique customer IDs and field names")
    return obj


def customer(identifier, fields):
    if (not isinstance(identifier, str) or identifier == "all"
            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,114}", identifier)):
        raise ValueError("Use a lowercase customer ID of up to 115 characters other than all")
    if (not isinstance(fields, dict) or not {"persona", "goal"} <= fields.keys()
            or fields.keys() - {"name", "tone", "persona", "goal"}):
        raise ValueError(f"Provide persona and goal for {identifier}. Only name and tone are optional")
    person = {"name": identifier.title(), "tone": "neutral", **fields}
    for key, text in person.items():
        if (not isinstance(text, str) or not text.strip()
                or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", text)):
            raise ValueError(f"Provide nonblank text for {identifier}.{key} in customers.json")
    if re.search(r"[\r\n\t]", person["name"]):
        raise ValueError(f"Give {identifier} a single-line name")
    if len(person["name"]) + len(person["persona"]) > 213:
        raise ValueError(f"Limit the combined name and persona for {identifier} to 213 characters")
    if len(person["goal"]) > 1000 or len(person["tone"]) > 255:
        raise ValueError(f"Limit the goal for {identifier} to 1000 characters and tone to 255")
    return person


def load_customers(path):
    data = Path(path).read_bytes()
    records = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(records, dict) or not records:
        raise ValueError("Provide at least one customer keyed by ID in customers.json")
    return {key: customer(key, fields) for key, fields in records.items()}, sha256(data).hexdigest()


def apply_customer(sample, identifier, person):
    """Attach the personal goal without changing the shared completion goal or review."""
    catalog = sample["catalogDraftRequest"]
    draft = catalog["draft"]
    if not isinstance(draft["goals"], list) or not draft["goals"]:
        raise ValueError("Preserve the shared campaign goal in scenario.json")
    name = person["name"]
    display = f"{name} — {catalog['displayName']}"
    role = f"My name is {name}. {draft['role']} {person['persona']}"
    if len(display) > 255 or len(role) > 255:
        raise ValueError(f"Keep the resolved display name and role for {identifier} within 255 characters each")
    sample["profile"] = identifier
    catalog["displayName"] = display
    draft["role"] = role
    draft["goals"].append(person["goal"])
    launch = sample["launchRequestTemplate"]
    launch["facts"]["customerName"] = name
    launch.setdefault("initialAgentState", {}).setdefault("preferences", {})["tone"] = person["tone"]
    launch["domain"]["personaConfiguration"]["personaName"] = identifier


def select(path, profile, payload=None, digest=None):
    data = path.read_bytes()
    if payload is not None:
        # The host passes a single validated record from the original batch snapshot.
        record = json.loads(payload, object_pairs_hook=unique_fields)
        if (not isinstance(record, dict) or record.pop("id", None) != profile
                or sha256(data).hexdigest() != digest):
            raise ValueError("Use the original scenario and selected campaign customer")
        person = customer(profile, record)
    else:
        source = path.with_name("customers.json")
        if not source.exists():
            source = Path(__file__).with_name("customers.json")
        roster, _ = load_customers(source)
        if profile is None:
            profile = next(iter(roster))
        if profile not in roster:
            raise ValueError("Choose a customer ID from customers.json")
        person = roster[profile]
    sample = json.loads(data, object_pairs_hook=unique_fields)
    apply_customer(sample, profile, person)
    return sample


def launch_request(template, definition, published):
    return {**template, "catalogAgentId": definition["catalogAgentId"],
            "catalogRevisionId": published["catalogRevisionId"],
            "catalogDefinitionDigest": published["catalogDefinitionDigest"]}


def saved_launch(folder, project, person=None, api="http://dashboard:8084"):
    """Recover only the original request, using its original deployment and Catalog revision."""
    def read(name):
        return json.loads((folder / name).read_bytes(), object_pairs_hook=unique_fields)

    session = read("session.json")
    scenario = session["scenario"]
    template = scenario["launchRequestTemplate"]
    if session["apiBase"] != api or session["starterProject"] != project:
        raise ValueError("Use the original campaign deployment")
    if person is not None:
        draft = scenario["catalogDraftRequest"]["draft"]
        if (scenario["profile"] != folder.name or template["facts"]["customerName"] != person["name"]
                or template["domain"]["personaConfiguration"]["personaName"] != folder.name
                or template["initialAgentState"]["preferences"]["tone"] != person["tone"]
                or not isinstance(draft["goals"], list) or len(draft["goals"]) < 2
                or draft["goals"][-1] != person["goal"]
                or not draft["role"].endswith(" " + person["persona"])):
            raise ValueError("Use the original campaign customer")
    request = read("launch-request.json")
    if request != launch_request(template, read("created.json"), read("published.json")):
        raise ValueError("Restore the original campaign launch request")
    if not (folder / "launch.json").exists():
        if any((folder / f).exists() for f in ("manifest.json", "run.json", "evidence.zip", "ledger.json")):
            raise ValueError("Missing launch.json for an existing run. Preserve the original records.")
        return request, None
    launch = read("launch.json")
    fields = ("requestId", "catalogAgentId", "catalogRevisionId", "catalogDefinitionDigest")
    if (not isinstance(launch["runId"], str) or not launch["runId"]
            or any(launch[k] != request[k] for k in fields)):
        raise ValueError("The launch response does not match the request")
    return request, launch
