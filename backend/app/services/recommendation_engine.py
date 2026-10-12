import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import ProcurementRequest, Product, RecommendationSnapshot, Supplier, SupplierOffer
from app.schemas.procurement import (
    CandidateOfferEvaluation,
    EligibilityStatus,
    PriorityFocus,
    RecommendationSnapshotResponse,
    RequestLifecycleStatus,
    ScoreBreakdown,
    StructuredRequirementState,
)
from app.services.ollama_service import generate_grounded_recommendation_rationale

GENERIC_ITEM_STOP_WORDS: Set[str] = {
    "office",
    "commercial",
    "corporate",
    "business",
    "standard",
    "new",
    "need",
    "buy",
    "require",
    "required",
    "purchase",
    "order",
    "unit",
    "piece",
    "item",
    "product",
    "good",
    "best",
    "quality",
    "fast",
    "urgent",
    "cheap",
    "budget",
    "for",
    "with",
    "and",
    "the",
    "a",
    "an",
}

GENERIC_SPEC_KEY_WORDS: Set[str] = {
    "spec",
    "specs",
    "specification",
    "specifications",
    "feature",
    "features",
    "attribute",
    "attributes",
    "requirement",
    "requirements",
    "true",
    "yes",
    "required",
    "must",
    "have",
    "with",
}

CITY_ALIASES: Dict[str, str] = {
    "bangalore": "bengaluru",
    "bengaluru": "bengaluru",
    "gurgaon": "gurugram",
    "gurugram": "gurugram",
    "new delhi": "delhi",
}

PRIORITY_WEIGHTS: Dict[str, Tuple[float, float, float]] = {
    # (price_weight, delivery_weight, quality_weight)
    PriorityFocus.PRICE.value: (0.65, 0.20, 0.15),
    PriorityFocus.DELIVERY_SPEED.value: (0.20, 0.65, 0.15),
    PriorityFocus.QUALITY.value: (0.20, 0.15, 0.65),
    PriorityFocus.BALANCED.value: (0.40, 0.30, 0.30),
}


def _quantize_money(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _round_score(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _singularize_token(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _tokenize_normalized(text: Optional[str]) -> List[str]:
    if not text:
        return []
    raw_tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [_singularize_token(t) for t in raw_tokens if t]


def _normalize_city(city: Optional[str]) -> str:
    if not city:
        return ""
    cleaned = re.sub(r"\s+", " ", city.strip().lower())
    return CITY_ALIASES.get(cleaned, cleaned)


def compute_requirement_fingerprint(state: StructuredRequirementState) -> str:
    """
    Compute deterministic SHA-256 hex digest of the substantive requirement content.
    Excludes `confirmed_at` and `last_llm_error` so re-confirming identical requirements
    does not make a snapshot stale solely due to a timestamp update.
    """
    norm_specs: Dict[str, Any] = {}
    if isinstance(state.specifications, dict):
        for k in sorted(state.specifications.keys(), key=lambda x: str(x).lower()):
            v = state.specifications[k]
            norm_specs[str(k).strip().lower()] = (
                str(v).strip().lower() if not isinstance(v, (bool, int, float)) else v
            )

    canonical_payload = {
        "item_name": (state.item_name or "").strip().lower(),
        "category": (state.category or "").strip().lower() or None,
        "quantity": int(state.quantity) if state.quantity is not None else None,
        "max_unit_price": (
            str(_quantize_money(state.max_unit_price))
            if state.max_unit_price is not None
            else None
        ),
        "total_budget": (
            str(_quantize_money(state.total_budget))
            if state.total_budget is not None
            else None
        ),
        "currency": (state.currency or "INR").strip().upper(),
        "delivery_location": _normalize_city(state.delivery_location),
        "delivery_deadline_days": (
            int(state.delivery_deadline_days)
            if state.delivery_deadline_days is not None
            else None
        ),
        "brand_preference": (state.brand_preference or "").strip().lower() or None,
        "minimum_supplier_rating": (
            str(_quantize_money(state.minimum_supplier_rating))
            if state.minimum_supplier_rating is not None
            else None
        ),
        "specifications": norm_specs,
        "supplier_preferences": (state.supplier_preferences or "").strip().lower() or None,
        "priority_focus": (state.priority_focus or PriorityFocus.BALANCED.value).strip().lower(),
    }
    encoded = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _build_product_verified_tokens(product: Product) -> Set[str]:
    tokens = set(_tokenize_normalized(product.name))
    tokens.update(_tokenize_normalized(product.category))
    if product.brand:
        tokens.update(_tokenize_normalized(product.brand))
    if isinstance(product.specifications, dict):
        for k, v in product.specifications.items():
            if isinstance(v, bool):
                if v is True:
                    tokens.update(_tokenize_normalized(str(k)))
            elif v is not None:
                tokens.update(_tokenize_normalized(str(k)))
                tokens.update(_tokenize_normalized(str(v)))
    return tokens


def _verify_product_and_specifications(
    state: StructuredRequirementState, product: Product
) -> Tuple[List[str], List[str]]:
    """
    Fail-closed verification of item_name, category, brand_preference, and specifications
    against actual catalog Product data.
    Returns (core_failures, passed_checks).
    """
    failures: List[str] = []
    passed: List[str] = []

    req_item_tokens = [
        t for t in _tokenize_normalized(state.item_name) if t not in GENERIC_ITEM_STOP_WORDS
    ]
    prod_name_tokens = set(_tokenize_normalized(product.name))
    prod_all_tokens = _build_product_verified_tokens(product)

    if not req_item_tokens:
        failures.append(
            f"Product mismatch: requested item '{state.item_name}' has no verifiable product tokens."
        )
    else:
        head_noun = req_item_tokens[-1]
        missing_tokens = [t for t in req_item_tokens if t not in prod_all_tokens]
        if head_noun not in prod_name_tokens or missing_tokens:
            failures.append(
                f"Product mismatch: requested '{state.item_name}' does not match catalog product '{product.name}'."
            )
        else:
            passed.append(f"Product matches '{product.name}'")

    # Category verification (if explicitly requested)
    if state.category and state.category.strip():
        req_cat_tokens = [
            t for t in _tokenize_normalized(state.category) if t not in {"the", "and", "for"}
        ]
        prod_cat_tokens = set(_tokenize_normalized(product.category))
        if not req_cat_tokens or not all(t in prod_cat_tokens for t in req_cat_tokens):
            failures.append(
                f"Category mismatch: requested category '{state.category}', catalog category is '{product.category}'."
            )
        else:
            passed.append(f"Category matches '{product.category}'")

    # Brand verification (fail-closed if requested)
    if state.brand_preference and state.brand_preference.strip():
        req_brand = state.brand_preference.strip()
        prod_brand = (product.brand or "").strip()
        if not prod_brand or req_brand.lower() != prod_brand.lower():
            failures.append(
                f"Brand mismatch: requested brand '{req_brand}', catalog brand is '{prod_brand or 'Unspecified'}'."
            )
        else:
            passed.append(f"Brand matches '{prod_brand}'")

    # Specifications verification (fail-closed for every requested entry)
    if isinstance(state.specifications, dict) and len(state.specifications) > 0:
        prod_specs = product.specifications if isinstance(product.specifications, dict) else {}
        norm_prod_specs: Dict[str, Tuple[str, Any]] = {}
        for pk, pv in prod_specs.items():
            norm_key = "_".join(_tokenize_normalized(str(pk)))
            norm_prod_specs[norm_key] = (str(pk), pv)

        for req_k, req_v in state.specifications.items():
            norm_req_k = "_".join(_tokenize_normalized(str(req_k)))
            req_display = f"{req_k}={req_v}"

            if norm_req_k in norm_prod_specs:
                orig_pk, actual_val = norm_prod_specs[norm_req_k]
                if isinstance(actual_val, bool):
                    req_truthy = (
                        req_v is True
                        or str(req_v).strip().lower() in {"true", "yes", "1", "required", "supported"}
                    )
                    if actual_val is True and req_truthy:
                        passed.append(f"Specification verified: {orig_pk}=True")
                    elif actual_val is False and not req_truthy:
                        passed.append(f"Specification verified: {orig_pk}=False")
                    else:
                        failures.append(
                            f"Specification mismatch: required '{req_display}', catalog has '{orig_pk}={actual_val}'."
                        )
                elif isinstance(actual_val, (int, float)):
                    num_match = re.search(r"\d+(?:\.\d+)?", str(req_v))
                    if num_match:
                        req_num = float(num_match.group(0))
                        if float(actual_val) >= req_num:
                            passed.append(
                                f"Specification verified: {orig_pk}={actual_val} (meets {req_v})"
                            )
                        else:
                            failures.append(
                                f"Specification shortfall: required '{req_display}', catalog has '{orig_pk}={actual_val}'."
                            )
                    else:
                        failures.append(
                            f"Unverifiable numeric specification: required '{req_display}' against '{orig_pk}={actual_val}'."
                        )
                else:
                    req_val_tokens = set(_tokenize_normalized(str(req_v))) - GENERIC_SPEC_KEY_WORDS
                    actual_val_tokens = set(_tokenize_normalized(str(actual_val)))
                    if req_val_tokens and req_val_tokens.issubset(actual_val_tokens):
                        passed.append(f"Specification verified: {orig_pk}='{actual_val}'")
                    else:
                        failures.append(
                            f"Specification mismatch: required '{req_display}', catalog has '{orig_pk}={actual_val}'."
                        )
            else:
                # Check if free-form specification phrase is verifiable in truthy product tokens
                combined_tokens = (
                    set(_tokenize_normalized(f"{req_k} {req_v}")) - GENERIC_SPEC_KEY_WORDS
                )
                if combined_tokens and combined_tokens.issubset(prod_all_tokens):
                    passed.append(f"Specification verified: '{req_k}: {req_v}'")
                else:
                    failures.append(
                        f"Unverified specification: required '{req_k}: {req_v}' is not supported by catalog product specifications."
                    )

    return failures, passed


def _evaluate_single_offer(
    state: StructuredRequirementState,
    offer: SupplierOffer,
    supplier: Supplier,
    product: Product,
) -> CandidateOfferEvaluation:
    """
    Evaluate a single SupplierOffer against confirmed StructuredRequirementState using
    two-stage constraint checking:
      - Stage A: Core identity & capability constraints (active status, product/brand/specs, location, positive stock)
      - Stage B: Quantitative operational thresholds (full quantity stock, price/budget, deadline, minimum rating)
    """
    core_failures: List[str] = []
    operational_failures: List[str] = []
    passed_checks: List[str] = []

    req_qty = int(state.quantity)
    unit_price = _quantize_money(offer.unit_price)
    total_price = _quantize_money(unit_price * Decimal(req_qty))
    supplier_rating = _quantize_money(supplier.rating)
    supplier_locations = list(supplier.service_locations or [])

    # --- Stage A.1: Supplier Active Status ---
    if not supplier.is_active:
        core_failures.append("Supplier is currently inactive and cannot accept new purchase orders.")
    else:
        passed_checks.append("Supplier is active")

    # --- Stage A.2: Product, Category, Brand & Specifications ---
    prod_failures, prod_passed = _verify_product_and_specifications(state, product)
    core_failures.extend(prod_failures)
    passed_checks.extend(prod_passed)

    # --- Stage A.3: Delivery Location Coverage ---
    req_city_norm = _normalize_city(state.delivery_location)
    served_cities_norm = {_normalize_city(loc) for loc in supplier_locations}
    if req_city_norm not in served_cities_norm:
        locs_label = ", ".join(supplier_locations) if supplier_locations else "None"
        core_failures.append(
            f"Delivery location '{state.delivery_location}' is not served (serves: {locs_label})."
        )
    else:
        passed_checks.append(f"Serves delivery location '{state.delivery_location}'")

    # --- Stage A.4 & Stage B.1: Stock Availability (Single-Supplier Full Fulfilment) ---
    if offer.available_stock <= 0:
        core_failures.append(
            f"Out of stock (0 units available; {req_qty} units required)."
        )
    elif offer.available_stock < req_qty:
        operational_failures.append(
            f"Insufficient stock for full single-supplier fulfilment: {offer.available_stock} units available vs {req_qty} required (order splitting is not permitted)."
        )
    else:
        passed_checks.append(
            f"Full stock available ({offer.available_stock} >= {req_qty} units)"
        )

    # --- Stage B.2: Unit Price & Total Budget Constraints ---
    price_budget_reasons: List[str] = []
    if state.max_unit_price is not None:
        max_unit = _quantize_money(state.max_unit_price)
        if unit_price > max_unit:
            price_budget_reasons.append(
                f"Unit price ₹{unit_price:,.2f} exceeds maximum unit price ceiling of ₹{max_unit:,.2f}."
            )
        else:
            passed_checks.append(
                f"Unit price ₹{unit_price:,.2f} is within ₹{max_unit:,.2f} ceiling"
            )

    if state.total_budget is not None:
        max_total = _quantize_money(state.total_budget)
        if total_price > max_total:
            price_budget_reasons.append(
                f"Total order price ₹{total_price:,.2f} ({req_qty} × ₹{unit_price:,.2f}) exceeds total budget cap of ₹{max_total:,.2f}."
            )
        else:
            passed_checks.append(
                f"Total price ₹{total_price:,.2f} is within ₹{max_total:,.2f} total budget"
            )

    if price_budget_reasons:
        operational_failures.append(" ".join(price_budget_reasons))

    # --- Stage B.3: Delivery Deadline Constraint ---
    req_deadline = int(state.delivery_deadline_days)
    if offer.delivery_days > req_deadline:
        operational_failures.append(
            f"Delivery estimate of {offer.delivery_days} days exceeds required deadline of {req_deadline} days."
        )
    else:
        passed_checks.append(
            f"Delivery within {offer.delivery_days} days (meets {req_deadline}-day deadline)"
        )

    # --- Stage B.4: Minimum Supplier Rating Constraint ---
    if state.minimum_supplier_rating is not None:
        min_rating = _quantize_money(state.minimum_supplier_rating)
        if supplier_rating < min_rating:
            operational_failures.append(
                f"Supplier rating {supplier_rating:.2f}/5.00 is below required minimum rating of {min_rating:.2f}/5.00."
            )
        else:
            passed_checks.append(
                f"Supplier rating {supplier_rating:.2f}/5.00 meets minimum {min_rating:.2f}"
            )

    # --- Three-Tier Eligibility Classification ---
    all_failures = core_failures + operational_failures
    if len(core_failures) == 0 and len(operational_failures) == 0:
        eligibility_status = EligibilityStatus.ELIGIBLE.value
        is_eligible = True
    elif len(core_failures) == 0 and len(operational_failures) == 1:
        eligibility_status = EligibilityStatus.PARTIALLY_ELIGIBLE.value
        is_eligible = False
    else:
        eligibility_status = EligibilityStatus.INELIGIBLE.value
        is_eligible = False

    return CandidateOfferEvaluation(
        offer_id=offer.id,
        supplier_id=supplier.id,
        supplier_name=supplier.name,
        is_supplier_active=supplier.is_active,
        supplier_rating=supplier_rating,
        supplier_locations=supplier_locations,
        product_id=product.id,
        product_name=product.name,
        product_category=product.category,
        product_brand=product.brand,
        product_specifications=dict(product.specifications or {}),
        unit_price=unit_price,
        requested_quantity=req_qty,
        total_price=total_price,
        available_stock=offer.available_stock,
        delivery_days=offer.delivery_days,
        eligibility_status=eligibility_status,
        is_eligible=is_eligible,
        failure_reasons=all_failures,
        passed_checks=passed_checks,
        rank=None,
        score_breakdown=None,
        is_recommended=False,
    )


def _rank_eligible_offers(
    evaluations: List[CandidateOfferEvaluation],
    state: StructuredRequirementState,
) -> List[CandidateOfferEvaluation]:
    """
    Compute normalized scores and deterministic rankings strictly for ELIGIBLE offers.
    PARTIALLY_ELIGIBLE and INELIGIBLE offers always keep rank=None, score_breakdown=None, is_recommended=False.
    """
    eligible = [ev for ev in evaluations if ev.eligibility_status == EligibilityStatus.ELIGIBLE.value]
    partially_eligible = [
        ev for ev in evaluations if ev.eligibility_status == EligibilityStatus.PARTIALLY_ELIGIBLE.value
    ]
    ineligible = [
        ev for ev in evaluations if ev.eligibility_status == EligibilityStatus.INELIGIBLE.value
    ]

    priority = (state.priority_focus or PriorityFocus.BALANCED.value).strip().lower()
    if priority not in PRIORITY_WEIGHTS:
        priority = PriorityFocus.BALANCED.value
    w_price, w_delivery, w_quality = PRIORITY_WEIGHTS[priority]

    if len(eligible) == 1:
        sole = eligible[0]
        p_score = 100.0
        d_score = 100.0
        q_score = _round_score((float(sole.supplier_rating) / 5.0) * 100.0)
        comp = _round_score(w_price * p_score + w_delivery * d_score + w_quality * q_score)
        sole.score_breakdown = ScoreBreakdown(
            price_score=p_score,
            delivery_score=d_score,
            quality_score=q_score,
            composite_score=comp,
        )
        sole.rank = 1
        sole.is_recommended = True
    elif len(eligible) >= 2:
        min_price = min(ev.unit_price for ev in eligible)
        max_price = max(ev.unit_price for ev in eligible)
        min_days = min(ev.delivery_days for ev in eligible)
        max_days = max(ev.delivery_days for ev in eligible)

        for ev in eligible:
            if max_price == min_price:
                p_score = 100.0
            else:
                p_score = _round_score(
                    100.0 * float(max_price - ev.unit_price) / float(max_price - min_price)
                )

            if max_days == min_days:
                d_score = 100.0
            else:
                d_score = _round_score(
                    100.0 * float(max_days - ev.delivery_days) / float(max_days - min_days)
                )

            q_score = _round_score((float(ev.supplier_rating) / 5.0) * 100.0)
            comp = _round_score(w_price * p_score + w_delivery * d_score + w_quality * q_score)
            ev.score_breakdown = ScoreBreakdown(
                price_score=p_score,
                delivery_score=d_score,
                quality_score=q_score,
                composite_score=comp,
            )

        pref_str = (state.supplier_preferences or "").strip().lower()

        def _sort_key(ev: CandidateOfferEvaluation) -> Tuple[Any, ...]:
            comp_val = ev.score_breakdown.composite_score if ev.score_breakdown else 0.0
            pref_tie = 0 if (pref_str and pref_str in ev.supplier_name.lower()) else 1
            if priority == PriorityFocus.PRICE.value:
                return (
                    -comp_val,
                    ev.unit_price,
                    ev.delivery_days,
                    -ev.supplier_rating,
                    pref_tie,
                    ev.supplier_name.lower(),
                    str(ev.offer_id),
                )
            if priority == PriorityFocus.DELIVERY_SPEED.value:
                return (
                    -comp_val,
                    ev.delivery_days,
                    ev.unit_price,
                    -ev.supplier_rating,
                    pref_tie,
                    ev.supplier_name.lower(),
                    str(ev.offer_id),
                )
            if priority == PriorityFocus.QUALITY.value:
                return (
                    -comp_val,
                    -ev.supplier_rating,
                    ev.unit_price,
                    ev.delivery_days,
                    pref_tie,
                    ev.supplier_name.lower(),
                    str(ev.offer_id),
                )
            return (
                -comp_val,
                ev.unit_price,
                ev.delivery_days,
                -ev.supplier_rating,
                pref_tie,
                ev.supplier_name.lower(),
                str(ev.offer_id),
            )

        eligible.sort(key=_sort_key)
        for idx, ev in enumerate(eligible, start=1):
            ev.rank = idx
            ev.is_recommended = idx == 1

    # Ensure non-eligible items remain strictly unranked and ordered deterministically
    for non_elig in partially_eligible + ineligible:
        non_elig.is_eligible = False
        non_elig.rank = None
        non_elig.score_breakdown = None
        non_elig.is_recommended = False

    partially_eligible.sort(key=lambda e: (e.supplier_name.lower(), str(e.offer_id)))
    ineligible.sort(key=lambda e: (e.supplier_name.lower(), str(e.offer_id)))

    return eligible + partially_eligible + ineligible


def _build_deterministic_rationale(
    ordered_evaluations: List[CandidateOfferEvaluation],
    state: StructuredRequirementState,
) -> str:
    eligible = [
        ev for ev in ordered_evaluations if ev.eligibility_status == EligibilityStatus.ELIGIBLE.value
    ]
    partial = [
        ev
        for ev in ordered_evaluations
        if ev.eligibility_status == EligibilityStatus.PARTIALLY_ELIGIBLE.value
    ]
    ineligible = [
        ev
        for ev in ordered_evaluations
        if ev.eligibility_status == EligibilityStatus.INELIGIBLE.value
    ]
    total = len(ordered_evaluations)
    priority_label = (state.priority_focus or "balanced").replace("_", " ")

    if not eligible:
        reasons_summary = []
        for ev in ordered_evaluations[:4]:
            first_reason = ev.failure_reasons[0] if ev.failure_reasons else "Constraint mismatch"
            reasons_summary.append(f"{ev.supplier_name}: {first_reason}")
        joined_reasons = " | ".join(reasons_summary)
        return (
            f"No eligible supplier found out of {total} evaluated offer(s) for {state.quantity} units of "
            f"'{state.item_name}' to {state.delivery_location} within {state.delivery_deadline_days} days. "
            f"{len(partial)} offer(s) were partially eligible and {len(ineligible)} offer(s) were ineligible. "
            f"Key exclusion reasons: {joined_reasons}. Please revise quantity, budget, delivery location, or deadline."
        )

    winner = eligible[0]
    score_val = winner.score_breakdown.composite_score if winner.score_breakdown else 100.0
    base_text = (
        f"Recommended #1 Supplier: {winner.supplier_name} for {winner.requested_quantity} units of "
        f"'{winner.product_name}' at ₹{winner.unit_price:,.2f}/unit (Total: ₹{winner.total_price:,.2f}), "
        f"delivering to {state.delivery_location} in {winner.delivery_days} days "
        f"(Rating: {winner.supplier_rating:.2f}/5.00, Composite Score: {score_val:.2f}/100 under '{priority_label}' priority). "
        f"{len(eligible)} of {total} evaluated supplier offer(s) satisfied all mandatory hard constraints."
    )

    if len(eligible) > 1:
        runner_up = eligible[1]
        r_score = runner_up.score_breakdown.composite_score if runner_up.score_breakdown else 0.0
        base_text += (
            f" Runner-up #2 Eligible Alternative: {runner_up.supplier_name} at ₹{runner_up.unit_price:,.2f}/unit "
            f"(Total: ₹{runner_up.total_price:,.2f}, {runner_up.delivery_days} days, Rating: {runner_up.supplier_rating:.2f}/5.00, "
            f"Composite Score: {r_score:.2f}/100)."
        )

    excluded = partial + ineligible
    if excluded:
        excl_notes = [
            f"{ev.supplier_name} ({ev.eligibility_status}: {ev.failure_reasons[0]})"
            for ev in excluded[:4]
            if ev.failure_reasons
        ]
        if excl_notes:
            base_text += f" Excluded offers: {'; '.join(excl_notes)}."

    return base_text


def evaluate_and_persist_recommendations(
    db: Session,
    proc_req: ProcurementRequest,
    use_llm_explanation: bool = True,
) -> RecommendationSnapshotResponse:
    """
    Validate confirmed procurement request, evaluate all catalog SupplierOffers deterministically,
    rank eligible offers, generate a grounded explanation (with deterministic fallback),
    persist an immutable RecommendationSnapshot, and return RecommendationSnapshotResponse.
    """
    raw_state = dict(proc_req.structured_data) if proc_req.structured_data else {}
    state = StructuredRequirementState.model_validate(raw_state)

    if (
        proc_req.status != RequestLifecycleStatus.CONFIRMED.value
        or not state.is_complete_for_review
        or len(state.missing_fields) > 0
        or not state.item_name
        or not state.quantity
        or not state.delivery_location
        or not state.delivery_deadline_days
    ):
        raise ValueError(
            "Procurement requirements must be complete and explicitly confirmed before supplier evaluation."
        )

    stmt = (
        select(SupplierOffer)
        .options(joinedload(SupplierOffer.supplier), joinedload(SupplierOffer.product))
        .join(SupplierOffer.supplier)
        .join(SupplierOffer.product)
        .order_by(SupplierOffer.unit_price.asc(), Supplier.name.asc())
    )
    offers = db.execute(stmt).scalars().all()

    raw_evaluations: List[CandidateOfferEvaluation] = []
    for offer in offers:
        ev = _evaluate_single_offer(
            state=state,
            offer=offer,
            supplier=offer.supplier,
            product=offer.product,
        )
        raw_evaluations.append(ev)

    ordered_evaluations = _rank_eligible_offers(raw_evaluations, state)
    deterministic_rationale = _build_deterministic_rationale(ordered_evaluations, state)

    winner = next((ev for ev in ordered_evaluations if ev.is_recommended), None)
    non_eligible_names = [
        ev.supplier_name for ev in ordered_evaluations if not ev.is_eligible
    ]

    if use_llm_explanation and winner is not None:
        final_rationale, explanation_source = generate_grounded_recommendation_rationale(
            deterministic_rationale=deterministic_rationale,
            recommended_supplier_name=winner.supplier_name,
            recommended_unit_price_str=f"{winner.unit_price:.2f}",
            recommended_total_price_str=f"{winner.total_price:.2f}",
            recommended_delivery_days=winner.delivery_days,
            ineligible_supplier_names=non_eligible_names,
        )
    else:
        final_rationale = deterministic_rationale
        explanation_source = "deterministic"

    fingerprint = compute_requirement_fingerprint(state)
    requirement_snapshot = {
        "item_name": state.item_name,
        "category": state.category,
        "quantity": state.quantity,
        "max_unit_price": str(state.max_unit_price) if state.max_unit_price is not None else None,
        "total_budget": str(state.total_budget) if state.total_budget is not None else None,
        "currency": state.currency,
        "delivery_location": state.delivery_location,
        "delivery_deadline_days": state.delivery_deadline_days,
        "brand_preference": state.brand_preference,
        "minimum_supplier_rating": (
            str(state.minimum_supplier_rating)
            if state.minimum_supplier_rating is not None
            else None
        ),
        "specifications": dict(state.specifications or {}),
        "supplier_preferences": state.supplier_preferences,
        "priority_focus": state.priority_focus,
        "confirmed_at_when_evaluated": state.confirmed_at,
    }

    snapshot_envelope = {
        "requirement_fingerprint": fingerprint,
        "requirement_snapshot": requirement_snapshot,
        "priority_focus": state.priority_focus,
        "explanation_source": explanation_source,
        "evaluations": [ev.model_dump(mode="json") for ev in ordered_evaluations],
    }

    snapshot_row = RecommendationSnapshot(
        request_id=proc_req.id,
        candidate_evaluations=snapshot_envelope,
        recommended_offer_id=winner.offer_id if winner else None,
        ranking_rationale=final_rationale,
        user_decision="PENDING",
        created_at=datetime.now(timezone.utc),
    )
    db.add(snapshot_row)
    db.commit()
    db.refresh(snapshot_row)

    return serialize_recommendation_snapshot(snapshot_row, proc_req)


def serialize_recommendation_snapshot(
    snapshot: RecommendationSnapshot,
    proc_req: ProcurementRequest,
) -> RecommendationSnapshotResponse:
    """
    Deserialize a stored RecommendationSnapshot row and compute live staleness against
    the current ProcurementRequest state without mutating the historical snapshot.
    """
    current_state = StructuredRequirementState.model_validate(proc_req.structured_data or {})
    current_fingerprint = compute_requirement_fingerprint(current_state)

    raw_payload = snapshot.candidate_evaluations
    if isinstance(raw_payload, dict):
        saved_fingerprint = raw_payload.get("requirement_fingerprint", "")
        req_snapshot = raw_payload.get("requirement_snapshot") or {}
        priority_focus = raw_payload.get("priority_focus") or current_state.priority_focus
        explanation_source = raw_payload.get("explanation_source") or "deterministic"
        eval_dicts = raw_payload.get("evaluations") or []
    elif isinstance(raw_payload, list):
        saved_fingerprint = ""
        req_snapshot = {}
        priority_focus = current_state.priority_focus
        explanation_source = "deterministic"
        eval_dicts = raw_payload
    else:
        saved_fingerprint = ""
        req_snapshot = {}
        priority_focus = current_state.priority_focus
        explanation_source = "deterministic"
        eval_dicts = []

    evaluations = [CandidateOfferEvaluation.model_validate(item) for item in eval_dicts]

    is_stale = False
    stale_reason: Optional[str] = None
    if (
        proc_req.status != RequestLifecycleStatus.CONFIRMED.value
        or not current_state.is_complete_for_review
    ):
        is_stale = True
        stale_reason = (
            "Requirements are currently unconfirmed. Confirm requirements and re-evaluate suppliers."
        )
    elif saved_fingerprint != current_fingerprint:
        is_stale = True
        stale_reason = (
            "Confirmed requirements have changed since this comparison was generated. "
            "Re-evaluate suppliers to update recommendations."
        )

    eligible_count = sum(
        1 for e in evaluations if e.eligibility_status == EligibilityStatus.ELIGIBLE.value
    )
    partially_eligible_count = sum(
        1
        for e in evaluations
        if e.eligibility_status == EligibilityStatus.PARTIALLY_ELIGIBLE.value
    )
    ineligible_count = sum(
        1 for e in evaluations if e.eligibility_status == EligibilityStatus.INELIGIBLE.value
    )
    recommended_offer = next((e for e in evaluations if e.is_recommended), None)

    return RecommendationSnapshotResponse(
        id=snapshot.id,
        request_id=snapshot.request_id,
        conversation_id=proc_req.conversation_id,
        created_at=snapshot.created_at,
        request_status=proc_req.status,
        is_stale=is_stale,
        stale_reason=stale_reason,
        priority_focus=priority_focus,
        total_candidates_evaluated=len(evaluations),
        eligible_count=eligible_count,
        partially_eligible_count=partially_eligible_count,
        ineligible_count=ineligible_count,
        recommended_offer_id=snapshot.recommended_offer_id,
        recommended_offer=recommended_offer,
        candidate_evaluations=evaluations,
        ranking_rationale=snapshot.ranking_rationale or "",
        explanation_source=explanation_source,
        user_decision=snapshot.user_decision,
        decision_at=snapshot.decision_at,
        requirement_snapshot=req_snapshot,
    )


def get_latest_recommendation_for_request(
    db: Session,
    proc_req: ProcurementRequest,
) -> Optional[RecommendationSnapshotResponse]:
    """Return the most recent RecommendationSnapshotResponse for a ProcurementRequest, or None."""
    stmt = (
        select(RecommendationSnapshot)
        .where(RecommendationSnapshot.request_id == proc_req.id)
        .order_by(RecommendationSnapshot.created_at.desc())
    )
    snapshots = db.execute(stmt).scalars().all()
    if not snapshots:
        return None
    return serialize_recommendation_snapshot(snapshots[0], proc_req)
