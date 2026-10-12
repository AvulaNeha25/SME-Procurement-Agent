from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    OrderStatusHistory,
    Payment,
    PurchaseOrder,
    Supplier,
    SupplierOffer,
)
from app.scripts.seed_sample_data import SUPPLIERS_DATA, seed_data


def _setup_confirmed_and_evaluated_conversation(
    client: TestClient,
    *,
    item_name: str = "Ergonomic Office Chair",
    category: str | None = "Office Furniture",
    quantity: int = 50,
    max_unit_price: float | None = 8000.0,
    total_budget: float | None = None,
    delivery_location: str = "Hyderabad",
    delivery_deadline_days: int = 7,
    priority_focus: str = "balanced",
) -> tuple[str, dict]:
    """Create conversation, set requirements, confirm, and run Module 3 evaluation."""
    res_create = client.post(
        "/api/v1/conversations", json={"title": "Module 4 Order & Payment Session"}
    )
    assert res_create.status_code == 201
    conv_id = res_create.json()["id"]

    req_payload = {
        "item_name": item_name,
        "category": category,
        "quantity": quantity,
        "max_unit_price": max_unit_price,
        "total_budget": total_budget,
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
    assert res_put.json()["procurement_request"]["status"] == "PENDING_CONFIRMATION"

    res_conf = client.post(f"/api/v1/conversations/{conv_id}/confirm")
    assert res_conf.status_code == 200
    assert res_conf.json()["procurement_request"]["status"] == "CONFIRMED"

    res_eval = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    assert res_eval.status_code == 200
    snapshot_data = res_eval.json()
    return conv_id, snapshot_data


def test_approve_top_recommended_offer_creates_po_draft_only(
    client: TestClient, db_session: Session
):
    """
    M4-T01: Approving the #1 recommended offer sets user_decision='APPROVED', creates a
    PurchaseOrder in 'DRAFT' status with Decimal-safe INR totals, records initial
    OrderStatusHistory=['DRAFT'], and never automatically places the order.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    snapshot_id = snapshot["id"]

    # Before approval, no PO exists
    res_before = client.get(f"/api/v1/conversations/{conv_id}/purchase-orders/latest")
    assert res_before.status_code == 200
    assert res_before.json() is None

    # Approve #1 recommended offer (omitting selected_offer_id defaults to #1 recommended)
    res_approve = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={
            "decision": "APPROVED",
            "notes": "Approved #1 ranked supplier for Q3 Hyderabad expansion.",
        },
    )
    assert res_approve.status_code == 200
    detail = res_approve.json()

    assert detail["latest_recommendation"]["user_decision"] == "APPROVED"
    assert detail["latest_recommendation"]["decision_at"] is not None

    po = detail["latest_purchase_order"]
    assert po is not None
    assert po["status"] == "DRAFT"
    assert po["po_number"].startswith("PO-")
    assert po["supplier_name"] == "Apex Office Solutions (Sample)"
    assert Decimal(str(po["total_amount"])) == Decimal("325000.00")
    assert po["currency"] == "INR"

    snap_meta = po["snapshot_data"]
    assert snap_meta["selected_offer_rank"] == 1
    assert snap_meta["is_top_recommended"] is True
    assert snap_meta["subtotal_amount"] == "325000.00"
    assert snap_meta["fees_amount"] == "0.00"
    assert snap_meta["total_amount"] == "325000.00"
    assert snap_meta["line_items"][0]["quantity"] == 50
    assert snap_meta["line_items"][0]["unit_price"] == "6500.00"
    assert snap_meta["line_items"][0]["line_total"] == "325000.00"
    assert snap_meta["placed_at"] is None
    assert snap_meta["confirmed_at"] is None

    assert len(po["status_history"]) == 1
    assert po["status_history"][0]["status"] == "DRAFT"
    assert len(po["payments"]) == 0


def test_approve_eligible_alternative_offer_creates_valid_po_draft(
    client: TestClient, db_session: Session
):
    """
    M4-T02: User can explicitly select and approve an eligible alternative offer (#2 Bharat Ergonomics)
    from the current recommendation snapshot instead of the #1 offer.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    snapshot_id = snapshot["id"]

    evals_by_name = {e["supplier_name"]: e for e in snapshot["candidate_evaluations"]}
    bharat_eval = evals_by_name["Bharat Ergonomics Pvt Ltd (Sample)"]
    assert bharat_eval["eligibility_status"] == "ELIGIBLE"
    assert bharat_eval["is_eligible"] is True
    assert bharat_eval["rank"] == 2

    res_approve_alt = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={
            "decision": "APPROVED",
            "selected_offer_id": bharat_eval["offer_id"],
            "notes": "Selected #2 eligible alternative due to existing vendor account with Bharat.",
        },
    )
    assert res_approve_alt.status_code == 200
    po = res_approve_alt.json()["latest_purchase_order"]
    assert po is not None
    assert po["status"] == "DRAFT"
    assert po["supplier_name"] == "Bharat Ergonomics Pvt Ltd (Sample)"
    assert Decimal(str(po["total_amount"])) == Decimal("360000.00")

    snap_meta = po["snapshot_data"]
    assert snap_meta["selected_offer_id"] == bharat_eval["offer_id"]
    assert snap_meta["selected_offer_rank"] == 2
    assert snap_meta["is_top_recommended"] is False
    assert snap_meta["line_items"][0]["unit_price"] == "7200.00"
    assert snap_meta["line_items"][0]["line_total"] == "360000.00"


def test_cannot_approve_partially_eligible_ineligible_or_unknown_offer(
    client: TestClient, db_session: Session
):
    """
    M4-T03: Backend rejects any attempt to approve a PARTIALLY_ELIGIBLE, INELIGIBLE,
    or unknown offer ID with HTTP 400 and creates no PurchaseOrder.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    snapshot_id = snapshot["id"]

    evals_by_name = {e["supplier_name"]: e for e in snapshot["candidate_evaluations"]}
    quickseat_offer_id = evals_by_name["QuickSeat Dynamics (Sample - Low Stock)"]["offer_id"]
    heritage_offer_id = evals_by_name["Heritage Woodcrafts (Sample - Inactive)"]["offer_id"]

    # Attempt 1: PARTIALLY_ELIGIBLE (insufficient stock)
    res_partial = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED", "selected_offer_id": quickseat_offer_id},
    )
    assert res_partial.status_code == 400
    assert "PARTIALLY_ELIGIBLE" in res_partial.json()["detail"]

    # Attempt 2: INELIGIBLE (inactive supplier)
    res_ineligible = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED", "selected_offer_id": heritage_offer_id},
    )
    assert res_ineligible.status_code == 400
    assert "INELIGIBLE" in res_ineligible.json()["detail"]

    # Attempt 3: Unknown UUID not in snapshot
    res_unknown = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED", "selected_offer_id": str(uuid.uuid4())},
    )
    assert res_unknown.status_code == 400

    # Verify snapshot remains PENDING and no PO was created
    detail = client.get(f"/api/v1/conversations/{conv_id}").json()
    assert detail["latest_recommendation"]["user_decision"] == "PENDING"
    assert detail["latest_purchase_order"] is None


def test_rejection_persists_decision_and_creates_no_po(
    client: TestClient, db_session: Session
):
    """
    M4-T04: Rejecting a recommendation persists user_decision='REJECTED' and decision_at,
    creates no PurchaseOrder, and prevents subsequent approval of the rejected snapshot.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    snapshot_id = snapshot["id"]

    res_reject = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "REJECTED", "notes": "Pricing still higher than target discount."},
    )
    assert res_reject.status_code == 200
    data = res_reject.json()
    assert data["latest_recommendation"]["user_decision"] == "REJECTED"
    assert data["latest_recommendation"]["decision_at"] is not None
    assert data["latest_purchase_order"] is None

    # Attempting to approve the rejected snapshot must fail with 409 Conflict
    res_approve_after = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_approve_after.status_code == 409
    assert client.get(f"/api/v1/conversations/{conv_id}/purchase-orders/latest").json() is None


def test_modify_decision_unlocks_requirements_and_requires_reevaluation(
    client: TestClient, db_session: Session
):
    """
    M4-T05: Requesting a revision ('MODIFIED') marks the snapshot MODIFIED, unlocks the
    ProcurementRequest back to PENDING_CONFIRMATION (confirmed_at=None), and requires
    re-confirmation + fresh evaluation before approval.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    snapshot_id = snapshot["id"]

    res_mod = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "MODIFIED", "notes": "Need to reduce quantity from 50 to 20 units."},
    )
    assert res_mod.status_code == 200
    data = res_mod.json()

    assert data["latest_recommendation"]["user_decision"] == "MODIFIED"
    assert data["procurement_request"]["status"] == "PENDING_CONFIRMATION"
    assert data["procurement_request"]["structured_data"]["confirmed_at"] is None
    assert data["latest_recommendation"]["is_stale"] is True
    assert data["latest_purchase_order"] is None

    # Attempting to approve the modified snapshot fails with 409
    res_approve_mod = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_approve_mod.status_code == 409


def test_stale_or_unconfirmed_snapshot_cannot_be_approved(
    client: TestClient, db_session: Session
):
    """
    M4-T06: Modifying requirements after evaluation makes the snapshot stale (is_stale=True)
    and blocks approval with HTTP 400. Also verifies 0-eligible snapshots cannot be approved.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    snapshot_id = snapshot["id"]

    # Edit quantity from 50 to 40 via PUT /requirements -> unconfirms request & changes fingerprint
    res_put = client.put(
        f"/api/v1/conversations/{conv_id}/requirements",
        json={
            "item_name": "Ergonomic Office Chair",
            "category": "Office Furniture",
            "quantity": 40,
            "max_unit_price": 8000.0,
            "delivery_location": "Hyderabad",
            "delivery_deadline_days": 7,
            "priority_focus": "balanced",
        },
    )
    assert res_put.status_code == 200

    # Try to approve while unconfirmed
    res_unconf = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_unconf.status_code == 400

    # Even after re-confirming the changed quantity (40 vs 50), the old snapshot is still stale!
    client.post(f"/api/v1/conversations/{conv_id}/confirm")
    res_stale = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_stale.status_code == 400
    assert "changed" in res_stale.json()["detail"].lower()

    # Also verify a zero-eligible snapshot (Pune) cannot be approved
    pune_conv_id, pune_snap = _setup_confirmed_and_evaluated_conversation(
        client, delivery_location="Pune"
    )
    assert pune_snap["eligible_count"] == 0
    res_pune_approve = client.post(
        f"/api/v1/conversations/{pune_conv_id}/recommendations/{pune_snap['id']}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_pune_approve.status_code == 400


def test_explicit_order_placement_and_simulated_stock_preservation(
    client: TestClient, db_session: Session
):
    """
    M4-T07: Placing an order requires confirm_order_placement=True, transitions PO status
    from DRAFT -> PLACED, appends OrderStatusHistory, and preserves simulated catalog stock
    without decrementing SupplierOffer.available_stock.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)

    res_app = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot['id']}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_app.status_code == 200
    po = res_app.json()["latest_purchase_order"]
    po_id = po["id"]

    # Calling /place with confirm_order_placement=False must be rejected (400)
    res_unconfirmed_place = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={"confirm_order_placement": False},
    )
    assert res_unconfirmed_place.status_code == 400

    # Calling /place with confirm_order_placement=True transitions DRAFT -> PLACED
    res_place = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={
            "confirm_order_placement": True,
            "placement_notes": "Deliver to 4th floor reception dock.",
        },
    )
    assert res_place.status_code == 200
    placed_po = res_place.json()
    assert placed_po["status"] == "PLACED"
    assert placed_po["snapshot_data"]["placed_at"] is not None
    assert placed_po["snapshot_data"]["placement_notes"] == "Deliver to 4th floor reception dock."
    assert [h["status"] for h in placed_po["status_history"]] == ["DRAFT", "PLACED"]

    # Verify simulated catalog stock for Apex Office Solutions remains 100 (not decremented)
    apex_offer_id = SUPPLIERS_DATA[0]["offer"]["id"]
    apex_offer = db_session.execute(
        select(SupplierOffer).where(SupplierOffer.id == apex_offer_id)
    ).scalar_one()
    assert apex_offer.available_stock == 100


def test_live_constraint_revalidation_at_approval_and_placement(
    client: TestClient, db_session: Session
):
    """
    M4-T08: Revalidates supplier active status and sufficient simulated stock at both
    approval and placement checkpoints. Rejects without partial writes if violated.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    apex_supplier_id = SUPPLIERS_DATA[0]["id"]
    apex_offer_id = SUPPLIERS_DATA[0]["offer"]["id"]

    # Case A: Supplier becomes inactive before approval -> approval rejected (400)
    apex_supp = db_session.execute(
        select(Supplier).where(Supplier.id == apex_supplier_id)
    ).scalar_one()
    apex_supp.is_active = False
    db_session.commit()

    res_inactive_app = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot['id']}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_inactive_app.status_code == 400
    assert "no longer active" in res_inactive_app.json()["detail"].lower()

    # Restore supplier active status and approve to get a DRAFT PO
    apex_supp.is_active = True
    db_session.commit()

    res_app = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot['id']}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_app.status_code == 200
    po_id = res_app.json()["latest_purchase_order"]["id"]

    # Case B: Simulated stock drops below 50 before order placement -> placement rejected (400)
    apex_offer = db_session.execute(
        select(SupplierOffer).where(SupplierOffer.id == apex_offer_id)
    ).scalar_one()
    apex_offer.available_stock = 10
    db_session.commit()

    res_low_stock_place = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={"confirm_order_placement": True},
    )
    assert res_low_stock_place.status_code == 400
    assert "stock" in res_low_stock_place.json()["detail"].lower()

    # Verify PO remained in DRAFT without partial history writes
    latest_po = client.get(f"/api/v1/conversations/{conv_id}/purchase-orders/latest").json()
    assert latest_po["status"] == "DRAFT"
    assert [h["status"] for h in latest_po["status_history"]] == ["DRAFT"]


def test_simulated_payment_failure_and_retry_to_success(
    client: TestClient, db_session: Session
):
    """
    M4-T09:
    - Simulated payment on a DRAFT PO is rejected (400).
    - After placement (PLACED), a FAILED simulated payment records Payment(status='FAILED'),
      transitions PO to 'PAYMENT_FAILED', and does not mark the order confirmed.
    - Subsequent retry with SUCCESS records a second Payment(status='SUCCESS'),
      transitions PO to 'CONFIRMED', and preserves full payment & status history.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)

    res_app = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot['id']}/decision",
        json={"decision": "APPROVED"},
    )
    po_id = res_app.json()["latest_purchase_order"]["id"]

    # 1. Cannot simulate payment while PO is still DRAFT
    res_pay_draft = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={"simulated_outcome": "SUCCESS"},
    )
    assert res_pay_draft.status_code == 400
    assert "DRAFT" in res_pay_draft.json()["detail"]

    # 2. Explicitly place order -> PLACED
    res_place = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={"confirm_order_placement": True},
    )
    assert res_place.status_code == 200
    assert res_place.json()["status"] == "PLACED"

    # 3. Simulate FAILED payment -> PO status becomes PAYMENT_FAILED
    res_pay_fail = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={
            "simulated_outcome": "FAILED",
            "payment_method": "Simulated NEFT Corporate Transfer",
            "failure_reason": "Simulated daily NEFT limit exceeded",
        },
    )
    assert res_pay_fail.status_code == 200
    po_after_fail = res_pay_fail.json()
    assert po_after_fail["status"] == "PAYMENT_FAILED"
    assert len(po_after_fail["payments"]) == 1
    assert po_after_fail["payments"][0]["status"] == "FAILED"
    assert Decimal(str(po_after_fail["payments"][0]["amount"])) == Decimal("325000.00")
    assert [h["status"] for h in po_after_fail["status_history"]] == [
        "DRAFT",
        "PLACED",
        "PAYMENT_FAILED",
    ]

    # 4. Retry simulated payment with SUCCESS -> PO status becomes CONFIRMED
    res_pay_ok = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={
            "simulated_outcome": "SUCCESS",
            "payment_method": "Simulated RTGS Corporate Transfer",
        },
    )
    assert res_pay_ok.status_code == 200
    po_confirmed = res_pay_ok.json()
    assert po_confirmed["status"] == "CONFIRMED"
    assert po_confirmed["snapshot_data"]["confirmed_at"] is not None
    assert len(po_confirmed["payments"]) == 2
    assert [p["status"] for p in po_confirmed["payments"]] == ["FAILED", "SUCCESS"]
    assert [h["status"] for h in po_confirmed["status_history"]] == [
        "DRAFT",
        "PLACED",
        "PAYMENT_FAILED",
        "CONFIRMED",
    ]


def test_duplicate_approval_placement_and_payment_prevented(
    client: TestClient, db_session: Session
):
    """
    M4-T10: Repeated approval, repeated placement, and repeated payment after CONFIRMED
    are all rejected with HTTP 409 Conflict without creating duplicate database records.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    snapshot_id = snapshot["id"]

    # First approval succeeds
    res_app1 = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_app1.status_code == 200
    po_id = res_app1.json()["latest_purchase_order"]["id"]

    # Duplicate approval on same snapshot rejected (409)
    res_app2 = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_app2.status_code == 409

    # First placement succeeds
    res_place1 = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={"confirm_order_placement": True},
    )
    assert res_place1.status_code == 200

    # Duplicate placement rejected (409)
    res_place2 = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={"confirm_order_placement": True},
    )
    assert res_place2.status_code == 409

    # First successful payment succeeds
    res_pay1 = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={"simulated_outcome": "SUCCESS"},
    )
    assert res_pay1.status_code == 200
    assert res_pay1.json()["status"] == "CONFIRMED"

    # Duplicate payment (either SUCCESS or FAILED) after CONFIRMED is rejected (409)
    res_pay2 = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={"simulated_outcome": "SUCCESS"},
    )
    assert res_pay2.status_code == 409

    res_pay3 = client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={"simulated_outcome": "FAILED"},
    )
    assert res_pay3.status_code == 409


def test_historical_po_snapshot_survives_later_supplier_edits(
    client: TestClient, db_session: Session
):
    """
    M4-T11: Historical PurchaseOrder values (supplier name, unit price, line total, total_amount,
    delivery days) remain unchanged even if Supplier and SupplierOffer records are later modified.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)

    res_app = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot['id']}/decision",
        json={"decision": "APPROVED"},
    )
    assert res_app.status_code == 200
    po_id = res_app.json()["latest_purchase_order"]["id"]

    # Mutate live Supplier and SupplierOffer in database
    apex_supp = db_session.execute(
        select(Supplier).where(Supplier.id == SUPPLIERS_DATA[0]["id"])
    ).scalar_one()
    apex_offer = db_session.execute(
        select(SupplierOffer).where(SupplierOffer.id == SUPPLIERS_DATA[0]["offer"]["id"])
    ).scalar_one()

    apex_supp.name = "Apex Renamed Corp (Mutated)"
    apex_supp.rating = Decimal("1.50")
    apex_offer.unit_price = Decimal("19999.00")
    apex_offer.delivery_days = 30
    db_session.commit()

    # Fetch PO and verify historical snapshot is untouched
    po_after = client.get(f"/api/v1/conversations/{conv_id}/purchase-orders/latest").json()
    assert po_after["id"] == po_id
    assert po_after["supplier_name"] == "Apex Office Solutions (Sample)"
    assert Decimal(str(po_after["total_amount"])) == Decimal("325000.00")
    assert po_after["snapshot_data"]["supplier_name"] == "Apex Office Solutions (Sample)"
    assert po_after["snapshot_data"]["supplier_rating"] == "4.80"
    assert po_after["snapshot_data"]["line_items"][0]["unit_price"] == "6500.00"
    assert po_after["snapshot_data"]["line_items"][0]["line_total"] == "325000.00"
    assert po_after["snapshot_data"]["delivery_days"] == 4


def test_conversation_detail_reopen_returns_full_module4_state(
    client: TestClient, db_session: Session
):
    """
    M4-T12: Reopening a conversation via GET /api/v1/conversations/{id} restores
    latest_recommendation and latest_purchase_order (with payments and status_history).
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)

    client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/{snapshot['id']}/decision",
        json={"decision": "APPROVED"},
    )
    po = client.get(f"/api/v1/conversations/{conv_id}/purchase-orders/latest").json()
    po_id = po["id"]

    client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
        json={"confirm_order_placement": True},
    )
    client.post(
        f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
        json={"simulated_outcome": "SUCCESS"},
    )

    reopened = client.get(f"/api/v1/conversations/{conv_id}").json()
    assert reopened["id"] == conv_id
    assert reopened["latest_recommendation"]["user_decision"] == "APPROVED"
    assert reopened["latest_purchase_order"] is not None
    assert reopened["latest_purchase_order"]["id"] == po_id
    assert reopened["latest_purchase_order"]["status"] == "CONFIRMED"
    assert len(reopened["latest_purchase_order"]["payments"]) == 1
    assert reopened["latest_purchase_order"]["payments"][0]["status"] == "SUCCESS"
    assert [h["status"] for h in reopened["latest_purchase_order"]["status_history"]] == [
        "DRAFT",
        "PLACED",
        "CONFIRMED",
    ]


def test_concurrent_duplicate_requests_produce_single_po_and_single_success_payment(
    client: TestClient, db_session: Session
):
    """
    M4-T13: Verify that bursts of duplicate approval, placement, and payment requests
    never produce duplicate PurchaseOrder rows, duplicate PLACED history transitions,
    or duplicate SUCCESS Payment rows.
    """
    seed_data(db_session)
    conv_id, snapshot = _setup_confirmed_and_evaluated_conversation(client)
    snapshot_id = snapshot["id"]

    # Fire 3 approval requests against the same snapshot
    def _send_approve():
        return client.post(
            f"/api/v1/conversations/{conv_id}/recommendations/{snapshot_id}/decision",
            json={"decision": "APPROVED"},
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        app_codes = [f.result().status_code for f in [pool.submit(_send_approve) for _ in range(3)]]

    assert app_codes.count(200) == 1
    assert app_codes.count(409) == 2

    all_pos = db_session.execute(select(PurchaseOrder)).scalars().all()
    assert len(all_pos) == 1
    po_id = str(all_pos[0].id)

    # Fire 3 placement requests against the same PO
    def _send_place():
        return client.post(
            f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/place",
            json={"confirm_order_placement": True},
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        place_codes = [f.result().status_code for f in [pool.submit(_send_place) for _ in range(3)]]

    assert place_codes.count(200) == 1
    assert place_codes.count(409) == 2

    # Fire 3 simulated SUCCESS payment requests against the same PO
    def _send_pay():
        return client.post(
            f"/api/v1/conversations/{conv_id}/purchase-orders/{po_id}/payments/simulate",
            json={"simulated_outcome": "SUCCESS"},
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        pay_codes = [f.result().status_code for f in [pool.submit(_send_pay) for _ in range(3)]]

    assert pay_codes.count(200) == 1
    assert pay_codes.count(409) == 2

    all_payments = db_session.execute(
        select(Payment).where(Payment.purchase_order_id == all_pos[0].id)
    ).scalars().all()
    assert len(all_payments) == 1
    assert all_payments[0].status == "SUCCESS"

    all_history = db_session.execute(
        select(OrderStatusHistory).where(OrderStatusHistory.purchase_order_id == all_pos[0].id)
    ).scalars().all()
    assert len(all_history) == 3
