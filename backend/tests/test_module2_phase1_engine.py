from decimal import Decimal
import pytest
from pydantic import ValidationError

from app.schemas.procurement import (
    FieldProvenance,
    LLMCandidateExtraction,
    RequestLifecycleStatus,
    RequirementManualUpdateRequest,
)
from app.services.requirement_engine import (
    apply_manual_updates_to_state,
    build_initial_state,
    confirm_requirement_state,
    merge_extraction_into_state,
)
from app.services.ollama_service import (
    OllamaMalformedOutputError,
    OllamaUnavailableError,
    extract_requirements_with_llm,
)

def test_complete_request_extraction_and_unit_price_separation():
    """Verify complete NL request sets max_unit_price, keeps total_budget None, and reaches PENDING_CONFIRMATION."""
    user_msg = "We need 50 office chairs under ₹8,000 each, delivered to Hyderabad within 7 days."
    candidate = LLMCandidateExtraction(
        item_name="office chairs",
        category="Office Furniture",
        quantity=50,
        max_unit_price=Decimal("8000.00"),
        total_budget=Decimal("400000.00"),  # Even if LLM tried to multiply 50 * 8000, guard strips it
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
    )
    state, status, reply = merge_extraction_into_state(None, candidate, user_msg)

    assert status == RequestLifecycleStatus.PENDING_CONFIRMATION.value
    assert state["item_name"] == "office chairs"
    assert state["quantity"] == 50
    assert Decimal(str(state["max_unit_price"])) == Decimal("8000.00")
    assert state["total_budget"] is None  # Strictly separated!
    assert state["delivery_location"] == "Hyderabad"
    assert state["delivery_deadline_days"] == 7
    assert state["is_complete_for_review"] is True
    assert state["missing_fields"] == []
    assert "Confirm Requirements" in reply

def test_total_budget_kept_separate_from_unit_price():
    """Verify total budget statement maps only to total_budget and never invents max_unit_price."""
    user_msg = "Need 100 ergonomic chairs delivered to Pune in 10 days with a total budget of ₹6,00,000."
    candidate = LLMCandidateExtraction(
        item_name="ergonomic chairs",
        quantity=100,
        max_unit_price=Decimal("6000.00"),  # Even if LLM tried to divide 600,000 / 100, guard strips it
        total_budget=Decimal("600000.00"),
        delivery_location="Pune",
        delivery_deadline_days=10,
    )
    state, status, _ = merge_extraction_into_state(None, candidate, user_msg)

    assert status == RequestLifecycleStatus.PENDING_CONFIRMATION.value
    assert Decimal(str(state["total_budget"])) == Decimal("600000.00")
    assert state["max_unit_price"] is None

def test_vague_words_do_not_invent_numbers():
    """Verify vague words like 'cheap' and 'urgently' reject LLM-hallucinated numeric values."""
    user_msg = "We need some cheap office chairs urgently in Hyderabad."
    # Simulate an LLM hallucinating numbers when none were in the text
    candidate = LLMCandidateExtraction(
        item_name="office chairs",
        quantity=20,
        max_unit_price=Decimal("3000.00"),
        delivery_location="Hyderabad",
        delivery_deadline_days=3,
    )
    state, status, reply = merge_extraction_into_state(None, candidate, user_msg)

    assert status == RequestLifecycleStatus.NEEDS_CLARIFICATION.value
    assert state["item_name"] == "office chairs"
    assert state["delivery_location"] == "Hyderabad"
    # Hallucinated numbers must be rejected and left None
    assert state["quantity"] is None
    assert state["max_unit_price"] is None
    assert state["delivery_deadline_days"] is None
    assert "quantity" in state["missing_fields"]
    assert "delivery_deadline_days" in state["missing_fields"]
    assert state["is_complete_for_review"] is False
    assert "Please clarify" in reply

def test_multi_turn_clarification_preserves_known_fields_and_applies_corrections():
    """Verify follow-up turns preserve prior fields and explicit corrections override previous values."""
    # Turn 1: Partial request
    msg1 = "We need 40 mesh office chairs under ₹7,500 each."
    cand1 = LLMCandidateExtraction(
        item_name="mesh office chairs",
        quantity=40,
        max_unit_price=Decimal("7500.00"),
    )
    state1, status1, _ = merge_extraction_into_state(None, cand1, msg1)
    assert status1 == RequestLifecycleStatus.NEEDS_CLARIFICATION.value
    assert state1["quantity"] == 40
    assert Decimal(str(state1["max_unit_price"])) == Decimal("7500.00")
    assert state1["delivery_location"] is None

    # Turn 2: Provide missing location and deadline (prior quantity & unit price must remain intact)
    msg2 = "Deliver to Hyderabad within 6 days."
    cand2 = LLMCandidateExtraction(
        delivery_location="Hyderabad",
        delivery_deadline_days=6,
    )
    state2, status2, _ = merge_extraction_into_state(state1, cand2, msg2)
    assert status2 == RequestLifecycleStatus.PENDING_CONFIRMATION.value
    assert state2["item_name"] == "mesh office chairs"
    assert state2["quantity"] == 40
    assert Decimal(str(state2["max_unit_price"])) == Decimal("7500.00")
    assert state2["delivery_location"] == "Hyderabad"
    assert state2["delivery_deadline_days"] == 6

    # Turn 3: Explicit correction of quantity and clearing unit price in favor of total budget
    msg3 = "Actually change quantity to 60 and remove unit price ceiling, our total budget is ₹4,20,000."
    cand3 = LLMCandidateExtraction(
        quantity=60,
        total_budget=Decimal("420000.00"),
        cleared_fields=["max_unit_price"],
    )
    state3, status3, _ = merge_extraction_into_state(state2, cand3, msg3)
    assert status3 == RequestLifecycleStatus.PENDING_CONFIRMATION.value
    assert state3["quantity"] == 60
    assert state3["max_unit_price"] is None
    assert Decimal(str(state3["total_budget"])) == Decimal("420000.00")
    assert state3["delivery_location"] == "Hyderabad"

def test_manual_update_and_explicit_confirmation_boundary():
    """Verify manual edits update provenance to USER_CONFIRMED and confirmation enforces completeness."""
    initial = build_initial_state()
    with pytest.raises(ValueError, match="cannot be confirmed"):
        confirm_requirement_state(initial)

    manual_req = RequirementManualUpdateRequest(
        item_name="Ergonomic High-Back Mesh Office Chair",
        category="Office Furniture",
        quantity=50,
        max_unit_price=Decimal("8000.00"),
        total_budget=None,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
        priority_focus="price",
        specifications={"lumbar_support": True},
    )
    updated_state, status = apply_manual_updates_to_state(initial, manual_req)
    assert status == RequestLifecycleStatus.PENDING_CONFIRMATION.value
    assert updated_state["field_provenance"]["quantity"] == FieldProvenance.USER_CONFIRMED.value
    assert updated_state["confirmed_at"] is None

    confirmed_state, conf_status = confirm_requirement_state(updated_state)
    assert conf_status == RequestLifecycleStatus.CONFIRMED.value
    assert confirmed_state["confirmed_at"] is not None

def test_ollama_malformed_json_raises_safe_error(monkeypatch):
    """Verify malformed non-JSON model output is caught and raises OllamaMalformedOutputError."""
    import httpx

    class FakeResponse:
        def raise_for_status(self):
            pass
        def json(self):
            return {"message": {"content": "NOT_VALID_JSON_AT_ALL {"}}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeClient)
    with pytest.raises(OllamaMalformedOutputError):
        extract_requirements_with_llm("Need 50 chairs")


def test_test4_vague_initial_then_partial_followup_merges_and_ignores_false_cleared_fields():
    """
    Regression test for Manual Test 4:
    1. Turn 1: 'We are looking to buy cheap ergonomic office chairs urgently for our new office.'
       - Identifies product 'ergonomic office chairs' without inventing numbers or location.
    2. Turn 2: 'We need 15 chairs delivered to Mumbai within 6 days.'
       - Even if 1.5b model outputs shorthand item_name='chairs' and bogus cleared_fields=['category', 'quantity', 'delivery_location', 'delivery_deadline_days'],
         the engine merges quantity=15, delivery_location='Mumbai', delivery_deadline_days=6,
         preserves item_name='ergonomic office chairs' and category='office furniture',
         and asks ONLY for the remaining missing price/budget constraint.
    """
    msg1 = "We are looking to buy cheap ergonomic office chairs urgently for our new office."
    cand1 = LLMCandidateExtraction(
        item_name="ergonomic office chairs",
        category="office furniture",
        quantity=None,
        max_unit_price=Decimal("500.00"),  # Hallucinated from 'cheap' -> must be rejected
        delivery_location=None,
        delivery_deadline_days=None,
        priority_focus="price",
        cleared_fields=["priority_focus"],
    )
    state1, status1, reply1 = merge_extraction_into_state(None, cand1, msg1)

    assert status1 == RequestLifecycleStatus.NEEDS_CLARIFICATION.value
    assert state1["item_name"] == "ergonomic office chairs"
    assert state1["category"] == "office furniture"
    assert state1["quantity"] is None
    assert state1["max_unit_price"] is None
    assert state1["total_budget"] is None
    assert state1["delivery_location"] is None
    assert state1["delivery_deadline_days"] is None
    assert set(state1["missing_fields"]) == {
        "quantity",
        "delivery_location",
        "delivery_deadline_days",
        "price_constraint",
    }

    # Turn 2: User supplies quantity=15, location=Mumbai, deadline=6 days (price still missing)
    msg2 = "We need 15 chairs delivered to mumbai within 6 days."
    cand2 = LLMCandidateExtraction(
        item_name="chairs",  # Shorthand noun in follow-up
        category="office furniture",
        quantity=15,
        max_unit_price=None,
        total_budget=None,
        delivery_location="mumbai",
        delivery_deadline_days=6,
        priority_focus="price",
        # Reproduce exact qwen2.5:1.5b false cleared_fields behavior observed in Test 4
        cleared_fields=["category", "quantity", "delivery_location", "delivery_deadline_days"],
    )
    state2, status2, reply2 = merge_extraction_into_state(state1, cand2, msg2)

    assert status2 == RequestLifecycleStatus.NEEDS_CLARIFICATION.value
    # Specific product name and category preserved
    assert state2["item_name"] == "ergonomic office chairs"
    assert state2["category"] == "office furniture"
    assert state2["priority_focus"] == "price"
    # Newly supplied follow-up fields merged and normalized
    assert state2["quantity"] == 15
    assert state2["delivery_location"] == "Mumbai"
    assert state2["delivery_deadline_days"] == 6
    # Only price_constraint remains missing
    assert state2["missing_fields"] == ["price_constraint"]
    assert len(state2["clarification_questions"]) == 1
    assert "unit price" in state2["clarification_questions"][0].lower()
    # Must not repeat already-answered questions
    assert "how many units" not in reply2.lower()
    assert "which city" not in reply2.lower()
    assert "within how many days" not in reply2.lower()
    assert "maximum delivery timeline" not in reply2.lower()
    assert "Quantity: 15 units" in reply2
    assert "Location: Mumbai" in reply2
    assert "Timeline: 6 days" in reply2


def test_manual_update_preserves_omitted_fields_and_applies_explicit_changes():
    """
    Regression test: saving the 8-field manual review form (which omits brand_preference,
    minimum_supplier_rating, specifications, and supplier_preferences) must preserve those
    previously captured values, while still applying explicit updates and explicit null clears.
    """
    msg = (
        "Need 50 WorkPro mesh chairs with lumbar support, min rating 4.5, "
        "preferred ISO certified vendor, delivered to Hyderabad in 7 days under ₹8,000 each."
    )
    cand = LLMCandidateExtraction(
        item_name="Ergonomic High-Back Mesh Office Chair",
        category="Office Furniture",
        quantity=50,
        max_unit_price=Decimal("8000.00"),
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
        brand_preference="WorkPro",
        minimum_supplier_rating=Decimal("4.50"),
        specifications={"material": "Breathable Mesh", "lumbar_support": True},
        supplier_preferences="ISO certified vendor",
    )
    initial_state, _, _ = merge_extraction_into_state(None, cand, msg)

    # Partial update matching the frontend manual edit form (omits the 4 extended fields)
    partial_edit = RequirementManualUpdateRequest(
        item_name="Ergonomic High-Back Mesh Office Chair",
        category="Office Furniture",
        quantity=40,
        max_unit_price=Decimal("7500.00"),
        total_budget=None,
        delivery_location="Hyderabad",
        delivery_deadline_days=5,
        priority_focus="price",
    )
    after_partial, status_after_partial = apply_manual_updates_to_state(initial_state, partial_edit)

    assert status_after_partial == RequestLifecycleStatus.PENDING_CONFIRMATION.value
    assert after_partial["quantity"] == 40
    assert Decimal(str(after_partial["max_unit_price"])) == Decimal("7500.00")
    assert after_partial["total_budget"] is None
    # Omitted fields and their provenance must be preserved
    assert after_partial["brand_preference"] == "WorkPro"
    assert Decimal(str(after_partial["minimum_supplier_rating"])) == Decimal("4.50")
    assert after_partial["specifications"] == {"material": "Breathable Mesh", "lumbar_support": True}
    assert after_partial["supplier_preferences"] == "ISO certified vendor"
    assert after_partial["field_provenance"]["brand_preference"] == FieldProvenance.EXPLICIT.value

    # Explicit update/clear of those fields still works when provided
    explicit_edit = RequirementManualUpdateRequest(
        brand_preference=None,
        minimum_supplier_rating=Decimal("4.80"),
        specifications={},
        supplier_preferences="Local Hyderabad supplier",
    )
    after_explicit, _ = apply_manual_updates_to_state(after_partial, explicit_edit)
    assert after_explicit["brand_preference"] is None
    assert after_explicit["field_provenance"]["brand_preference"] == FieldProvenance.MISSING.value
    assert Decimal(str(after_explicit["minimum_supplier_rating"])) == Decimal("4.80")
    assert after_explicit["specifications"] == {}
    assert after_explicit["supplier_preferences"] == "Local Hyderabad supplier"
    # Fields omitted in the second update remain intact as well
    assert after_explicit["quantity"] == 40


