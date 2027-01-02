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


def location_match(row, postcode, distributor, now=None, customer_type="RESIDENTIAL"):
    if row.get("fuelType") not in ("ELECTRICITY", "DUAL"):
        return "excluded"
    if customer_type not in ("RESIDENTIAL", "BUSINESS"):
        return "review"
    plan_customer = row.get("customerType")
    if plan_customer not in (None, customer_type):
        return "excluded"
    customer_review = customer_type == "BUSINESS" and plan_customer is None
    now = now or datetime.now(UTC)
    try:
        for key in ("effectiveFrom", "effectiveTo"):
            if value := row.get(key):
                date = datetime.fromisoformat(value)
                if (key == "effectiveFrom" and date > now) or (key == "effectiveTo" and date <= now):
                    return "excluded"
        if "geography" not in row:
            return "review" if customer_review else "match"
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
            return "review" if customer_review else "match"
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
ACCEPTANCE = {
    "accept_direct_debit": r"\bdirect debit\b",
    "accept_digital_communications": r"\b(?:digital|electronic|paperless|online account|email billing)\b",
    "accept_concession_restrictions": r"\b(?:concession|centrelink)\b",
    "accept_payment_assistance_restrictions": r"\b(?:payment plan|payment assistance|hardship)\b",
    "accept_life_support_restrictions": r"\blife support\b",
    "accept_income_restrictions": r"\b(?:income|[>$]\s?\d{2,})\b",
    "accept_investor_restrictions": r"\bsophisticated investor\b",
    "accept_solar_requirements": r"\b(?:solar|photovoltaic|solar pv)\b",
    "accept_vpp_requirements": r"\b(?:vpp|virtual power plant)\b",
    "accept_membership_requirements": r"\b(?:membership|member|first members)\b",
    "accept_bundle_requirements": r"\bbundl\w*\b",
    "accept_submeter_restrictions": r"\bsub[\s-]?meter\b",
}
PROFILE_DEFAULTS = {
    "customer_type": "RESIDENTIAL",
    "has_smart_meter": True,
    "is_pensioner": "unknown",
    **{key: True for key in ACCEPTANCE},
}


def _rule_conditions(code, text):
    normalized = " ".join(re.sub(r"[^a-z0-9 ]", " ", text.casefold()).split())
    conditions = []
    if code == "EXISTING_BATTERY" and (
        normalized in BATTERY
        or re.search(r"\b(?:battery required|must have (?:a )?(?:home )?battery|require an? (?:home )?battery)\b", normalized)
    ):
        conditions.append(("has_battery", None))
    if code == "OTHER" and (
        normalized in EV
        or re.search(r"\b(?:ev required|electric vehicle required|must own (?:an? )?(?:ev|electric vehicle)|must have an electric vehicle)\b", normalized)
    ):
        conditions.append(("has_ev", None))
    if re.search(r"\b(?:residential|household) customers?\b", normalized):
        conditions.append(("customer_type", "RESIDENTIAL"))
    if re.search(r"\b(?:commercial|business) customers?\b", normalized):
        conditions.append(("customer_type", "BUSINESS"))
    if re.search(r"\b(?:pensioners? only|only (?:for )?pensioners?|must be a pensioner)\b", normalized):
        conditions.append(("is_pensioner", "yes"))
    elif re.search(r"\bnon[\s-]?pensioner\b", normalized):
        if "sophisticated investor" in normalized and re.search(r"\bor\b", normalized):
            conditions.append(("non_pensioner_or_investor", None))
        else:
            conditions.append(("is_pensioner", "no"))
    if re.search(r"\bsmart meter\b|\bcommunicating meter\b|\bremotely read\b", normalized):
        conditions.append(("has_smart_meter", None))
    for key, pattern in ACCEPTANCE.items():
        if re.search(pattern, normalized):
            conditions.append((key, None))
    if conditions:
        return list(dict.fromkeys(conditions))
    if re.search(r"\bavailable to all customers\b", normalized) or (
        re.search(r"\bnetwork tariff(?: code)?\b", normalized)
        and not re.search(r"\b(?:must|required|only|not available|eligible)\b", normalized)
    ):
        return []
    return None


def _condition_state(profile, key, expected=None):
    if key == "non_pensioner_or_investor":
        return "met" if profile.get("is_pensioner") == "no" else "review"
    if key == "is_pensioner":
        value = profile.get(key, "unknown")
        return "review" if value == "unknown" else "met" if value == expected else "unmet"
    if key == "customer_type":
        value = profile.get(key, "RESIDENTIAL")
        return "review" if value not in ("RESIDENTIAL", "BUSINESS") else "met" if value == expected else "unmet"
    if key in ("has_battery", "has_ev"):
        return {"yes": "met", "no": "unmet"}.get(profile.get(key), "review")
    if key == "has_smart_meter":
        value = profile.get(key, True)
        return "met" if value is True else "unmet" if value is False else "review"
    value = profile.get(key, True)
    return "met" if value is True else "unmet" if value is False else "review"


def _unresolved_alternative(conditions, text, profile):
    remaining = re.sub(
        r"\b(?:concession(?: card)?|Centrelink)\s+or\s+(?:Centrelink|concession(?: card)?)\b",
        "",
        text,
        flags=re.IGNORECASE,
    )
    remaining = re.sub(
        r"\bpayment plan\s+or\s+payment assistance\b",
        "",
        remaining,
        flags=re.IGNORECASE,
    )
    if not re.search(r"\bor\b", remaining, re.IGNORECASE):
        return False
    if any(key == "non_pensioner_or_investor" for key, _ in conditions):
        return profile.get("is_pensioner") != "no"
    return True


def assess(summary, detail, profile, geography="match", stale=False):
    reasons = []

    def add(state, code, text):
        reasons.append({"state": state, "code": code, "text": text})

    if profile.get("customer_type", "RESIDENTIAL") == "BUSINESS":
        add("review", "commercial_pricing", "Commercial tax and tariff treatment is not modelled; verify this estimate.")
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
        text = " | ".join(dict.fromkeys(phrases))
        conditions = _rule_conditions(code, text) if text else None
        if conditions is None or _unresolved_alternative(conditions, text, profile):
            add("review", code, text or code)
            continue
        for key, expected in conditions:
            add("review" if stale else _condition_state(profile, key, expected), code, text)
    info = record.get("additionalInformation")
    info = info if isinstance(info, dict) else {}
    if info.get("bundleUri"):
        state = "review" if stale else _condition_state(profile, "accept_bundle_requirements")
        add(state, "bundle", "Check the required bundled products.")
    text = " ".join(str(record.get(k) or "") for k in ("displayName", "description")).strip()
    if not rules and re.search(HINTS, text, re.IGNORECASE):
        conditions = _rule_conditions("OTHER", text)
        if conditions is None or _unresolved_alternative(conditions, text, profile):
            add("review", "offer_text", text)
        else:
            for key, expected in conditions:
                add("review" if stale else _condition_state(profile, key, expected), "offer_text", text)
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
