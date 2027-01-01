"""Conservative postcode, distributor and equipment checks."""

import re
from datetime import UTC, datetime

ALIASES = {
    "ausnet": ("ausnetservices", "spausnet"),
    "citipower": (),
    "jemena": ("jemenaelectricitynetworks", "jemenaelectricitynetworksvic"),
    "powercor": ("powercoraustralia",),
    "unitedenergy": ("unitedenergydistribution",),
}


def network(value):
    name = re.sub(r"[^a-z0-9]", "", value.casefold())
    name = re.sub(r"(?:pty)?(?:ltd|limited)$", "", name)
    return next((k for k, aliases in ALIASES.items() if name == k or name in aliases), name)


def _contains(items, postcode):
    if not isinstance(items, list):
        raise TypeError("Invalid postcode collection")
    hit = False
    for item in items:
        pattern = re.fullmatch(r"([0-9]{4})(?:\s*[-–]\s*([0-9]{4}))?", item.strip())
        if not pattern or (pattern[2] and pattern[2] < pattern[1]):
            raise ValueError("Invalid postcode or range")
        hit |= pattern[1] <= postcode <= (pattern[2] or pattern[1])
    return hit


def location_match(row, postcode, distributor, now=None):
    if row.get("fuelType") not in ("ELECTRICITY", "DUAL") or row.get("customerType") not in (None, "RESIDENTIAL"):
        return "excluded"
    now = now or datetime.now(UTC)
    try:
        for key in ("effectiveFrom", "effectiveTo"):
            if value := row.get(key):
                date = datetime.fromisoformat(value)
                if (key == "effectiveFrom" and date > now) or (key == "effectiveTo" and date <= now):
                    return "excluded"
        if "geography" not in row:
            return "match"
        geo = row["geography"]
        if not isinstance(geo, dict):
            return "review"
        if _contains(geo.get("excludedPostcodes", []), postcode):
            return "excluded"
        if "includedPostcodes" in geo and not _contains(geo["includedPostcodes"], postcode):
            return "excluded"
        names = geo.get("distributors")
        if not isinstance(names, list) or not names or any(not isinstance(x, str) or not x.strip() for x in names):
            return "review"
        names = {network(n) for n in names}
        if network(distributor) in names:
            return "match"
        return "review" if "includedPostcodes" in geo and not names.intersection(ALIASES) else "excluded"
    except (TypeError, ValueError, AttributeError):
        return "review"


BATTERY = {
    "battery",
    "home battery",
    "existing battery",
    "battery required",
    "home battery required",
    "must have a battery",
    "must have a home battery",
}
EV = {
    "ev required",
    "electric vehicle required",
    "must own an ev",
    "must own an electric vehicle",
    "must have an electric vehicle",
    "ev ownership required",
    "customers must own an electric vehicle",
}
HINTS = r"\b(?:ev|electric vehicle|battery|vpp|virtual power plant|membership|eligibility|eligible|bundl\w*|smart meter|approved charger)\b"
ADDITIONAL = r"\b(?:vpp|virtual power plant|membership|eligibility|eligible|bundl\w*|smart meter|approved charger)\b"


def assess(summary, detail, profile, geography="match", stale=False):
    reasons = []

    def add(state, code, text):
        reasons.append({"state": state, "code": code, "text": text})

    if geography == "review":
        add("review", "geography", "Verify postcode, distributor or effective dates.")
    if stale:
        add("review", "stale", "Offer availability or terms have not been revalidated.")
    if detail is None:
        add("review", "detail_unavailable", "Full plan detail is unavailable.")
    record = {**summary, **(detail or {})}
    contract = record.get("electricityContract")
    if not isinstance(contract, dict):
        if detail is not None:
            add("review", "contract_unavailable", "No usable electricity contract was returned.")
        contract = {}
    rules = contract.get("eligibility", [])
    if not isinstance(rules, list):
        rules = [None]
    for item in rules:
        if not isinstance(item, dict):
            add("review", "invalid_rule", "An eligibility item could not be parsed.")
            continue
        code = str(item.get("type") or "UNKNOWN")
        fields = [item.get(k) for k in ("information", "description")]
        phrases = [text.strip() for text in fields if isinstance(text, str) and text.strip()]
        normalized = {" ".join(re.sub(r"[^a-z0-9 ]", " ", x.casefold()).split()) for x in phrases}
        key = (
            "has_battery"
            if code == "EXISTING_BATTERY" and normalized and normalized <= BATTERY
            else "has_ev"
            if code == "OTHER" and normalized and normalized <= EV
            else None
        )
        state = {"yes": "met", "no": "unmet"}.get(profile.get(key), "review") if key else "review"
        # Old terms can be shown for context, but must not disqualify a user.
        add("review" if stale else state, code, " | ".join(dict.fromkeys(phrases)) or code)
    info = record.get("additionalInformation")
    info = info if isinstance(info, dict) else {}
    if info.get("eligibilityUri"):
        add("review", "eligibility_link", "Check the retailer’s linked eligibility terms.")
    if info.get("bundleUri") or record.get("fuelType") == "DUAL":
        add("review", "bundle", "Check the required bundled products.")
    text = " ".join(str(record.get(k) or "") for k in ("displayName", "description")).strip()
    if re.search(ADDITIONAL if rules else HINTS, text, re.IGNORECASE):
        add("review", "offer_text", text)
    states = {r["state"] for r in reasons}
    status = (
        "not_eligible"
        if "unmet" in states
        else "needs_review"
        if "review" in states
        else "known_checks_met"
        if reasons
        else "no_restrictions_reported"
    )
    return {"status": status, "reasons": reasons, "eligibility_url": info.get("eligibilityUri"), "terms_url": info.get("termsUri")}
