"""Configure one customer for the issued-statement advice scenario."""

from hashlib import sha256
import json
from pathlib import Path
import re


def _unique_fields(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Use unique customer IDs and field names in customers.json")
    return values


def _customer(identifier, fields):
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
        raise ValueError(f"Give {identifier} a single-line name without control characters")
    # Leave room for the shared role and introduction in the 255-character Catalog role.
    if len(person["name"] + person["persona"]) > 213:
        raise ValueError(f"Limit the combined name and persona for {identifier} to 213 characters")
    if len(person["goal"]) > 1000 or len(person["tone"]) > 255:
        raise ValueError(f"Limit the goal for {identifier} to 1000 characters and tone to 255")
    return person


def load_customers(path):
    data = Path(path).read_bytes()
    records = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
    if not isinstance(records, dict) or not records:
        raise ValueError("Provide at least one customer keyed by ID in customers.json")
    return {key: _customer(key, fields) for key, fields in records.items()}, sha256(data).hexdigest()


def selected_customer(payload, profile):
    """Validate the single record selected by the host at the start of a batch."""
    record = json.loads(payload, object_pairs_hook=_unique_fields)
    if (not isinstance(record, dict) or set(record) != {"id", "name", "tone", "persona", "goal"}
            or record.pop("id") != profile):
        raise ValueError("Use the customer ID and record selected for this run")
    return {profile: _customer(profile, record)}


def configure_customer(sample, profile, customers):
    """Apply the selected customer's preferences without changing the statement or budget."""
    if "customerProfiles" in sample or "defaultProfile" in sample:
        raise ValueError("Move customer profiles to customers.json and put the default customer first")
    if not customers:
        raise ValueError("Define at least one customer in customers.json")
    selected = profile if profile is not None else next(iter(customers))
    if selected not in customers:
        raise ValueError("Select a customer ID from customers.json")
    person = customers[selected]
    catalog = sample["catalogDraftRequest"]
    draft = catalog["draft"]
    name = person["name"]
    display = f"{name} — {catalog['displayName']}"
    role = f"My name is {name}. {draft['role']} {person['persona']}"
    if len(display) > 255 or len(role) > 255:
        raise ValueError("Keep the resolved display name and role within 255 characters each")
    sample["profile"] = selected
    catalog["displayName"] = display
    draft["role"] = role
    # Keep the shared advice goal at the index selected by completionPolicy.
    draft["goals"].append(person["goal"])
    launch = sample["launchRequestTemplate"]
    launch["facts"]["customerName"] = name
    launch.setdefault("initialAgentState", {}).setdefault("preferences", {})["tone"] = person["tone"]
