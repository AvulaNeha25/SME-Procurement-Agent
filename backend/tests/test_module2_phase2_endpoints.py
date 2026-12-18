from decimal import Decimal
import pytest
from fastapi.testclient import TestClient

from app.schemas.procurement import LLMCandidateExtraction, OllamaStatusResponse
from app.services import ollama_service
from app.api.v1 import conversations as conv_router

def test_create_conversation_complete_request_and_reopen_persistence(client: TestClient, monkeypatch):
    """Verify creating a conversation with a complete NL prompt persists transcript & state and can be reopened."""
    def fake_extract(user_message: str, current_state=None):
        return LLMCandidateExtraction(
            item_name="Ergonomic Mesh Office Chair",
            category="Office Furniture",
            quantity=50,
            max_unit_price=Decimal("8000.00"),
            total_budget=None,
            delivery_location="Hyderabad",
            delivery_deadline_days=7,
            specifications={"material": "mesh"},
            priority_focus="price",
        )

    monkeypatch.setattr(conv_router, "extract_requirements_with_llm", fake_extract)

    res = client.post(
        "/api/v1/conversations",
        json={
            "initial_message": "We need 50 ergonomic mesh office chairs under ₹8,000 each, delivered to Hyderabad within 7 days."
        },
    )
    assert res.status_code == 201
    data = res.json()
    conv_id = data["id"]

    assert len(data["messages"]) == 2
    assert data["messages"][0]["role"] == "user"
    assert data["messages"][1]["role"] == "assistant"
    assert data["procurement_request"]["status"] == "PENDING_CONFIRMATION"
    s_data = data["procurement_request"]["structured_data"]
    assert s_data["item_name"] == "Ergonomic Mesh Office Chair"
    assert s_data["quantity"] == 50
    assert Decimal(str(s_data["max_unit_price"])) == Decimal("8000.00")
    assert s_data["total_budget"] is None
    assert s_data["delivery_location"] == "Hyderabad"
    assert s_data["delivery_deadline_days"] == 7
    assert s_data["is_complete_for_review"] is True

    # Reopen via GET /api/v1/conversations/{id}
    reopen_res = client.get(f"/api/v1/conversations/{conv_id}")
    assert reopen_res.status_code == 200
    reopened = reopen_res.json()
    assert reopened["id"] == conv_id
    assert len(reopened["messages"]) == 2
    assert reopened["procurement_request"]["structured_data"]["quantity"] == 50

def test_clarification_multi_turn_and_explicit_confirmation(client: TestClient, monkeypatch):
    """Verify incomplete request asks clarification, follow-up completes state, and confirmation enforces boundaries."""
    turn_counter = {"n": 0}

    def fake_extract(user_message: str, current_state=None):
        turn_counter["n"] += 1
        if turn_counter["n"] == 1:
            return LLMCandidateExtraction(
                item_name="office chairs",
                quantity=40,
            )
        return LLMCandidateExtraction(
            delivery_location="Hyderabad",
            delivery_deadline_days=5,
            max_unit_price=Decimal("7000.00"),
        )

    monkeypatch.setattr(conv_router, "extract_requirements_with_llm", fake_extract)

    # Turn 1: Incomplete request (missing location, deadline, price/budget)
    res1 = client.post(
        "/api/v1/conversations",
        json={"initial_message": "We need 40 office chairs."},
    )
    assert res1.status_code == 201
    conv_id = res1.json()["id"]
    assert res1.json()["procurement_request"]["status"] == "NEEDS_CLARIFICATION"

    # Attempting to confirm while incomplete must fail with HTTP 400
    bad_confirm = client.post(f"/api/v1/conversations/{conv_id}/confirm")
    assert bad_confirm.status_code == 400
    assert "cannot be confirmed" in bad_confirm.json()["detail"]

    # Turn 2: Send clarification follow-up
    res2 = client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={"content": "Deliver to Hyderabad within 5 days, under ₹7,000 each."},
    )
    assert res2.status_code == 200
    body2 = res2.json()
    assert len(body2["messages"]) == 4  # 2 user + 2 assistant
    assert body2["procurement_request"]["status"] == "PENDING_CONFIRMATION"
    s2 = body2["procurement_request"]["structured_data"]
    assert s2["item_name"] == "office chairs"  # Preserved from Turn 1
    assert s2["quantity"] == 40               # Preserved from Turn 1
    assert s2["delivery_location"] == "Hyderabad"
    assert s2["delivery_deadline_days"] == 5
    assert Decimal(str(s2["max_unit_price"])) == Decimal("7000.00")

    # Confirm requirements explicitly
    conf_res = client.post(f"/api/v1/conversations/{conv_id}/confirm")
    assert conf_res.status_code == 200
    conf_body = conf_res.json()
    assert conf_body["procurement_request"]["status"] == "CONFIRMED"
    assert conf_body["procurement_request"]["structured_data"]["confirmed_at"] is not None

def test_ollama_unavailable_retains_user_message_and_allows_manual_editing(client: TestClient, monkeypatch):
    """Safeguard 5: When Ollama is down, user message is persisted, error is shown, and manual form editing works."""
    def failing_extract(user_message: str, current_state=None):
        raise ollama_service.OllamaUnavailableError("Local Ollama service is currently unavailable.")

    monkeypatch.setattr(conv_router, "extract_requirements_with_llm", failing_extract)

    res = client.post(
        "/api/v1/conversations",
        json={"initial_message": "We need 50 office chairs under ₹8,000 each to Hyderabad in 7 days."},
    )
    assert res.status_code == 201
    body = res.json()
    conv_id = body["id"]

    # User message was saved and fallback assistant message was appended
    assert len(body["messages"]) == 2
    assert body["messages"][0]["role"] == "user"
    assert "We need 50 office chairs" in body["messages"][0]["content"]
    assert "saved, but the local AI extraction service could not process it" in body["messages"][1]["content"]
    assert body["procurement_request"]["structured_data"]["last_llm_error"] is not None

    # User can manually fill/edit requirements via PUT /requirements
    edit_res = client.put(
        f"/api/v1/conversations/{conv_id}/requirements",
        json={
            "item_name": "Ergonomic High-Back Mesh Office Chair",
            "category": "Office Furniture",
            "quantity": 50,
            "max_unit_price": "8000.00",
            "total_budget": None,
            "currency": "INR",
            "delivery_location": "Hyderabad",
            "delivery_deadline_days": 7,
            "specifications": {"lumbar": "adjustable"},
            "priority_focus": "balanced",
        },
    )
    assert edit_res.status_code == 200
    edited = edit_res.json()
    assert edited["procurement_request"]["status"] == "PENDING_CONFIRMATION"
    assert edited["procurement_request"]["structured_data"]["last_llm_error"] is None
    assert edited["procurement_request"]["structured_data"]["quantity"] == 50

    # And then confirm
    conf_res = client.post(f"/api/v1/conversations/{conv_id}/confirm")
    assert conf_res.status_code == 200
    assert conf_res.json()["procurement_request"]["status"] == "CONFIRMED"

def test_conversation_isolation_between_separate_requests(client: TestClient, monkeypatch):
    """Verify two separate conversations maintain strictly isolated messages and requirement states."""
    def fake_extract(user_message: str, current_state=None):
        if "chairs" in user_message.lower():
            return LLMCandidateExtraction(item_name="Office Chairs", quantity=50, delivery_location="Hyderabad")
        return LLMCandidateExtraction(item_name="Standing Desks", quantity=15, delivery_location="Bengaluru")

    monkeypatch.setattr(conv_router, "extract_requirements_with_llm", fake_extract)

    c1 = client.post("/api/v1/conversations", json={"initial_message": "Need 50 office chairs in Hyderabad"}).json()
    c2 = client.post("/api/v1/conversations", json={"initial_message": "Need 15 standing desks in Bengaluru"}).json()

    assert c1["id"] != c2["id"]

    # Fetch c1 again and verify c2 did not overwrite or pollute c1
    c1_reloaded = client.get(f"/api/v1/conversations/{c1['id']}").json()
    c2_reloaded = client.get(f"/api/v1/conversations/{c2['id']}").json()

    assert c1_reloaded["procurement_request"]["structured_data"]["item_name"] == "Office Chairs"
    assert c1_reloaded["procurement_request"]["structured_data"]["quantity"] == 50
    assert c2_reloaded["procurement_request"]["structured_data"]["item_name"] == "Standing Desks"
    assert c2_reloaded["procurement_request"]["structured_data"]["quantity"] == 15

    list_res = client.get("/api/v1/conversations")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 2

def test_ollama_status_endpoint(client: TestClient, monkeypatch):
    """Verify GET /api/v1/ollama/status returns structured status."""
    monkeypatch.setattr(
        conv_router,
        "check_ollama_status",
        lambda: OllamaStatusResponse(
            available=True,
            base_url="http://127.0.0.1:11434",
            configured_model="qwen2.5:1.5b",
            model_present=True,
            error=None,
        ),
    )
    res = client.get("/api/v1/ollama/status")
    assert res.status_code == 200
    assert res.json()["available"] is True
    assert res.json()["model_present"] is True


def test_test4_multi_turn_clarification_and_cross_session_switching_isolation(
    client: TestClient, monkeypatch
):
    """
    End-to-end API regression test for Test 4:
    - Session A has 25 chairs, Pune, 7 days, ₹7,900 unit price.
    - Session B starts with vague prompt ('cheap ergonomic office chairs urgently'),
      followed by 'We need 15 chairs delivered to Mumbai within 6 days.'
    - Verifies Session B merges quantity=15, location=Mumbai, deadline=6 days, preserves product,
      only asks for remaining price_constraint, and switching between Session A and Session B
      never leaks or mixes requirements or messages.
    """
    def fake_extract(user_message: str, current_state=None):
        lower = user_message.lower()
        if "25 ergonomic office chairs" in lower:
            return LLMCandidateExtraction(
                item_name="Ergonomic Office Chair",
                category="Office Furniture",
                quantity=25,
                max_unit_price=Decimal("8000.00"),
                delivery_location="Pune",
                delivery_deadline_days=7,
                priority_focus="price",
            )
        if "cheap ergonomic office chairs urgently" in lower:
            return LLMCandidateExtraction(
                item_name="ergonomic office chairs",
                category="office furniture",
                quantity=None,
                max_unit_price=Decimal("500.00"),  # Hallucinated from 'cheap'
                delivery_location=None,
                delivery_deadline_days=None,
                priority_focus="price",
                cleared_fields=["priority_focus"],
            )
        if "15 chairs delivered to mumbai within 6 days" in lower:
            return LLMCandidateExtraction(
                item_name="chairs",
                category="office furniture",
                quantity=15,
                delivery_location="mumbai",
                delivery_deadline_days=6,
                priority_focus="price",
                cleared_fields=["category", "quantity", "delivery_location", "delivery_deadline_days"],
            )
        return LLMCandidateExtraction()

    monkeypatch.setattr(conv_router, "extract_requirements_with_llm", fake_extract)

    # 1. Create Session A (Pune, 25 chairs, ₹8,000 -> edited to ₹7,900)
    res_a = client.post(
        "/api/v1/conversations",
        json={
            "initial_message": "Need 25 ergonomic office chairs in Pune within 7 days under ₹8,000 per chair, prioritizing lowest price."
        },
    )
    assert res_a.status_code == 201
    conv_a_id = res_a.json()["id"]

    edit_a = client.put(
        f"/api/v1/conversations/{conv_a_id}/requirements",
        json={
            "item_name": "Ergonomic Office Chair",
            "category": "Office Furniture",
            "quantity": 25,
            "max_unit_price": "7900.00",
            "total_budget": None,
            "currency": "INR",
            "delivery_location": "Pune",
            "delivery_deadline_days": 7,
            "priority_focus": "price",
        },
    )
    assert edit_a.status_code == 200

    # 2. Create Session B and send Turn 1 (vague request)
    res_b_create = client.post(
        "/api/v1/conversations",
        json={"title": "New Procurement Conversation", "initial_message": None},
    )
    assert res_b_create.status_code == 201
    conv_b_id = res_b_create.json()["id"]
    assert conv_b_id != conv_a_id

    turn1_b = client.post(
        f"/api/v1/conversations/{conv_b_id}/messages",
        json={"content": "We are looking to buy cheap ergonomic office chairs urgently for our new office."},
    )
    assert turn1_b.status_code == 200
    b1_data = turn1_b.json()
    assert b1_data["id"] == conv_b_id
    assert b1_data["procurement_request"]["conversation_id"] == conv_b_id
    s_b1 = b1_data["procurement_request"]["structured_data"]
    assert s_b1["item_name"] == "ergonomic office chairs"
    assert s_b1["quantity"] is None
    assert s_b1["delivery_location"] is None
    assert s_b1["delivery_deadline_days"] is None
    assert s_b1["max_unit_price"] is None

    # 3. Send Turn 2 in Session B ("We need 15 chairs delivered to Mumbai within 6 days.")
    turn2_b = client.post(
        f"/api/v1/conversations/{conv_b_id}/messages",
        json={"content": "We need 15 chairs delivered to Mumbai within 6 days."},
    )
    assert turn2_b.status_code == 200
    b2_data = turn2_b.json()
    assert b2_data["id"] == conv_b_id
    assert b2_data["procurement_request"]["conversation_id"] == conv_b_id
    s_b2 = b2_data["procurement_request"]["structured_data"]

    # Verify merge & preservation in Session B
    assert s_b2["item_name"] == "ergonomic office chairs"
    assert s_b2["category"] == "office furniture"
    assert s_b2["quantity"] == 15
    assert s_b2["delivery_location"] == "Mumbai"
    assert s_b2["delivery_deadline_days"] == 6
    assert s_b2["missing_fields"] == ["price_constraint"]

    last_assistant_msg = b2_data["messages"][-1]["content"]
    assert "Quantity: 15 units" in last_assistant_msg
    assert "Location: Mumbai" in last_assistant_msg
    assert "Timeline: 6 days" in last_assistant_msg
    assert "how many units" not in last_assistant_msg.lower()
    assert "which city" not in last_assistant_msg.lower()

    # 4. Verify switching between Session A and Session B returns strictly isolated data
    fetch_a = client.get(f"/api/v1/conversations/{conv_a_id}").json()
    fetch_b = client.get(f"/api/v1/conversations/{conv_b_id}").json()

    assert fetch_a["id"] == conv_a_id
    assert fetch_a["procurement_request"]["conversation_id"] == conv_a_id
    assert fetch_a["procurement_request"]["structured_data"]["quantity"] == 25
    assert fetch_a["procurement_request"]["structured_data"]["delivery_location"] == "Pune"
    assert Decimal(str(fetch_a["procurement_request"]["structured_data"]["max_unit_price"])) == Decimal("7900.00")

    assert fetch_b["id"] == conv_b_id
    assert fetch_b["procurement_request"]["conversation_id"] == conv_b_id
    assert fetch_b["procurement_request"]["structured_data"]["quantity"] == 15
    assert fetch_b["procurement_request"]["structured_data"]["delivery_location"] == "Mumbai"
    assert fetch_b["procurement_request"]["structured_data"]["delivery_deadline_days"] == 6
    assert fetch_b["procurement_request"]["structured_data"]["max_unit_price"] is None


def test_put_requirements_preserves_omitted_extended_fields(client: TestClient, monkeypatch):
    """
    End-to-end API regression test for the manual-edit data-loss fix:
    PUT /api/v1/conversations/{id}/requirements with the frontend form's 8-field payload
    must preserve existing brand_preference, minimum_supplier_rating, specifications, and
    supplier_preferences while updating the submitted fields.
    """
    def fake_extract(user_message: str, current_state=None):
        return LLMCandidateExtraction(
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

    monkeypatch.setattr(conv_router, "extract_requirements_with_llm", fake_extract)

    create_res = client.post(
        "/api/v1/conversations",
        json={
            "initial_message": (
                "Need 50 WorkPro chairs with lumbar support, min rating 4.5, "
                "ISO certified vendor, Hyderabad within 7 days under ₹8,000 each."
            )
        },
    )
    assert create_res.status_code == 201
    conv_id = create_res.json()["id"]

    # Frontend-style 8-field PUT payload (omitting extended fields)
    put_res = client.put(
        f"/api/v1/conversations/{conv_id}/requirements",
        json={
            "item_name": "Ergonomic High-Back Mesh Office Chair",
            "category": "Office Furniture",
            "quantity": 35,
            "max_unit_price": 7800,
            "total_budget": None,
            "delivery_deadline_days": 5,
            "delivery_location": "Hyderabad",
            "priority_focus": "price",
        },
    )
    assert put_res.status_code == 200
    s_data = put_res.json()["procurement_request"]["structured_data"]
    assert s_data["quantity"] == 35
    assert Decimal(str(s_data["max_unit_price"])) == Decimal("7800.00")
    assert s_data["delivery_deadline_days"] == 5
    assert s_data["brand_preference"] == "WorkPro"
    assert Decimal(str(s_data["minimum_supplier_rating"])) == Decimal("4.50")
    assert s_data["specifications"] == {"material": "Breathable Mesh", "lumbar_support": True}
    assert s_data["supplier_preferences"] == "ISO certified vendor"


