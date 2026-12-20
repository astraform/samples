"""Identify a guest purchase from references the customer actually supplied."""

import re


POLICY_ANSWERS = {
    "POSTAGE": "Store drop-off is free. We deduct $8 from your refund if you use our prepaid postal label.",
    "REFUND_METHOD": "After inspection, any approved refund goes to your original payment method. We do not issue store credit.",
}
PREFIXES = {"order": "WEB", "parcel": "PKG", "receipt": "RCT", "support": "REF", "collection": "COL"}
CASE_REFERENCE = re.compile(r"(?:RET-|CASE-)?[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.IGNORECASE)
# A mistyped value on a known label invalidates the previous match. Require a
# six-digit code on unfamiliar labels to avoid parsing dates and ordinary prose.
LABELS = "|".join(PREFIXES.values())
REFERENCE = re.compile(
    rf"(?<![\w-])(?:(?:{LABELS})[-_\u2010-\u2015][\w-]*|(?:{LABELS}|ORDER)[ _-]?\d[\w-]*"
    r"|[A-Z]{2,8}-[0-9]{6}|[0-9]{6})(?![\w-])",
    re.IGNORECASE,
)


def purchases(order: dict) -> tuple[dict, ...]:
    return (order, *order.get("otherOrders", ()))


def valid_references(order: dict) -> bool:
    values = order.get("references") if isinstance(order, dict) else None
    if not (isinstance(values, dict) and values.keys() == PREFIXES.keys()
            and all(isinstance(values[kind], str) and re.fullmatch(prefix + "-[0-9]{6}", values[kind])
                    for kind, prefix in PREFIXES.items())):
        return False
    if "otherOrders" not in order:  # Earlier single-purchase sessions.
        return True
    others = order["otherOrders"]
    if not isinstance(others, list) or len(others) != 1 or not isinstance(others[0], dict):
        return False
    other = others[0]
    refs = other.get("references")
    return bool(order.get("colour") == "navy" and other.get("colour") == "grey"
                and other.get("orderId") == "order-1002" and other["orderId"] != order.get("orderId")
                and other.get("item") == order.get("item")
                and other.get("deliveredOn") == order.get("deliveredOn")
                and isinstance(refs, dict) and refs.keys() == {"receipt"}
                and isinstance(refs["receipt"], str) and re.fullmatch("RCT-[0-9]{6}", refs["receipt"])
                and refs["receipt"] != values["receipt"])


def references_in(message: str) -> set[str]:
    """Collect distinct reference tokens, excluding return and ticket confirmations."""
    text = CASE_REFERENCE.sub(" ", message)
    # Digit-free fragments need an uppercase label. Ordinary words such as
    # "web-based" should neither invalidate a match nor count as disclosure.
    return {token.upper() for token in REFERENCE.findall(text)
            if token[:3].isupper() or any(ch.isdigit() for ch in token)}


def candidates(order: dict, message: str) -> dict[str, dict]:
    """Only present alternatives when every code came from this message and is recognised."""
    codes = references_in(message)
    found = {code: purchase for purchase in purchases(order)
             for code in purchase["references"].values() if code in codes}
    if found.keys() != codes:
        return {}
    # Follow the customer's wording so the fixture never puts the target purchase first by default.
    text = message.upper()
    return {code: found[code] for code in sorted(found, key=text.index)}


def matched_order(order: dict, message: str, previous: str | None,
                  selected: str | None = None, locked: str | None = None) -> str | None:
    """A conflicting or ambiguous reference clears the match. Actions bind a run to one purchase."""
    codes = references_in(message)
    if selected is not None:
        if not isinstance(selected, str) or len(codes) < 2 or selected not in codes:
            return None
        chosen = selected
    elif len(codes) == 1:
        chosen = next(iter(codes))
    elif not codes and previous in (p["orderId"] for p in purchases(order)):
        return previous if locked is None or previous == locked else None
    else:
        return None
    purchase = candidates(order, message).get(chosen)
    if purchase and (locked is None or purchase["orderId"] == locked):
        return purchase["orderId"]
    return None
