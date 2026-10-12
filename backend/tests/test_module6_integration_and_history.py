from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Conversation,
    DemoUser,
    Message,
    OrderStatusHistory,
    Payment,
    ProcurementRequest,
    PurchaseOrder,
    RecommendationSnapshot,
)
from app.scripts.seed_sample_data import SUPPLIERS_DATA, seed_data


def _setup_confirmed_po_conversation(
    client: TestClient,
    *,
    title: str = "Module 6 Integration Session",
    item_name: str = "Ergonomic Office Chair",
    category: str | None = "Office Furniture",
    quantity: int = 50,
    max_unit_price: float | None = 8000.0,
    delivery_location: str = "Hyderabad",
    delivery_deadline_days: int = 7,
    priority_focus: str = "balanced",
    selected_offer_id: str | None = None,
) -> tuple[str, dict, dict]:
    """
    Create conversation, set & confirm requirements, evaluate suppliers, approve into DRAFT,
    place into PLACED, and simulate payment SUCCESS into CONFIRMED.
    """
    res_create = client.post("/api/v1/conversations", json={"title": title})
    assert res_create.status_code == 201
    conv_id = res_create.json()["id"]

    req_payload = {
        "item_name": item_name,
        "category": category,
        "quantity": quantity,
        "max_unit_price": max_unit_price,
        "total_budget": None,
        "currency": "INR",
        "delivery_location": delivery_location,
        "delivery_deadline_days": delivery_deadline_days,
        "priority_focus": priority_focus,
        "brand_preference": None,
        "minimum_supplier_rating": None,
        "specifications": {},
        "supplier_preferences": None,
    }
    res_put = client.put(f"/api/v1/conversations/{conv_id}/requirements", json=req_payload)
    assert res_put.status_code == 200

    res_conf = client.post(f"/api/v1/conversations/{conv_id}/confirm")
    assert res_conf.status_code == 200

    res_eval = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    assert res_eval.status_code == 200
    snapshot = res_eval.json()
    snapshot_id = snapshot["id"]

    res_approve = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={
            "decision": "APPROVED",
            "selected_offer_id": selected_offer_id,
            "notes": "Approved for Module 6 tracking verification.",
        },
    )
    assert res_approve.status_code == 200
    po_draft = res_approve.json()["latest_purchase_order"]
    po_id = po_draft["id"]

    res_place = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={
            "confirm_order_placement": True,
            "placement_notes": "Confirmed placement for tracking test.",
        },
    )
    assert res_place.status_code == 200
    assert res_place.json()["status"] == "PLACED"

    res_pay = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={
            "simulated_outcome": "SUCCESS",
            "payment_method": "Simulated NEFT / Corporate Bank Transfer",
        },
    )
    assert res_pay.status_code == 200
    po_confirmed = res_pay.json()
    assert po_confirmed["status"] == "CONFIRMED"

    return conv_id, snapshot, po_confirmed


def test_sequential_simulated_tracking_progression_confirmed_to_shipped_to_delivered(
    client: TestClient, db_session: Session
):
    """
    M6-T01: Verifies sequential tracking transitions CONFIRMED -> SHIPPED -> DELIVERED,
    updating PurchaseOrder.status, snapshot_data timestamps (shipped_at, delivered_at,
    tracking_notes), OrderStatusHistory entries, and conversation system messages.
    """
    seed_data(db_session)
    conv_id, _, po_confirmed = _setup_confirmed_po_conversation(client)
    po_id = po_confirmed["id"]

    # Step 1: Advance CONFIRMED -> SHIPPED
    res_ship = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={
            "target_status": "SHIPPED",
            "tracking_notes": "Dispatched from Hyderabad warehouse via simulated freight.",
        },
    )
    assert res_ship.status_code == 200
    po_shipped = res_ship.json()
    assert po_shipped["status"] == "SHIPPED"
    assert po_shipped["snapshot_data"]["shipped_at"] is not None
    assert po_shipped["snapshot_data"].get("delivered_at") is None
    assert (
        po_shipped["snapshot_data"]["tracking_notes"]
        == "Dispatched from Hyderabad warehouse via simulated freight."
    )

    hist_shipped = po_shipped["status_history"]
    assert [h["status"] for h in hist_shipped] == ["DRAFT", "PLACED", "CONFIRMED", "SHIPPED"]
    assert "CONFIRMED -> SHIPPED" in hist_shipped[-1]["transition_reason"]

    # Step 2: Advance SHIPPED -> DELIVERED
    res_deliv = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={
            "target_status": "DELIVERED",
            "tracking_notes": "Received and verified 50 chairs at buyer office.",
        },
    )
    assert res_deliv.status_code == 200
    po_delivered = res_deliv.json()
    assert po_delivered["status"] == "DELIVERED"
    assert po_delivered["snapshot_data"]["shipped_at"] is not None
    assert po_delivered["snapshot_data"]["delivered_at"] is not None
    assert (
        po_delivered["snapshot_data"]["tracking_notes"]
        == "Received and verified 50 chairs at buyer office."
    )

    hist_delivered = po_delivered["status_history"]
    assert [h["status"] for h in hist_delivered] == [
        "DRAFT",
        "PLACED",
        "CONFIRMED",
        "SHIPPED",
        "DELIVERED",
    ]
    assert "SHIPPED -> DELIVERED" in hist_delivered[-1]["transition_reason"]

    # Verify audit messages appended in conversation transcript
    res_conv = client.get(f"/api/v1/conversations/{conv_id}")
    assert res_conv.status_code == 200
    messages = res_conv.json()["messages"]
    tracking_msgs = [
        m for m in messages if "[SIMULATED ORDER TRACKING — PROTOTYPE ONLY]" in m["content"]
    ]
    assert len(tracking_msgs) == 2


def test_tracking_rejected_before_payment_confirmation(
    client: TestClient, db_session: Session
):
    """
    M6-T02: Verifies advancing tracking from DRAFT, PLACED, or PAYMENT_FAILED is rejected
    with HTTP 409 Conflict.
    """
    seed_data(db_session)
    res_create = client.post("/api/v1/conversations", json={"title": "Pre-Confirm Guard Test"})
    conv_id = res_create.json()["id"]

    client.put(
        f"/api/v1/conversations/{conv_id}/requirements",
        json={
            "item_name": "Ergonomic Office Chair",
            "category": "Office Furniture",
            "quantity": 50,
            "max_unit_price": 8000.0,
            "currency": "INR",
            "delivery_location": "Hyderabad",
            "delivery_deadline_days": 7,
            "priority_focus": "balanced",
        },
    )
    client.post(f"/api/v1/conversations/{conv_id}/confirm")
    snap = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()

    po_draft = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snap['id']}/decision",
        json={"decision": "APPROVED"},
    ).json()["latest_purchase_order"]
    po_id = po_draft["id"]

    # 1. Attempt from DRAFT -> 409
    res_from_draft = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_from_draft.status_code == 409
    assert "DRAFT" in res_from_draft.json()["detail"]

    # 2. Place order -> PLACED, then attempt tracking -> 409
    client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={"confirm_order_placement": True},
    )
    res_from_placed = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_from_placed.status_code == 409
    assert "PLACED" in res_from_placed.json()["detail"]

    # 3. Fail payment -> PAYMENT_FAILED, then attempt tracking -> 409
    client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={"simulated_outcome": "FAILED", "payment_method": "Simulated NEFT"},
    )
    res_from_failed = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_from_failed.status_code == 409
    assert "PAYMENT_FAILED" in res_from_failed.json()["detail"]


def test_tracking_rejects_skipping_confirmed_directly_to_delivered(
    client: TestClient, db_session: Session
):
    """
    M6-T03: Verifies jumping directly from CONFIRMED to DELIVERED is rejected with HTTP 409 Conflict.
    """
    seed_data(db_session)
    conv_id, _, po_confirmed = _setup_confirmed_po_conversation(client)
    po_id = po_confirmed["id"]

    res_skip = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "DELIVERED"},
    )
    assert res_skip.status_code == 409
    assert "SHIPPED" in res_skip.json()["detail"]


def test_tracking_rejects_duplicate_and_terminal_transitions(
    client: TestClient, db_session: Session
):
    """
    M6-T04: Verifies repeating SHIPPED -> SHIPPED or advancing beyond terminal DELIVERED
    is rejected with HTTP 409 Conflict.
    """
    seed_data(db_session)
    conv_id, _, po_confirmed = _setup_confirmed_po_conversation(client)
    po_id = po_confirmed["id"]

    # Transition to SHIPPED
    res_ship = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_ship.status_code == 200

    # Repeat SHIPPED -> SHIPPED -> 409
    res_dup_ship = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_dup_ship.status_code == 409
    assert "already in 'SHIPPED' status" in res_dup_ship.json()["detail"]

    # Transition to DELIVERED
    res_deliv = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "DELIVERED"},
    )
    assert res_deliv.status_code == 200

    # Attempt DELIVERED -> DELIVERED or DELIVERED -> SHIPPED -> 409
    for target in ("DELIVERED", "SHIPPED"):
        res_term = client.post(
            f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
            json={"target_status": target},
        )
        assert res_term.status_code == 409
        assert "terminal status 'DELIVERED'" in res_term.json()["detail"]


def test_procurement_history_endpoint_returns_accurate_summaries(
    client: TestClient, db_session: Session
):
    """
    M6-T05: Verifies GET /api/v1/conversations/procurement-history returns chronological
    summaries across conversations with delivered POs and conversations without POs.
    """
    seed_data(db_session)

    # Conversation 1: In-progress draft without PO
    res_draft = client.post("/api/v1/conversations", json={"title": "Draft Chair Inquiry"})
    draft_conv_id = res_draft.json()["id"]

    # Conversation 2: Full lifecycle through DELIVERED
    conv_id, _, po_confirmed = _setup_confirmed_po_conversation(
        client, title="Completed Hyderabad Order"
    )
    po_id = po_confirmed["id"]
    client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "DELIVERED"},
    )

    res_hist = client.get("/api/v1/conversations/procurement-history")
    assert res_hist.status_code == 200
    body = res_hist.json()

    assert body["total_conversations"] == 2
    assert body["total_purchase_orders"] == 1
    assert len(body["entries"]) == 2

    # Most recently updated conversation is Completed Hyderabad Order
    entry_po = next(e for e in body["entries"] if e["conversation_id"] == conv_id)
    assert entry_po["conversation_title"] == "Completed Hyderabad Order"
    assert entry_po["request_status"] == "CONFIRMED"
    assert entry_po["item_name"] == "Ergonomic Office Chair"
    assert entry_po["quantity"] == 50
    assert entry_po["delivery_location"] == "Hyderabad"
    assert entry_po["recommendation_decision"] == "APPROVED"
    assert entry_po["po_number"] == po_confirmed["po_number"]
    assert entry_po["po_status"] == "DELIVERED"
    assert entry_po["supplier_name"] == "Apex Office Solutions (Sample)"
    assert Decimal(str(entry_po["total_amount"])) == Decimal("325000.00")
    assert entry_po["latest_payment_status"] == "SUCCESS"
    assert entry_po["latest_payment_reference"].startswith("SIM-")
    assert entry_po["payment_attempts_count"] == 1
    assert entry_po["status_history_count"] == 5
    assert entry_po["status_timeline_summary"] == [
        "DRAFT",
        "PLACED",
        "CONFIRMED",
        "SHIPPED",
        "DELIVERED",
    ]
    assert entry_po["approved_at"] is not None
    assert entry_po["placed_at"] is not None
    assert entry_po["confirmed_at"] is not None
    assert entry_po["shipped_at"] is not None
    assert entry_po["delivered_at"] is not None

    entry_draft = next(e for e in body["entries"] if e["conversation_id"] == draft_conv_id)
    assert entry_draft["po_number"] is None
    assert entry_draft["po_status"] is None
    assert entry_draft["request_status"] == "DRAFT"


def test_conversation_list_enrichment_with_po_badges(
    client: TestClient, db_session: Session
):
    """
    M6-T06: Verifies GET /api/v1/conversations includes has_purchase_order,
    latest_po_number, and latest_po_status for sidebar badges.
    """
    seed_data(db_session)
    conv_id, _, po_confirmed = _setup_confirmed_po_conversation(
        client, title="Sidebar Badge Verification"
    )
    po_id = po_confirmed["id"]
    client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )

    res_list = client.get("/api/v1/conversations")
    assert res_list.status_code == 200
    items = res_list.json()
    target = next(c for c in items if c["id"] == conv_id)
    assert target["has_purchase_order"] is True
    assert target["latest_po_number"] == po_confirmed["po_number"]
    assert target["latest_po_status"] == "SHIPPED"
    assert target["latest_request_status"] == "CONFIRMED"
    assert target["item_summary"] == "50 x Ergonomic Office Chair"


def test_conversation_reopening_restores_full_context_without_duplicates(
    client: TestClient, db_session: Session
):
    """
    M6-T07: Verifies reopening a saved conversation across repeated GET calls restores
    messages, structured requirements, recommendations, purchase order, payments, and
    status history without creating duplicate database records.
    """
    seed_data(db_session)
    conv_id, _, po_confirmed = _setup_confirmed_po_conversation(
        client, title="Reopen Idempotency Check"
    )
    po_id = po_confirmed["id"]
    client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )

    msg_count_before = len(db_session.execute(select(Message)).scalars().all())
    req_count_before = len(db_session.execute(select(ProcurementRequest)).scalars().all())
    snap_count_before = len(db_session.execute(select(RecommendationSnapshot)).scalars().all())
    po_count_before = len(db_session.execute(select(PurchaseOrder)).scalars().all())
    pay_count_before = len(db_session.execute(select(Payment)).scalars().all())
    hist_count_before = len(db_session.execute(select(OrderStatusHistory)).scalars().all())

    # Simulate reopening, refreshing, and switching back 3 times
    for _ in range(3):
        res_detail = client.get(f"/api/v1/conversations/{conv_id}")
        assert res_detail.status_code == 200
        detail = res_detail.json()
        assert detail["id"] == conv_id
        assert detail["procurement_request"]["status"] == "CONFIRMED"
        assert detail["latest_recommendation"]["user_decision"] == "APPROVED"
        assert detail["latest_purchase_order"]["status"] == "SHIPPED"
        assert len(detail["latest_purchase_order"]["payments"]) == 1
        assert len(detail["latest_purchase_order"]["status_history"]) == 4

        res_rec = client.get(f"/api/v1/conversations/{conv_id}/recommendations/latest")
        assert res_rec.status_code == 200
        assert res_rec.json()["user_decision"] == "APPROVED"

        res_po = client.get(f"/api/v1/conversations/{conv_id}/purchase-orders/latest")
        assert res_po.status_code == 200
        assert res_po.json()["status"] == "SHIPPED"

    assert len(db_session.execute(select(Message)).scalars().all()) == msg_count_before
    assert len(db_session.execute(select(ProcurementRequest)).scalars().all()) == req_count_before
    assert (
        len(db_session.execute(select(RecommendationSnapshot)).scalars().all())
        == snap_count_before
    )
    assert len(db_session.execute(select(PurchaseOrder)).scalars().all()) == po_count_before
    assert len(db_session.execute(select(Payment)).scalars().all()) == pay_count_before
    assert len(db_session.execute(select(OrderStatusHistory)).scalars().all()) == hist_count_before


def test_user_and_cross_conversation_ownership_authorization(
    client: TestClient, db_session: Session
):
    """
    M6-T08: Verifies that records belonging to another DemoUser are excluded from
    GET /api/v1/conversations and GET /api/v1/conversations/procurement-history,
    return 404 on direct conversation/PO access, and that cross-conversation po_id
    access is blocked with 404.
    """
    seed_data(db_session)
    conv1_id, _, po1 = _setup_confirmed_po_conversation(client, title="Primary Buyer Session")
    conv2_id, _, po2 = _setup_confirmed_po_conversation(client, title="Second Primary Session")

    # Create a second DemoUser and a conversation/request/PO owned by that user
    other_user = DemoUser(
        id=uuid.UUID("99999999-9999-4999-8999-999999999999"),
        name="External Organization User",
        email="other@external.demo",
        role="procurement_officer",
    )
    db_session.add(other_user)
    db_session.flush()

    other_conv = Conversation(
        user_id=other_user.id,
        title="Other User Private Procurement",
    )
    db_session.add(other_conv)
    db_session.flush()

    other_req = ProcurementRequest(
        conversation_id=other_conv.id,
        raw_prompt="Need 10 chairs",
        structured_data={"item_name": "Private Chair", "quantity": 10},
        status="CONFIRMED",
    )
    db_session.add(other_req)
    db_session.flush()

    other_po = PurchaseOrder(
        po_number="PO-OTHER-USER-001",
        request_id=other_req.id,
        supplier_id=SUPPLIERS_DATA[0]["id"],
        snapshot_data={"supplier_name": "Apex Office Solutions (Sample)", "currency": "INR"},
        total_amount=Decimal("65000.00"),
        status="CONFIRMED",
    )
    db_session.add(other_po)
    db_session.commit()

    # 1. Conversation list must exclude other_user's conversation
    res_list = client.get("/api/v1/conversations")
    assert res_list.status_code == 200
    listed_ids = {c["id"] for c in res_list.json()}
    assert conv1_id in listed_ids
    assert conv2_id in listed_ids
    assert str(other_conv.id) not in listed_ids

    # 2. Procurement history must exclude other_user's conversation and PO
    res_hist = client.get("/api/v1/conversations/procurement-history")
    assert res_hist.status_code == 200
    hist_conv_ids = {e["conversation_id"] for e in res_hist.json()["entries"]}
    assert conv1_id in hist_conv_ids
    assert conv2_id in hist_conv_ids
    assert str(other_conv.id) not in hist_conv_ids

    # 3. Direct access to other_user's conversation or PO endpoints must return 404
    assert client.get(f"/api/v1/conversations/{other_conv.id}").status_code == 404
    assert (
        client.get(f"/api/v1/conversations/{other_conv.id}/purchase-orders/latest").status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/conversations/{other_conv.id}/purchase-orders/{other_po.id}/advance-tracking",
            json={"target_status": "SHIPPED"},
        ).status_code
        == 404
    )

    # 4. Cross-conversation PO manipulation (using conv1_id with po2["id"]) must return 404
    res_cross = client.post(
        f"/api/v1/conversations/{conv1_id}/purchase-orders/{po2['id']}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_cross.status_code == 404


def test_full_end_to_end_lifecycle_with_payment_failure_retry_and_delivery(
    client: TestClient, db_session: Session
):
    """
    M6-T09: Full end-to-end happy + retry path:
    DRAFT -> PLACED -> PAYMENT_FAILED -> CONFIRMED -> SHIPPED -> DELIVERED (6 status transitions).
    """
    seed_data(db_session)
    res_create = client.post("/api/v1/conversations", json={"title": "E2E Lifecycle Demo"})
    conv_id = res_create.json()["id"]

    client.put(
        f"/api/v1/conversations/{conv_id}/requirements",
        json={
            "item_name": "Ergonomic Office Chair",
            "category": "Office Furniture",
            "quantity": 50,
            "max_unit_price": 8000.0,
            "currency": "INR",
            "delivery_location": "Hyderabad",
            "delivery_deadline_days": 7,
            "priority_focus": "balanced",
        },
    )
    client.post(f"/api/v1/conversations/{conv_id}/confirm")
    snap = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()

    po_draft = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snap['id']}/decision",
        json={"decision": "APPROVED"},
    ).json()["latest_purchase_order"]
    po_id = po_draft["id"]
    assert po_draft["status"] == "DRAFT"

    # Place
    po_placed = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={"confirm_order_placement": True},
    ).json()
    assert po_placed["status"] == "PLACED"

    # Fail payment #1
    po_failed = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={
            "simulated_outcome": "FAILED",
            "payment_method": "Simulated Instant B2B UPI",
            "failure_reason": "Simulated bank timeout",
        },
    ).json()
    assert po_failed["status"] == "PAYMENT_FAILED"

    # Succeed payment #2
    po_confirmed = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={
            "simulated_outcome": "SUCCESS",
            "payment_method": "Simulated NEFT / Corporate Bank Transfer",
        },
    ).json()
    assert po_confirmed["status"] == "CONFIRMED"

    # Advance to SHIPPED
    po_shipped = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED", "tracking_notes": "Dispatched via simulated carrier"},
    ).json()
    assert po_shipped["status"] == "SHIPPED"

    # Advance to DELIVERED
    po_delivered = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "DELIVERED", "tracking_notes": "Delivered and signed off"},
    ).json()
    assert po_delivered["status"] == "DELIVERED"
    assert len(po_delivered["payments"]) == 2
    assert [h["status"] for h in po_delivered["status_history"]] == [
        "DRAFT",
        "PLACED",
        "PAYMENT_FAILED",
        "CONFIRMED",
        "SHIPPED",
        "DELIVERED",
    ]


def test_alternative_eligible_supplier_end_to_end_to_delivered_and_404_guards(
    client: TestClient, db_session: Session
):
    """
    M6-T10: Verifies approving Rank #2 eligible alternative (Bharat Ergonomics Pvt Ltd),
    completing placement, payment, and tracking through DELIVERED, and verifying 404 guards
    for unknown conversation/PO UUIDs.
    """
    seed_data(db_session)
    bharat_offer_id = str(SUPPLIERS_DATA[1]["offer"]["id"])

    conv_id, _, po_confirmed = _setup_confirmed_po_conversation(
        client,
        title="Alternative Supplier E2E",
        selected_offer_id=bharat_offer_id,
    )
    po_id = po_confirmed["id"]
    assert po_confirmed["supplier_name"] == "Bharat Ergonomics Pvt Ltd (Sample)"
    assert Decimal(str(po_confirmed["total_amount"])) == Decimal("360000.00")

    res_ship = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_ship.status_code == 200
    assert res_ship.json()["status"] == "SHIPPED"

    res_deliv = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "DELIVERED"},
    )
    assert res_deliv.status_code == 200
    assert res_deliv.json()["status"] == "DELIVERED"

    # Unknown PO UUID on valid conversation -> 404
    random_uuid = str(uuid.uuid4())
    res_unknown_po = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{random_uuid}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_unknown_po.status_code == 404

    # Unknown conversation UUID -> 404
    res_unknown_conv = client.post(
        f"/api/v1/conversations/{random_uuid}/purchase-orders/{po_id}/advance-tracking",
        json={"target_status": "SHIPPED"},
    )
    assert res_unknown_conv.status_code == 404
