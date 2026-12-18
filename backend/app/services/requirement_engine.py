import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from app.schemas.procurement import (
    FieldProvenance,
    LLMCandidateExtraction,
    PriorityFocus,
    RequestLifecycleStatus,
    RequirementManualUpdateRequest,
    StructuredRequirementState,
)

NUMBER_WORDS = {
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "fifteen", "twenty", "thirty", "forty", "fifty", "sixty",
    "seventy", "eighty", "ninety", "hundred", "thousand", "lakh", "lakhs", "crore",
    "week", "weeks", "fortnight", "month", "months", "tomorrow",
}

UNIT_PRICE_INDICATORS = (
    r"\beach\b",
    r"\bper\s+(?:unit|chair|item|piece|pc|desk|seat|table|unit)\b",
    r"\bapiece\b",
    r"\bunit\s+price\b",
    r"/\s*(?:unit|chair|item|pc|piece)\b",
)

TOTAL_BUDGET_INDICATORS = (
    r"\btotal\s+budget\b",
    r"\boverall\s+budget\b",
    r"\btotal\s+cost\b",
    r"\btotal\s+spend\b",
    r"\bin\s+total\b",
    r"\bbudget\s+of\b",
    r"\boverall\b",
    r"\blakh\b",
    r"\blakhs\b",
)

CLEAR_FIELD_PATTERNS = {
    "max_unit_price": (
        r"\b(?:no|clear|remove|without|drop|reset)\s+(?:max\s+)?(?:unit\s+price|price\s+per\s+\w+|price\s+ceiling|per\s+unit\s+limit)\b",
    ),
    "total_budget": (
        r"\b(?:no|clear|remove|without|drop|reset)\s+(?:total\s+budget|overall\s+budget|budget\s+cap|budget)\b",
    ),
    "brand_preference": (
        r"\b(?:no|clear|remove|without|any)\s+brand(?:\s+preference)?\b",
    ),
    "minimum_supplier_rating": (
        r"\b(?:no|clear|remove|without)\s+(?:minimum\s+)?rating\b",
    ),
}

EXPLICIT_CLEAR_WORDS_RE = re.compile(
    r"\b(?:no|clear|remove|without|drop|reset|unset|discard)\b", re.IGNORECASE
)

KNOWN_CITIES = {
    "pune": "Pune",
    "mumbai": "Mumbai",
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "delhi": "Delhi",
    "new delhi": "New Delhi",
    "ahmedabad": "Ahmedabad",
    "kolkata": "Kolkata",
    "chennai": "Chennai",
    "hyderabad": "Hyderabad",
    "secunderabad": "Secunderabad",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "noida": "Noida",
    "jaipur": "Jaipur",
    "surat": "Surat",
    "indore": "Indore",
    "nagpur": "Nagpur",
    "coimbatore": "Coimbatore",
    "kochi": "Kochi",
}

PRODUCT_CHANGE_RE = re.compile(
    r"\b(?:instead|change\s+(?:the\s+)?(?:item|product)|different\s+(?:item|product)|switch\s+to|replace\s+with)\b",
    re.IGNORECASE,
)


def _text_has_numeric_signal(text: str) -> bool:
    """Return True if the user message contains digits or explicit number/duration words."""
    if re.search(r"\d", text):
        return True
    words = set(re.findall(r"[a-zA-Z]+", text.lower()))
    return bool(words & NUMBER_WORDS)


def _has_unit_price_signal(text: str) -> bool:
    lower = text.lower()
    return any(re.search(pat, lower) for pat in UNIT_PRICE_INDICATORS)


def _has_total_budget_signal(text: str) -> bool:
    lower = text.lower()
    return any(re.search(pat, lower) for pat in TOTAL_BUDGET_INDICATORS)


def _detect_explicitly_cleared_fields(user_message: str, candidate: LLMCandidateExtraction) -> List[str]:
    """
    Only allow a field to be cleared when the user's message contains explicit clearing intent.
    Small local models (e.g. 1.5b) can mistakenly list newly supplied fields in `cleared_fields`;
    therefore candidate.cleared_fields is ignored unless backed by explicit clearing language in user_message.
    """
    cleared = set()
    lower = user_message.lower()
    for field_name, patterns in CLEAR_FIELD_PATTERNS.items():
        if any(re.search(pat, lower) for pat in patterns):
            cleared.add(field_name)

    if EXPLICIT_CLEAR_WORDS_RE.search(lower):
        for cf in candidate.cleared_fields or []:
            if cf in CLEAR_FIELD_PATTERNS and any(re.search(pat, lower) for pat in CLEAR_FIELD_PATTERNS[cf]):
                cleared.add(cf)

    return list(cleared)


def _normalize_location(loc: Optional[str]) -> Optional[str]:
    if not loc:
        return None
    cleaned = loc.strip()
    if not cleaned:
        return None
    lower = cleaned.lower()
    if lower in KNOWN_CITIES:
        return KNOWN_CITIES[lower]
    return cleaned[0].upper() + cleaned[1:] if len(cleaned) > 1 else cleaned.upper()


def _extract_deterministic_signals(user_message: str) -> Dict[str, Any]:
    """
    Extract unambiguous, explicitly stated procurement values directly from user_message
    to reinforce the local LLM when it omits a field in a multi-part or follow-up message.
    Never invents numbers or infers unit price from total budget.
    """
    extracted: Dict[str, Any] = {}
    text = user_message.strip()
    lower = text.lower()

    # 1. Explicit deadline days: e.g. "within 6 days", "in 7 days", "by 5 days", "deadline 10 days"
    deadline_match = re.search(
        r"\b(?:within|in|under|by|deadline(?:\s+of|\s+is)?|timeline(?:\s+of|\s+is)?)\s+(\d+)\s*days?\b"
        r"|\b(\d+)\s*days?\s+(?:delivery|timeline|deadline)\b",
        lower,
    )
    if deadline_match:
        days_str = deadline_match.group(1) or deadline_match.group(2)
        if days_str and int(days_str) > 0:
            extracted["delivery_deadline_days"] = int(days_str)

    # 2. Explicit quantity: e.g. "15 chairs", "25 ergonomic office chairs", "quantity to 30 units", "quantity: 20"
    qty_match = re.search(
        r"\b(?:quantity(?:\s+to|\s+of|\s+is|:|=)?\s*)(\d+)\b"
        r"|\b(\d+)\s+(?:[a-z]+\s+){0,3}?(?:chairs?|units?|pieces?|pcs|items?|desks?|tables?|seats?|monitors?|laptops?)\b",
        lower,
    )
    if qty_match:
        qty_str = qty_match.group(1) or qty_match.group(2)
        if qty_str and int(qty_str) > 0:
            extracted["quantity"] = int(qty_str)

    # 3. Explicit delivery location from known cities or "delivered to <City>" / "location to <City>"
    for city_lower, city_proper in KNOWN_CITIES.items():
        if re.search(rf"\b{re.escape(city_lower)}\b", lower):
            extracted["delivery_location"] = city_proper
            break
    if "delivery_location" not in extracted:
        loc_match = re.search(
            r"\b(?:delivered\s+to|delivery\s+(?:to|in|at)|location\s+(?:to|is|:))\s+([A-Za-z][A-Za-z\s]{1,25}?)(?:$|[.,;]|\s+(?:within|in|under|by|with|at|prioritizing)\b)",
            text,
            re.IGNORECASE,
        )
        if loc_match:
            candidate_loc = loc_match.group(1).strip()
            if candidate_loc.lower() not in {"our", "our office", "our new office", "office", "warehouse"}:
                extracted["delivery_location"] = _normalize_location(candidate_loc)

    return extracted


def build_initial_state() -> Dict[str, Any]:
    """Return a clean baseline StructuredRequirementState dictionary."""
    state = StructuredRequirementState(
        field_provenance={
            "item_name": FieldProvenance.MISSING.value,
            "quantity": FieldProvenance.MISSING.value,
            "max_unit_price": FieldProvenance.MISSING.value,
            "total_budget": FieldProvenance.MISSING.value,
            "delivery_location": FieldProvenance.MISSING.value,
            "delivery_deadline_days": FieldProvenance.MISSING.value,
            "specifications": FieldProvenance.MISSING.value,
            "brand_preference": FieldProvenance.MISSING.value,
            "minimum_supplier_rating": FieldProvenance.MISSING.value,
            "priority_focus": FieldProvenance.INFERRED.value,
        }
    )
    return state.model_dump(mode="json")


def evaluate_completeness_and_clarifications(
    state_dict: Dict[str, Any]
) -> Tuple[Dict[str, Any], str, str]:
    """
    Recompute missing_fields, ambiguous_fields, clarification_questions,
    is_complete_for_review, RequestLifecycleStatus, and an assistant response message.
    """
    missing: List[str] = []
    ambiguous: List[str] = list(state_dict.get("ambiguous_fields") or [])
    questions: List[str] = []
    provenance: Dict[str, str] = dict(state_dict.get("field_provenance") or {})

    # 1. Check required core procurement fields
    if not state_dict.get("item_name"):
        missing.append("item_name")
        provenance["item_name"] = FieldProvenance.MISSING.value
        questions.append("What specific product or item do you need to procure?")
    else:
        ambiguous = [a for a in ambiguous if a != "item_name"]

    if not state_dict.get("quantity") or int(state_dict["quantity"]) <= 0:
        missing.append("quantity")
        provenance["quantity"] = FieldProvenance.MISSING.value
        if "quantity" in ambiguous:
            questions.append("Could you specify the exact numeric quantity of units required?")
        else:
            questions.append("How many units do you need?")
    else:
        ambiguous = [a for a in ambiguous if a != "quantity"]

    if not state_dict.get("delivery_location"):
        missing.append("delivery_location")
        provenance["delivery_location"] = FieldProvenance.MISSING.value
        questions.append("Which city or location should the order be delivered to?")
    else:
        ambiguous = [a for a in ambiguous if a != "delivery_location"]

    if not state_dict.get("delivery_deadline_days") or int(state_dict["delivery_deadline_days"]) <= 0:
        missing.append("delivery_deadline_days")
        provenance["delivery_deadline_days"] = FieldProvenance.MISSING.value
        if "delivery_deadline_days" in ambiguous:
            questions.append("Within how many days do you need delivery completed (for example, within 7 days)?")
        else:
            questions.append("What is your maximum delivery timeline in days?")
    else:
        ambiguous = [a for a in ambiguous if a != "delivery_deadline_days"]

    # 2. Check price/budget ambiguity or complete absence
    has_unit_price = state_dict.get("max_unit_price") is not None
    has_total_budget = state_dict.get("total_budget") is not None

    if has_unit_price or has_total_budget:
        ambiguous = [a for a in ambiguous if a != "price_or_budget"]
    else:
        missing.append("price_constraint")
        if "price_or_budget" in ambiguous:
            questions.append(
                "Please clarify whether the stated amount is your maximum unit price (per item) or your total overall budget."
            )
        else:
            questions.append(
                "Do you have a maximum unit price per item (₹) or a total overall budget (₹) for this order?"
            )

    state_dict["field_provenance"] = provenance
    state_dict["missing_fields"] = missing
    state_dict["ambiguous_fields"] = ambiguous
    state_dict["clarification_questions"] = questions

    is_complete = (
        len(missing) == 0
        and len(ambiguous) == 0
        and bool(state_dict.get("item_name"))
        and bool(state_dict.get("quantity"))
        and bool(state_dict.get("delivery_location"))
        and bool(state_dict.get("delivery_deadline_days"))
        and (has_unit_price or has_total_budget)
    )
    state_dict["is_complete_for_review"] = is_complete

    if is_complete:
        status = RequestLifecycleStatus.PENDING_CONFIRMATION.value
        summary_parts = [
            f"{state_dict['quantity']} units of {state_dict['item_name']}",
            f"delivery to {state_dict['delivery_location']} within {state_dict['delivery_deadline_days']} days",
        ]
        if has_unit_price:
            summary_parts.append(f"max unit price ₹{state_dict['max_unit_price']}")
        if has_total_budget:
            summary_parts.append(f"total budget ₹{state_dict['total_budget']}")
        assistant_reply = (
            f"I have captured your procurement requirements ({', '.join(summary_parts)}). "
            "Please review the structured fields in the Requirement Review panel, make any edits if needed, "
            "and click 'Confirm Requirements' to proceed."
        )
    else:
        status = RequestLifecycleStatus.NEEDS_CLARIFICATION.value
        captured_bits = []
        if state_dict.get("item_name"):
            captured_bits.append(f"Product: {state_dict['item_name']}")
        if state_dict.get("quantity"):
            captured_bits.append(f"Quantity: {state_dict['quantity']} units")
        if state_dict.get("delivery_location"):
            captured_bits.append(f"Location: {state_dict['delivery_location']}")
        if state_dict.get("delivery_deadline_days"):
            captured_bits.append(f"Timeline: {state_dict['delivery_deadline_days']} days")
        if has_unit_price:
            captured_bits.append(f"Max Unit Price: ₹{state_dict['max_unit_price']}")
        if has_total_budget:
            captured_bits.append(f"Total Budget: ₹{state_dict['total_budget']}")

        prefix = (
            f"Recorded so far ({'; '.join(captured_bits)}). "
            if captured_bits
            else "Thank you. To help prepare your procurement request, "
        )
        bullet_q = "\n".join(f"- {q}" for q in questions)
        assistant_reply = f"{prefix}Please clarify the following:\n{bullet_q}"

    validated = StructuredRequirementState.model_validate(state_dict)
    return validated.model_dump(mode="json"), status, assistant_reply


def merge_extraction_into_state(
    existing_state: Optional[Dict[str, Any]],
    candidate: LLMCandidateExtraction,
    user_message: str,
) -> Tuple[Dict[str, Any], str, str]:
    """
    Merge validated LLM candidate extraction into existing requirement state while enforcing:
    1. No invented numeric values when user text lacks numeric signals.
    2. Strict separation of max_unit_price and total_budget (never infer one from the other).
    3. Explicit user corrections and cleared fields override previous values.
    4. Unrelated saved fields are preserved across follow-up turns.
    """
    state = dict(existing_state) if existing_state else build_initial_state()
    provenance: Dict[str, str] = dict(state.get("field_provenance") or {})
    ambiguous: List[str] = []
    state["last_llm_error"] = None
    state["confirmed_at"] = None  # Any new extraction turn requires fresh confirmation

    has_numbers_in_msg = _text_has_numeric_signal(user_message)
    unit_signal = _has_unit_price_signal(user_message)
    budget_signal = _has_total_budget_signal(user_message)
    lower_msg = user_message.lower()
    deterministic = _extract_deterministic_signals(user_message)

    # 0. Apply explicitly cleared fields first (only when user text has explicit clearing intent)
    cleared_fields = _detect_explicitly_cleared_fields(user_message, candidate)
    for cf in cleared_fields:
        if cf in state:
            state[cf] = None
            provenance[cf] = FieldProvenance.MISSING.value

    # 1. Textual fields (override when provided, preserve when None, avoid downgrading specific item_name to generic noun)
    for text_field in ("item_name", "category", "delivery_location", "brand_preference", "supplier_preferences"):
        val = getattr(candidate, text_field, None)
        if val is None and text_field in deterministic:
            val = deterministic[text_field]

        if val is not None and text_field not in cleared_fields:
            if text_field == "delivery_location":
                val = _normalize_location(val)
            elif text_field == "item_name" and state.get("item_name"):
                existing_item = str(state["item_name"]).strip()
                new_item = str(val).strip()
                # If follow-up says "15 chairs" and existing state already has "ergonomic office chairs",
                # preserve the more specific existing item_name unless user asked to change product.
                if (
                    len(existing_item) > len(new_item)
                    and new_item.lower().rstrip("s") in existing_item.lower()
                    and not PRODUCT_CHANGE_RE.search(user_message)
                ):
                    val = existing_item
            state[text_field] = val
            provenance[text_field] = FieldProvenance.EXPLICIT.value

    if candidate.priority_focus in {p.value for p in PriorityFocus}:
        state["priority_focus"] = candidate.priority_focus
        provenance["priority_focus"] = FieldProvenance.EXPLICIT.value

    if candidate.specifications:
        merged_specs = dict(state.get("specifications") or {})
        merged_specs.update(candidate.specifications)
        state["specifications"] = merged_specs
        provenance["specifications"] = FieldProvenance.EXPLICIT.value

    # 2. Numeric field: quantity
    cand_qty = candidate.quantity if candidate.quantity is not None else deterministic.get("quantity")
    if cand_qty is not None and "quantity" not in cleared_fields:
        if has_numbers_in_msg:
            state["quantity"] = cand_qty
            provenance["quantity"] = FieldProvenance.EXPLICIT.value
        else:
            # Reject invented quantity when user only said "some chairs" / "many"
            if state.get("quantity") is None:
                ambiguous.append("quantity")
                provenance["quantity"] = FieldProvenance.AMBIGUOUS.value
    elif any(w in lower_msg for w in ("some ", "few ", "several ", "many ")) and state.get("quantity") is None:
        ambiguous.append("quantity")
        provenance["quantity"] = FieldProvenance.AMBIGUOUS.value

    # 3. Numeric field: delivery_deadline_days
    cand_days = (
        candidate.delivery_deadline_days
        if candidate.delivery_deadline_days is not None
        else deterministic.get("delivery_deadline_days")
    )
    if cand_days is not None and "delivery_deadline_days" not in cleared_fields:
        if has_numbers_in_msg:
            state["delivery_deadline_days"] = cand_days
            provenance["delivery_deadline_days"] = FieldProvenance.EXPLICIT.value
        else:
            if state.get("delivery_deadline_days") is None:
                ambiguous.append("delivery_deadline_days")
                provenance["delivery_deadline_days"] = FieldProvenance.AMBIGUOUS.value
    elif any(w in lower_msg for w in ("urgent", "urgently", "asap", "immediately", "soon")) and state.get("delivery_deadline_days") is None:
        ambiguous.append("delivery_deadline_days")
        provenance["delivery_deadline_days"] = FieldProvenance.AMBIGUOUS.value

    # 4. Numeric field: minimum_supplier_rating
    if candidate.minimum_supplier_rating is not None and "minimum_supplier_rating" not in cleared_fields:
        if has_numbers_in_msg:
            state["minimum_supplier_rating"] = float(candidate.minimum_supplier_rating)
            provenance["minimum_supplier_rating"] = FieldProvenance.EXPLICIT.value

    # 5. Strict separation & grounding of max_unit_price vs. total_budget
    cand_unit = candidate.max_unit_price if "max_unit_price" not in cleared_fields else None
    cand_budget = candidate.total_budget if "total_budget" not in cleared_fields else None

    if not has_numbers_in_msg:
        # Reject any invented price/budget when user only said "cheap" / "low cost" / "affordable"
        cand_unit = None
        cand_budget = None
    else:
        # Prevent LLM from auto-calculating total_budget = quantity * max_unit_price or vice versa
        if cand_unit is not None and cand_budget is not None:
            if unit_signal and not budget_signal:
                cand_budget = None
            elif budget_signal and not unit_signal:
                cand_unit = None

        # If user gave a budget signal only, but LLM put the number in max_unit_price, move it to total_budget
        if cand_unit is not None and cand_budget is None and budget_signal and not unit_signal:
            cand_budget = cand_unit
            cand_unit = None

        # If user gave a unit-price signal only, but LLM put the number in total_budget, move it to max_unit_price
        if cand_budget is not None and cand_unit is None and unit_signal and not budget_signal:
            cand_unit = cand_budget
            cand_budget = None

        if cand_unit is not None:
            state["max_unit_price"] = str(Decimal(str(cand_unit)).quantize(Decimal("0.01")))
            provenance["max_unit_price"] = FieldProvenance.EXPLICIT.value

        if cand_budget is not None:
            state["total_budget"] = str(Decimal(str(cand_budget)).quantize(Decimal("0.01")))
            provenance["total_budget"] = FieldProvenance.EXPLICIT.value

    state["field_provenance"] = provenance
    state["ambiguous_fields"] = ambiguous

    return evaluate_completeness_and_clarifications(state)

def apply_manual_updates_to_state(
    existing_state: Optional[Dict[str, Any]],
    update_req: RequirementManualUpdateRequest,
) -> Tuple[Dict[str, Any], str]:
    """
    Apply user review/edit form changes directly to structured state.
    Preserves existing values when optional fields are omitted from the request,
    clears fields explicitly set to None/empty, and marks updated values as USER_CONFIRMED.
    """
    state = dict(existing_state) if existing_state else build_initial_state()
    provenance: Dict[str, str] = dict(state.get("field_provenance") or {})

    update_data = update_req.model_dump()
    fields_set = set(update_req.model_fields_set)
    for field_name in (
        "item_name",
        "category",
        "quantity",
        "max_unit_price",
        "total_budget",
        "currency",
        "delivery_location",
        "delivery_deadline_days",
        "specifications",
        "brand_preference",
        "minimum_supplier_rating",
        "supplier_preferences",
        "priority_focus",
    ):
        if field_name not in fields_set:
            continue
        val = update_data.get(field_name)
        if isinstance(val, Decimal):
            val = str(val.quantize(Decimal("0.01")))
        state[field_name] = val
        if val is not None and val != {} and val != "":
            provenance[field_name] = FieldProvenance.USER_CONFIRMED.value
        else:
            provenance[field_name] = FieldProvenance.MISSING.value

    state["field_provenance"] = provenance
    state["ambiguous_fields"] = []
    state["last_llm_error"] = None
    state["confirmed_at"] = None  # Editing resets confirmation until user clicks Confirm

    updated_state, status, _ = evaluate_completeness_and_clarifications(state)
    return updated_state, status

def confirm_requirement_state(
    existing_state: Optional[Dict[str, Any]]
) -> Tuple[Dict[str, Any], str]:
    """
    Validate that the requirement state is complete and mark it CONFIRMED.
    Raises ValueError if mandatory fields are still missing or ambiguous.
    """
    state = dict(existing_state) if existing_state else build_initial_state()
    evaluated_state, _, _ = evaluate_completeness_and_clarifications(state)

    if not evaluated_state.get("is_complete_for_review"):
        missing_list = ", ".join(evaluated_state.get("missing_fields") or [])
        ambig_list = ", ".join(evaluated_state.get("ambiguous_fields") or [])
        details = "; ".join(filter(None, [f"missing: {missing_list}" if missing_list else "", f"ambiguous: {ambig_list}" if ambig_list else ""]))
        raise ValueError(f"Requirements cannot be confirmed until all required fields are complete ({details}).")

    provenance = dict(evaluated_state.get("field_provenance") or {})
    for k, v in list(provenance.items()):
        if evaluated_state.get(k) is not None and evaluated_state.get(k) != {}:
            provenance[k] = FieldProvenance.USER_CONFIRMED.value

    evaluated_state["field_provenance"] = provenance
    evaluated_state["confirmed_at"] = datetime.now(timezone.utc).isoformat()
    return evaluated_state, RequestLifecycleStatus.CONFIRMED.value
