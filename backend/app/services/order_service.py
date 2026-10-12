import copy
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.models import (
    Conversation,
    DemoUser,
    Message,
    OrderStatusHistory,
    Payment,
    ProcurementRequest,
    PurchaseOrder,
    RecommendationSnapshot,
    SupplierOffer,
)
from app.schemas.procurement import (
    AdvanceOrderTrackingRequest,
    EligibilityStatus,
    OrderStatusHistoryResponse,
    PaymentResponse,
    PaymentStatus,
    PlacePurchaseOrderRequest,
    ProcurementHistoryEntryResponse,
    ProcurementHistoryListResponse,
    PurchaseOrderResponse,
    PurchaseOrderStatus,
    RecommendationDecisionRequest,
    RecommendationDecisionType,
    RecommendationSnapshotResponse,
    RequestLifecycleStatus,
    SimulatedPaymentRequest,
    StructuredRequirementState,
)
from app.services.recommendation_engine import (
    _evaluate_single_offer,
    _quantize_money,
    serialize_recommendation_snapshot,
)


class OrderValidationError(ValueError):
    """Raised when a Module 4 action violates business rules, eligibility, or state preconditions (HTTP 400)."""


class OrderConflictError(RuntimeError):
    """Raised when a duplicate or out-of-order state transition is attempted (HTTP 409)."""


class OrderNotFoundError(LookupError):
    """Raised when a referenced recommendation snapshot or purchase order does not exist (HTTP 404)."""


ALLOWED_PO_TRANSITIONS: Dict[str, Set[str]] = {
    PurchaseOrderStatus.DRAFT.value: {
        PurchaseOrderStatus.PLACED.value,
        PurchaseOrderStatus.CANCELLED.value,
    },
    PurchaseOrderStatus.PLACED.value: {
        PurchaseOrderStatus.CONFIRMED.value,
        PurchaseOrderStatus.PAYMENT_FAILED.value,
        PurchaseOrderStatus.CANCELLED.value,
    },
    PurchaseOrderStatus.PAYMENT_FAILED.value: {
        PurchaseOrderStatus.CONFIRMED.value,
        PurchaseOrderStatus.PAYMENT_FAILED.value,
        PurchaseOrderStatus.CANCELLED.value,
    },
    PurchaseOrderStatus.CONFIRMED.value: {
        PurchaseOrderStatus.SHIPPED.value,
        PurchaseOrderStatus.CANCELLED.value,
    },
    PurchaseOrderStatus.SHIPPED.value: {
        PurchaseOrderStatus.DELIVERED.value,
    },
    PurchaseOrderStatus.DELIVERED.value: set(),
    PurchaseOrderStatus.CANCELLED.value: set(),
}


def _ensure_utc(dt: Optional[datetime]) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _next_monotonic_timestamp(existing_timestamps: List[datetime]) -> datetime:
    now = datetime.now(timezone.utc)
    if not existing_timestamps:
        return now
    latest = max(_ensure_utc(ts) for ts in existing_timestamps if ts is not None)
    if now <= latest:
        return latest + timedelta(microseconds=10)
    return now


def _resolve_buyer_identity(db: Session, conv: Conversation) -> Tuple[str, str]:
    user: Optional[DemoUser] = None
    if conv.user_id is not None:
        user = db.execute(select(DemoUser).where(DemoUser.id == conv.user_id)).scalar_one_or_none()
    if user is None:
        user = db.execute(select(DemoUser).limit(1)).scalar_one_or_none()
    if user is not None:
        return user.name, user.email
    return "Demo Procurement Officer", "demo.buyer@smeprocurement.local"


def _build_deterministic_po_number(snapshot_id: uuid.UUID, now: datetime) -> str:
    """
    Generate a unique, human-readable PO number deterministically bound to the approved
    RecommendationSnapshot UUID so database-level UNIQUE(po_number) also prevents duplicate
    PO creation for the same snapshot under concurrent requests.
    """
    short_hex = str(snapshot_id).replace("-", "")[:8].upper()
    return f"PO-{now.strftime('%Y%m%d')}-{short_hex}"


def serialize_purchase_order(
    po: PurchaseOrder,
    fallback_conversation_id: Optional[uuid.UUID] = None,
) -> PurchaseOrderResponse:
    snap_data = dict(po.snapshot_data) if isinstance(po.snapshot_data, dict) else {}

    conv_id: Optional[uuid.UUID] = None
    raw_conv_id = snap_data.get("conversation_id")
    if raw_conv_id:
        try:
            conv_id = uuid.UUID(str(raw_conv_id))
        except ValueError:
            conv_id = None
    if conv_id is None and po.procurement_request is not None:
        conv_id = po.procurement_request.conversation_id
    if conv_id is None:
        conv_id = fallback_conversation_id or uuid.UUID(int=0)

    # Always prioritize the immutable snapshot supplier_name so later Supplier edits do not rewrite history
    supplier_name = snap_data.get("supplier_name")
    if not supplier_name and po.supplier is not None:
        supplier_name = po.supplier.name
    supplier_name = str(supplier_name or "Approved Supplier")

    currency = str(snap_data.get("currency") or "INR")

    ordered_history = sorted(
        po.status_history or [],
        key=lambda h: (_ensure_utc(h.created_at), str(h.id)),
    )
    ordered_payments = sorted(
        po.payments or [],
        key=lambda p: (_ensure_utc(p.created_at), str(p.id)),
    )

    return PurchaseOrderResponse(
        id=po.id,
        po_number=po.po_number,
        request_id=po.request_id,
        conversation_id=conv_id,
        supplier_id=po.supplier_id,
        supplier_name=supplier_name,
        status=po.status,
        total_amount=_quantize_money(po.total_amount),
        currency=currency,
        created_at=po.created_at,
        snapshot_data=snap_data,
        status_history=[OrderStatusHistoryResponse.model_validate(h) for h in ordered_history],
        payments=[PaymentResponse.model_validate(p) for p in ordered_payments],
    )


def get_latest_purchase_order_for_request(
    db: Session,
    proc_req: ProcurementRequest,
) -> Optional[PurchaseOrderResponse]:
    stmt = (
        select(PurchaseOrder)
        .options(
            selectinload(PurchaseOrder.status_history),
            selectinload(PurchaseOrder.payments),
            joinedload(PurchaseOrder.supplier),
            joinedload(PurchaseOrder.procurement_request),
        )
        .where(PurchaseOrder.request_id == proc_req.id)
        .order_by(PurchaseOrder.created_at.desc())
    )
    orders = db.execute(stmt).scalars().all()
    if not orders:
        return None
    return serialize_purchase_order(orders[0], proc_req.conversation_id)


def process_recommendation_decision(
    db: Session,
    conv: Conversation,
    proc_req: ProcurementRequest,
    snapshot_id: uuid.UUID,
    payload: RecommendationDecisionRequest,
) -> Tuple[RecommendationSnapshotResponse, Optional[PurchaseOrderResponse]]:
    """
    Record an explicit human decision (APPROVED, REJECTED, or MODIFIED) on a Module 3
    RecommendationSnapshot.
    - Enforces row-level locks on ProcurementRequest and RecommendationSnapshot.
    - When APPROVED: validates staleness, confirms selected offer (top-ranked #1 or eligible alternative)
      is ELIGIBLE, re-verifies live catalog hard constraints without deducting simulated stock,
      and generates a PurchaseOrder in DRAFT status with an initial OrderStatusHistory entry.
    - When REJECTED: records REJECTED decision and creates no PurchaseOrder.
    - When MODIFIED: records MODIFIED decision and unlocks ProcurementRequest back to PENDING_CONFIRMATION.
    """
    # Acquire row-level locks on the parent request and target snapshot
    locked_req = (
        db.execute(
            select(ProcurementRequest)
            .where(ProcurementRequest.id == proc_req.id)
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if locked_req is None:
        raise OrderNotFoundError("Active procurement request not found.")

    snapshot = (
        db.execute(
            select(RecommendationSnapshot)
            .where(RecommendationSnapshot.id == snapshot_id)
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if snapshot is None or snapshot.request_id != locked_req.id:
        raise OrderNotFoundError(
            f"Recommendation snapshot '{snapshot_id}' was not found for this procurement request."
        )

    # Ensure this snapshot is the latest comparison snapshot for the request
    latest_snap = (
        db.execute(
            select(RecommendationSnapshot)
            .where(RecommendationSnapshot.request_id == locked_req.id)
            .order_by(RecommendationSnapshot.created_at.desc())
        )
        .scalars()
        .first()
    )
    if latest_snap is not None and latest_snap.id != snapshot.id:
        raise OrderValidationError(
            "This recommendation snapshot has been superseded by a newer supplier evaluation. "
            "Please review and act on the latest recommendation snapshot."
        )

    if snapshot.user_decision != "PENDING":
        raise OrderConflictError(
            f"Recommendation snapshot has already been decided with status '{snapshot.user_decision}'. "
            "Duplicate decision submissions are not permitted."
        )

    # Check if a PurchaseOrder was already created for this snapshot
    existing_orders = (
        db.execute(
            select(PurchaseOrder).where(PurchaseOrder.request_id == locked_req.id)
        )
        .scalars()
        .all()
    )
    for existing_po in existing_orders:
        s_data = existing_po.snapshot_data if isinstance(existing_po.snapshot_data, dict) else {}
        if str(s_data.get("recommendation_snapshot_id")) == str(snapshot.id):
            raise OrderConflictError(
                f"Purchase order '{existing_po.po_number}' already exists for this recommendation snapshot."
            )

    now = datetime.now(timezone.utc)
    cleaned_notes = (payload.notes or "").strip() or None
    serialized_snap = serialize_recommendation_snapshot(snapshot, locked_req)

    # Branch 1: REJECTED
    if payload.decision == RecommendationDecisionType.REJECTED:
        snapshot.user_decision = RecommendationDecisionType.REJECTED.value
        snapshot.decision_at = now
        if isinstance(snapshot.candidate_evaluations, dict):
            updated_env = dict(snapshot.candidate_evaluations)
            updated_env["decision_notes"] = cleaned_notes
            snapshot.candidate_evaluations = updated_env
            flag_modified(snapshot, "candidate_evaluations")

        note_suffix = f" Reason: {cleaned_notes}" if cleaned_notes else ""
        sys_msg = Message(
            conversation_id=conv.id,
            role="system",
            content=(
                f"Supplier recommendation snapshot rejected by user.{note_suffix} "
                "No purchase order was created. You may re-evaluate suppliers or revise requirements."
            ),
        )
        db.add(sys_msg)
        conv.updated_at = now
        db.commit()
        db.refresh(snapshot)
        return (
            serialize_recommendation_snapshot(snapshot, locked_req),
            get_latest_purchase_order_for_request(db, locked_req),
        )

    # Branch 2: MODIFIED (Request Revision)
    if payload.decision == RecommendationDecisionType.MODIFIED:
        snapshot.user_decision = RecommendationDecisionType.MODIFIED.value
        snapshot.decision_at = now
        if isinstance(snapshot.candidate_evaluations, dict):
            updated_env = dict(snapshot.candidate_evaluations)
            updated_env["decision_notes"] = cleaned_notes
            snapshot.candidate_evaluations = updated_env
            flag_modified(snapshot, "candidate_evaluations")

        req_state_dict = dict(locked_req.structured_data) if locked_req.structured_data else {}
        req_state_dict["confirmed_at"] = None
        locked_req.structured_data = req_state_dict
        flag_modified(locked_req, "structured_data")
        locked_req.status = RequestLifecycleStatus.PENDING_CONFIRMATION.value

        note_suffix = f" Note: {cleaned_notes}" if cleaned_notes else ""
        sys_msg = Message(
            conversation_id=conv.id,
            role="system",
            content=(
                f"Revision requested on supplier recommendation.{note_suffix} "
                "Procurement requirements have been unlocked for editing. Please update or re-confirm "
                "your requirements and run a fresh supplier comparison before approval."
            ),
        )
        db.add(sys_msg)
        conv.updated_at = now
        db.commit()
        db.refresh(locked_req)
        db.refresh(snapshot)
        return (
            serialize_recommendation_snapshot(snapshot, locked_req),
            get_latest_purchase_order_for_request(db, locked_req),
        )

    # Branch 3: APPROVED
    if (
        locked_req.status != RequestLifecycleStatus.CONFIRMED.value
        or serialized_snap.is_stale
    ):
        raise OrderValidationError(
            serialized_snap.stale_reason
            or "Cannot approve recommendation because procurement requirements are unconfirmed or have changed since evaluation."
        )

    if serialized_snap.eligible_count <= 0:
        raise OrderValidationError(
            "Cannot approve recommendation because zero eligible supplier offers qualified in this snapshot."
        )

    target_offer_id = payload.selected_offer_id or snapshot.recommended_offer_id
    if target_offer_id is None:
        raise OrderValidationError(
            "No eligible supplier offer was specified or recommended for approval."
        )

    selected_eval = next(
        (ev for ev in serialized_snap.candidate_evaluations if ev.offer_id == target_offer_id),
        None,
    )
    if selected_eval is None:
        raise OrderValidationError(
            f"Selected supplier offer '{target_offer_id}' does not belong to the current recommendation snapshot."
        )

    if (
        selected_eval.eligibility_status != EligibilityStatus.ELIGIBLE.value
        or not selected_eval.is_eligible
    ):
        raise OrderValidationError(
            f"Offer from '{selected_eval.supplier_name}' has status '{selected_eval.eligibility_status}' "
            "and cannot be approved. Only 'ELIGIBLE' offers that pass all hard constraints can be approved."
        )

    # Checkpoint 1: Revalidate live supplier activity, simulated stock, and hard constraints
    live_offer = (
        db.execute(
            select(SupplierOffer)
            .options(joinedload(SupplierOffer.supplier), joinedload(SupplierOffer.product))
            .where(SupplierOffer.id == target_offer_id)
        )
        .scalar_one_or_none()
    )
    if live_offer is None or live_offer.supplier is None or live_offer.product is None:
        raise OrderValidationError(
            "Selected supplier offer no longer exists in the supplier catalog."
        )

    current_state = StructuredRequirementState.model_validate(locked_req.structured_data or {})
    req_qty = int(current_state.quantity or 0)
    if req_qty <= 0:
        raise OrderValidationError("Confirmed requirement quantity must be a positive integer.")

    if not live_offer.supplier.is_active:
        raise OrderValidationError(
            f"Supplier '{live_offer.supplier.name}' is no longer active and cannot accept purchase orders."
        )

    if live_offer.available_stock < req_qty:
        raise OrderValidationError(
            f"Simulated catalog stock for '{live_offer.supplier.name}' ({live_offer.available_stock} units) "
            f"is insufficient for the required {req_qty} units."
        )

    live_eval = _evaluate_single_offer(
        state=current_state,
        offer=live_offer,
        supplier=live_offer.supplier,
        product=live_offer.product,
    )
    if not live_eval.is_eligible or live_eval.eligibility_status != EligibilityStatus.ELIGIBLE.value:
        reasons_joined = "; ".join(live_eval.failure_reasons) or "Hard constraint violation"
        raise OrderValidationError(
            f"Selected offer from '{live_offer.supplier.name}' failed live hard-constraint revalidation: {reasons_joined}"
        )

    # Recalculate financial totals using Decimal-safe INR arithmetic
    unit_price = _quantize_money(selected_eval.unit_price)
    line_total = _quantize_money(unit_price * Decimal(req_qty))
    subtotal_amount = line_total
    fees_amount = _quantize_money(Decimal("0.00"))
    total_amount = _quantize_money(subtotal_amount + fees_amount)

    buyer_name, buyer_email = _resolve_buyer_identity(db, conv)
    po_number = _build_deterministic_po_number(snapshot.id, now)
    estimated_delivery_date = (
        (now + timedelta(days=int(selected_eval.delivery_days))).date().isoformat()
    )
    product_specs_copy = copy.deepcopy(dict(selected_eval.product_specifications or {}))
    score_breakdown_copy = (
        selected_eval.score_breakdown.model_dump(mode="json")
        if selected_eval.score_breakdown is not None
        else None
    )

    po_snapshot_data: Dict[str, Any] = {
        "recommendation_snapshot_id": str(snapshot.id),
        "conversation_id": str(conv.id),
        "request_id": str(locked_req.id),
        "selected_offer_id": str(selected_eval.offer_id),
        "selected_offer_rank": selected_eval.rank,
        "is_top_recommended": bool(selected_eval.is_recommended),
        "priority_focus": serialized_snap.priority_focus,
        "composite_score": (
            selected_eval.score_breakdown.composite_score
            if selected_eval.score_breakdown is not None
            else None
        ),
        "score_breakdown": score_breakdown_copy,
        "ranking_rationale": serialized_snap.ranking_rationale,
        "buyer_name": buyer_name,
        "buyer_email": buyer_email,
        "supplier_id": str(selected_eval.supplier_id),
        "supplier_name": selected_eval.supplier_name,
        "supplier_contact_email": live_offer.supplier.contact_email,
        "supplier_rating": str(_quantize_money(selected_eval.supplier_rating)),
        "supplier_locations": list(selected_eval.supplier_locations or []),
        "product_id": str(selected_eval.product_id),
        "product_name": selected_eval.product_name,
        "product_category": selected_eval.product_category,
        "product_brand": selected_eval.product_brand,
        "product_specifications": product_specs_copy,
        "line_items": [
            {
                "line_number": 1,
                "product_id": str(selected_eval.product_id),
                "item_description": selected_eval.product_name,
                "category": selected_eval.product_category,
                "brand": selected_eval.product_brand,
                "specifications": product_specs_copy,
                "quantity": req_qty,
                "unit_price": str(unit_price),
                "currency": "INR",
                "line_total": str(line_total),
            }
        ],
        "currency": "INR",
        "subtotal_amount": str(subtotal_amount),
        "fees_amount": str(fees_amount),
        "total_amount": str(total_amount),
        "delivery_location": current_state.delivery_location,
        "delivery_days": int(selected_eval.delivery_days),
        "requested_deadline_days": int(current_state.delivery_deadline_days or 0),
        "estimated_delivery_date": estimated_delivery_date,
        "available_stock_at_approval": int(live_offer.available_stock),
        "inventory_mode": "simulated_catalog_stock_verified_not_deducted",
        "decision_notes": cleaned_notes,
        "approved_at": now.isoformat(),
        "placed_at": None,
        "placement_notes": None,
        "confirmed_at": None,
    }

    snapshot.user_decision = RecommendationDecisionType.APPROVED.value
    snapshot.decision_at = now
    if isinstance(snapshot.candidate_evaluations, dict):
        updated_env = dict(snapshot.candidate_evaluations)
        updated_env["approved_offer_id"] = str(selected_eval.offer_id)
        updated_env["decision_notes"] = cleaned_notes
        snapshot.candidate_evaluations = updated_env
        flag_modified(snapshot, "candidate_evaluations")

    po_row = PurchaseOrder(
        po_number=po_number,
        request_id=locked_req.id,
        supplier_id=selected_eval.supplier_id,
        snapshot_data=po_snapshot_data,
        total_amount=total_amount,
        status=PurchaseOrderStatus.DRAFT.value,
        created_at=now,
    )
    db.add(po_row)
    db.flush()

    selection_label = (
        "#1 Recommended Supplier"
        if selected_eval.is_recommended
        else f"Rank #{selected_eval.rank} Eligible Alternative"
    )
    history_reason = (
        f"PO draft {po_number} created after human approval of {selection_label} "
        f"'{selected_eval.supplier_name}' (Total: ₹{total_amount:,.2f} INR)."
    )[:250]

    init_history = OrderStatusHistory(
        purchase_order_id=po_row.id,
        status=PurchaseOrderStatus.DRAFT.value,
        transition_reason=history_reason,
        created_at=now,
    )
    db.add(init_history)

    sys_msg = Message(
        conversation_id=conv.id,
        role="system",
        content=(
            f"Recommendation approved ({selection_label}: {selected_eval.supplier_name}). "
            f"Purchase Order Draft {po_number} generated for {req_qty} × {selected_eval.product_name} "
            f"at ₹{unit_price:,.2f}/unit (Total: ₹{total_amount:,.2f} INR). "
            "Review the PO draft and complete the separate explicit 'Place Order' confirmation when ready."
        ),
    )
    db.add(sys_msg)
    conv.updated_at = now

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise OrderConflictError(
            "A purchase order draft has already been created for this recommendation snapshot."
        ) from exc

    db.refresh(snapshot)
    return (
        serialize_recommendation_snapshot(snapshot, locked_req),
        get_latest_purchase_order_for_request(db, locked_req),
    )


def place_purchase_order(
    db: Session,
    conv: Conversation,
    po_id: uuid.UUID,
    payload: PlacePurchaseOrderRequest,
) -> PurchaseOrderResponse:
    """
    Separate explicit user action to transition a DRAFT PurchaseOrder to PLACED.
    - Requires payload.confirm_order_placement == True.
    - Enforces row-level lock on PurchaseOrder.
    - Revalidates recommendation approval, non-staleness, live supplier active status,
      and sufficient simulated stock without deducting catalog inventory.
    """
    if not payload.confirm_order_placement:
        raise OrderValidationError(
            "Explicit order placement confirmation ('confirm_order_placement=true') is required to place the order."
        )

    po = (
        db.execute(
            select(PurchaseOrder)
            .options(
                selectinload(PurchaseOrder.status_history),
                selectinload(PurchaseOrder.payments),
                selectinload(PurchaseOrder.supplier),
                selectinload(PurchaseOrder.procurement_request),
            )
            .where(PurchaseOrder.id == po_id)
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if po is None or po.procurement_request is None or po.procurement_request.conversation_id != conv.id:
        raise OrderNotFoundError(f"Purchase order '{po_id}' not found for this conversation.")

    allowed_next = ALLOWED_PO_TRANSITIONS.get(po.status, set())
    if PurchaseOrderStatus.PLACED.value not in allowed_next:
        raise OrderConflictError(
            f"Cannot place purchase order '{po.po_number}' because its current status is '{po.status}'. "
            "Only a purchase order in 'DRAFT' status can be placed."
        )

    proc_req = po.procurement_request
    snap_data = dict(po.snapshot_data) if isinstance(po.snapshot_data, dict) else {}

    # Checkpoint 2: Verify linked RecommendationSnapshot and live supplier/stock constraints
    rec_snap_id_str = snap_data.get("recommendation_snapshot_id")
    if not rec_snap_id_str:
        raise OrderValidationError("Purchase order draft is missing its recommendation snapshot reference.")

    rec_snap = (
        db.execute(
            select(RecommendationSnapshot).where(
                RecommendationSnapshot.id == uuid.UUID(str(rec_snap_id_str))
            )
        )
        .scalar_one_or_none()
    )
    if rec_snap is None or rec_snap.user_decision != RecommendationDecisionType.APPROVED.value:
        raise OrderValidationError(
            "Purchase order cannot be placed because the underlying recommendation snapshot is not approved."
        )

    serialized_snap = serialize_recommendation_snapshot(rec_snap, proc_req)
    if proc_req.status != RequestLifecycleStatus.CONFIRMED.value or serialized_snap.is_stale:
        raise OrderValidationError(
            "Cannot place order because procurement requirements were modified or unconfirmed after the PO draft was created."
        )

    offer_id_str = snap_data.get("selected_offer_id")
    live_offer: Optional[SupplierOffer] = None
    if offer_id_str:
        live_offer = (
            db.execute(
                select(SupplierOffer)
                .options(joinedload(SupplierOffer.supplier), joinedload(SupplierOffer.product))
                .where(SupplierOffer.id == uuid.UUID(str(offer_id_str)))
            )
            .scalar_one_or_none()
        )
    if live_offer is None or live_offer.supplier is None:
        raise OrderValidationError(
            "Cannot place order because the supplier offer is no longer available in the catalog."
        )

    if not live_offer.supplier.is_active:
        raise OrderValidationError(
            f"Cannot place order because supplier '{live_offer.supplier.name}' is currently inactive."
        )

    req_qty = int(snap_data.get("line_items", [{}])[0].get("quantity") or 0)
    if live_offer.available_stock < req_qty:
        raise OrderValidationError(
            f"Cannot place order because simulated catalog stock for '{live_offer.supplier.name}' "
            f"({live_offer.available_stock} units) is less than the order quantity ({req_qty} units)."
        )

    next_ts = _next_monotonic_timestamp([h.created_at for h in (po.status_history or [])])
    cleaned_notes = (payload.placement_notes or "").strip() or None

    po.status = PurchaseOrderStatus.PLACED.value
    snap_data["placed_at"] = next_ts.isoformat()
    snap_data["placement_notes"] = cleaned_notes
    snap_data["available_stock_at_placement"] = int(live_offer.available_stock)
    po.snapshot_data = snap_data
    flag_modified(po, "snapshot_data")

    reason = (
        f"Order {po.po_number} explicitly placed by user for ₹{_quantize_money(po.total_amount):,.2f} INR "
        f"with {snap_data.get('supplier_name')}."
    )
    if cleaned_notes:
        reason = f"{reason} Note: {cleaned_notes}"
    reason = reason[:250]

    placed_history = OrderStatusHistory(
        purchase_order_id=po.id,
        status=PurchaseOrderStatus.PLACED.value,
        transition_reason=reason,
        created_at=next_ts,
    )
    db.add(placed_history)

    sys_msg = Message(
        conversation_id=conv.id,
        role="system",
        content=(
            f"Purchase Order {po.po_number} explicitly placed with {snap_data.get('supplier_name')} "
            f"(Status: PLACED • Total: ₹{_quantize_money(po.total_amount):,.2f} INR). "
            "Ready for simulated payment execution."
        ),
    )
    db.add(sys_msg)
    conv.updated_at = next_ts
    db.commit()

    return get_latest_purchase_order_for_request(db, proc_req)  # type: ignore[return-value]


def simulate_purchase_order_payment(
    db: Session,
    conv: Conversation,
    po_id: uuid.UUID,
    payload: SimulatedPaymentRequest,
) -> PurchaseOrderResponse:
    """
    Execute a clearly labelled simulated payment (SUCCESS or FAILED) against a PLACED
    or PAYMENT_FAILED PurchaseOrder.
    - Never processes real money or connects to external gateways.
    - Prevents payment on DRAFT orders (HTTP 400) and prevents duplicate payment on
      already CONFIRMED orders (HTTP 409).
    - Records Payment row and OrderStatusHistory row in the same atomic transaction.
    """
    po = (
        db.execute(
            select(PurchaseOrder)
            .options(
                selectinload(PurchaseOrder.status_history),
                selectinload(PurchaseOrder.payments),
                selectinload(PurchaseOrder.supplier),
                selectinload(PurchaseOrder.procurement_request),
            )
            .where(PurchaseOrder.id == po_id)
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if po is None or po.procurement_request is None or po.procurement_request.conversation_id != conv.id:
        raise OrderNotFoundError(f"Purchase order '{po_id}' not found for this conversation.")

    if po.status == PurchaseOrderStatus.DRAFT.value:
        raise OrderValidationError(
            f"Purchase order '{po.po_number}' is still in 'DRAFT' status. "
            "You must explicitly place the order before executing a simulated payment."
        )

    has_successful_payment = any(
        p.status == PaymentStatus.SUCCESS.value for p in (po.payments or [])
    )
    if po.status == PurchaseOrderStatus.CONFIRMED.value or has_successful_payment:
        raise OrderConflictError(
            f"Purchase order '{po.po_number}' has already been confirmed with a successful simulated payment. "
            "Duplicate payment processing is prevented."
        )

    if po.status not in {
        PurchaseOrderStatus.PLACED.value,
        PurchaseOrderStatus.PAYMENT_FAILED.value,
    }:
        raise OrderValidationError(
            f"Simulated payment is not permitted for purchase order in status '{po.status}'."
        )

    proc_req = po.procurement_request
    snap_data = dict(po.snapshot_data) if isinstance(po.snapshot_data, dict) else {}
    amount = _quantize_money(po.total_amount)
    attempt_no = len(po.payments or []) + 1
    method_label = payload.payment_method.strip()[:45]
    po_suffix = po.po_number[-8:]
    demo_reference = f"SIM-{po_suffix}-A{attempt_no:02d} ({method_label})"[:100]

    existing_ts = [h.created_at for h in (po.status_history or [])] + [
        p.created_at for p in (po.payments or [])
    ]
    event_ts = _next_monotonic_timestamp(existing_ts)

    if payload.simulated_outcome == "FAILED":
        fail_note = (payload.failure_reason or "Simulated bank/gateway decline for test verification").strip()
        payment_row = Payment(
            purchase_order_id=po.id,
            amount=amount,
            currency="INR",
            demo_reference=demo_reference,
            status=PaymentStatus.FAILED.value,
            created_at=event_ts,
        )
        db.add(payment_row)

        po.status = PurchaseOrderStatus.PAYMENT_FAILED.value
        transition_reason = (
            f"Simulated payment attempt #{attempt_no} FAILED ({demo_reference}): {fail_note}"
        )[:250]
        hist_row = OrderStatusHistory(
            purchase_order_id=po.id,
            status=PurchaseOrderStatus.PAYMENT_FAILED.value,
            transition_reason=transition_reason,
            created_at=event_ts,
        )
        db.add(hist_row)

        sys_msg = Message(
            conversation_id=conv.id,
            role="system",
            content=(
                f"Simulated payment attempt #{attempt_no} for {po.po_number} (₹{amount:,.2f} INR) "
                f"resulted in FAILED status ({fail_note}). Order status is PAYMENT_FAILED; "
                "order is not marked paid and retry remains available."
            ),
        )
        db.add(sys_msg)
        conv.updated_at = event_ts
        db.commit()
        return get_latest_purchase_order_for_request(db, proc_req)  # type: ignore[return-value]

    # Simulated SUCCESS path
    payment_row = Payment(
        purchase_order_id=po.id,
        amount=amount,
        currency="INR",
        demo_reference=demo_reference,
        status=PaymentStatus.SUCCESS.value,
        created_at=event_ts,
    )
    db.add(payment_row)

    po.status = PurchaseOrderStatus.CONFIRMED.value
    snap_data["confirmed_at"] = event_ts.isoformat()
    snap_data["confirmed_payment_reference"] = demo_reference
    po.snapshot_data = snap_data
    flag_modified(po, "snapshot_data")

    transition_reason = (
        f"Simulated payment attempt #{attempt_no} SUCCEEDED ({demo_reference}) for ₹{amount:,.2f} INR. "
        "Purchase order confirmed."
    )[:250]
    hist_row = OrderStatusHistory(
        purchase_order_id=po.id,
        status=PurchaseOrderStatus.CONFIRMED.value,
        transition_reason=transition_reason,
        created_at=event_ts,
    )
    db.add(hist_row)

    sys_msg = Message(
        conversation_id=conv.id,
        role="system",
        content=(
            f"Simulated payment attempt #{attempt_no} SUCCEEDED ({demo_reference} • ₹{amount:,.2f} INR). "
            f"Purchase Order {po.po_number} is now CONFIRMED."
        ),
    )
    db.add(sys_msg)
    conv.updated_at = event_ts
    db.commit()
    return get_latest_purchase_order_for_request(db, proc_req)  # type: ignore[return-value]


def advance_purchase_order_tracking(
    db: Session,
    conv: Conversation,
    po_id: uuid.UUID,
    payload: AdvanceOrderTrackingRequest,
) -> PurchaseOrderResponse:
    """
    Module 6: Advance post-confirmation simulated fulfillment tracking strictly one step at a time:
    - Allowed transitions: CONFIRMED -> SHIPPED, and SHIPPED -> DELIVERED.
    - Rejects advancing from DRAFT, PLACED, or PAYMENT_FAILED (HTTP 409 Conflict).
    - Rejects skipping from CONFIRMED directly to DELIVERED (HTTP 409 Conflict).
    - Rejects repeating SHIPPED -> SHIPPED or advancing beyond terminal DELIVERED/CANCELLED (HTTP 409 Conflict).
    - Verifies at least one SUCCESS Payment record exists before transitioning out of CONFIRMED.
    - Never contacts external shipping carriers or webhooks (prototype simulation only).
    """
    po = (
        db.execute(
            select(PurchaseOrder)
            .options(
                selectinload(PurchaseOrder.status_history),
                selectinload(PurchaseOrder.payments),
                selectinload(PurchaseOrder.supplier),
                selectinload(PurchaseOrder.procurement_request),
            )
            .where(PurchaseOrder.id == po_id)
            .with_for_update()
        )
        .scalar_one_or_none()
    )
    if po is None or po.procurement_request is None or po.procurement_request.conversation_id != conv.id:
        raise OrderNotFoundError(f"Purchase order '{po_id}' not found for this conversation.")

    current_status = po.status
    target_status = payload.target_status.strip().upper()

    if current_status in {
        PurchaseOrderStatus.DRAFT.value,
        PurchaseOrderStatus.PLACED.value,
        PurchaseOrderStatus.PAYMENT_FAILED.value,
    }:
        raise OrderConflictError(
            f"Purchase order tracking can only be advanced after simulated payment is CONFIRMED. "
            f"Current status for '{po.po_number}' is '{current_status}'."
        )

    if current_status in {
        PurchaseOrderStatus.DELIVERED.value,
        PurchaseOrderStatus.CANCELLED.value,
    }:
        raise OrderConflictError(
            f"Purchase order '{po.po_number}' has already reached terminal status '{current_status}' "
            "and cannot be advanced further."
        )

    if current_status == PurchaseOrderStatus.CONFIRMED.value:
        has_successful_payment = any(
            p.status == PaymentStatus.SUCCESS.value for p in (po.payments or [])
        )
        if not has_successful_payment:
            raise OrderConflictError(
                f"Cannot advance tracking for '{po.po_number}' because no successful simulated payment record was found."
            )
        if target_status != PurchaseOrderStatus.SHIPPED.value:
            raise OrderConflictError(
                f"Cannot skip from 'CONFIRMED' directly to '{target_status}'. "
                "Purchase order must transition from 'CONFIRMED' to 'SHIPPED' first."
            )
    elif current_status == PurchaseOrderStatus.SHIPPED.value:
        if target_status == PurchaseOrderStatus.SHIPPED.value:
            raise OrderConflictError(
                f"Purchase order '{po.po_number}' is already in 'SHIPPED' status. "
                "Duplicate status transition is prevented."
            )
        if target_status != PurchaseOrderStatus.DELIVERED.value:
            raise OrderConflictError(
                f"Invalid tracking transition from '{current_status}' to '{target_status}'."
            )
    else:
        raise OrderConflictError(
            f"Invalid tracking transition from '{current_status}' to '{target_status}'."
        )

    proc_req = po.procurement_request
    snap_data = dict(po.snapshot_data) if isinstance(po.snapshot_data, dict) else {}

    existing_ts = [h.created_at for h in (po.status_history or [])] + [
        p.created_at for p in (po.payments or [])
    ]
    event_ts = _next_monotonic_timestamp(existing_ts)
    notes_clean = (payload.tracking_notes or "").strip()

    po.status = target_status
    if target_status == PurchaseOrderStatus.SHIPPED.value:
        snap_data["shipped_at"] = event_ts.isoformat()
        if notes_clean:
            snap_data["shipped_notes"] = notes_clean
            snap_data["tracking_notes"] = notes_clean
        else:
            default_ship_note = (
                f"Simulated dispatch from {snap_data.get('supplier_name') or 'approved supplier'} "
                f"toward {snap_data.get('delivery_location') or 'destination'}."
            )
            snap_data.setdefault("tracking_notes", default_ship_note)
        reason_detail = notes_clean or (
            f"Simulated shipment dispatched from {snap_data.get('supplier_name') or 'supplier'} "
            f"to {snap_data.get('delivery_location') or 'buyer location'} (Est. {snap_data.get('delivery_days') or '—'} days)"
        )
        transition_reason = f"CONFIRMED -> SHIPPED: {reason_detail}"[:250]
        msg_body = (
            f"[SIMULATED ORDER TRACKING — PROTOTYPE ONLY] Purchase Order {po.po_number} "
            f"transitioned from CONFIRMED to SHIPPED ({reason_detail})."
        )
    else:
        snap_data["delivered_at"] = event_ts.isoformat()
        if notes_clean:
            snap_data["delivered_notes"] = notes_clean
            snap_data["tracking_notes"] = notes_clean
        reason_detail = notes_clean or (
            f"Simulated delivery completed and received at {snap_data.get('delivery_location') or 'buyer destination'}"
        )
        transition_reason = f"SHIPPED -> DELIVERED: {reason_detail}"[:250]
        msg_body = (
            f"[SIMULATED ORDER TRACKING — PROTOTYPE ONLY] Purchase Order {po.po_number} "
            f"transitioned from SHIPPED to DELIVERED ({reason_detail}). Procurement lifecycle complete."
        )

    po.snapshot_data = snap_data
    flag_modified(po, "snapshot_data")

    hist_row = OrderStatusHistory(
        purchase_order_id=po.id,
        status=target_status,
        transition_reason=transition_reason,
        created_at=event_ts,
    )
    db.add(hist_row)

    sys_msg = Message(
        conversation_id=conv.id,
        role="system",
        content=msg_body,
    )
    db.add(sys_msg)
    conv.updated_at = event_ts
    db.commit()
    return get_latest_purchase_order_for_request(db, proc_req)  # type: ignore[return-value]


def list_procurement_history(
    db: Session,
    active_user_id: Optional[uuid.UUID] = None,
) -> ProcurementHistoryListResponse:
    """
    Module 6: Build a chronological procurement history summary across saved conversations
    and purchase orders owned by the active user (or unowned legacy/test conversations).
    Excludes any conversations owned by a different DemoUser.
    """
    stmt = (
        select(Conversation)
        .options(
            selectinload(Conversation.procurement_requests).selectinload(
                ProcurementRequest.recommendation_snapshots
            ),
            selectinload(Conversation.procurement_requests)
            .selectinload(ProcurementRequest.purchase_orders)
            .selectinload(PurchaseOrder.status_history),
            selectinload(Conversation.procurement_requests)
            .selectinload(ProcurementRequest.purchase_orders)
            .selectinload(PurchaseOrder.payments),
            selectinload(Conversation.procurement_requests)
            .selectinload(ProcurementRequest.purchase_orders)
            .selectinload(PurchaseOrder.supplier),
        )
        .order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
    )
    if active_user_id is not None:
        stmt = stmt.where(
            (Conversation.user_id == active_user_id) | (Conversation.user_id.is_(None))
        )

    conversations = db.execute(stmt).scalars().all()
    entries: List[ProcurementHistoryEntryResponse] = []
    total_pos = 0

    for conv in conversations:
        latest_req: Optional[ProcurementRequest] = None
        if conv.procurement_requests:
            latest_req = sorted(
                conv.procurement_requests,
                key=lambda r: (_ensure_utc(r.created_at), str(r.id)),
            )[-1]

        req_id = latest_req.id if latest_req else None
        req_status = latest_req.status if latest_req else RequestLifecycleStatus.DRAFT.value
        s_data = (
            dict(latest_req.structured_data)
            if (latest_req and isinstance(latest_req.structured_data, dict))
            else {}
        )

        rec_decision: Optional[str] = None
        if latest_req and latest_req.recommendation_snapshots:
            latest_snap = sorted(
                latest_req.recommendation_snapshots,
                key=lambda s: (_ensure_utc(s.created_at), str(s.id)),
            )[-1]
            rec_decision = latest_snap.user_decision

        latest_po: Optional[PurchaseOrder] = None
        if latest_req and latest_req.purchase_orders:
            latest_po = sorted(
                latest_req.purchase_orders,
                key=lambda p: (_ensure_utc(p.created_at), str(p.id)),
            )[-1]

        po_id: Optional[uuid.UUID] = None
        po_number: Optional[str] = None
        po_status: Optional[str] = None
        supplier_name: Optional[str] = None
        total_amount: Optional[Decimal] = None
        currency = str(s_data.get("currency") or "INR")
        latest_pay_status: Optional[str] = None
        latest_pay_ref: Optional[str] = None
        pay_count = 0
        hist_count = 0
        timeline_summary: List[str] = []
        approved_at: Optional[str] = None
        placed_at: Optional[str] = None
        confirmed_at: Optional[str] = None
        shipped_at: Optional[str] = None
        delivered_at: Optional[str] = None

        if latest_po is not None:
            total_pos += 1
            po_id = latest_po.id
            po_number = latest_po.po_number
            po_status = latest_po.status
            total_amount = _quantize_money(latest_po.total_amount)
            snap_po = (
                dict(latest_po.snapshot_data)
                if isinstance(latest_po.snapshot_data, dict)
                else {}
            )
            supplier_name = snap_po.get("supplier_name")
            if not supplier_name and latest_po.supplier is not None:
                supplier_name = latest_po.supplier.name
            supplier_name = str(supplier_name or "Approved Supplier")
            currency = str(snap_po.get("currency") or currency or "INR")

            approved_at = snap_po.get("approved_at")
            placed_at = snap_po.get("placed_at")
            confirmed_at = snap_po.get("confirmed_at")
            shipped_at = snap_po.get("shipped_at")
            delivered_at = snap_po.get("delivered_at")

            ordered_payments = sorted(
                latest_po.payments or [],
                key=lambda p: (_ensure_utc(p.created_at), str(p.id)),
            )
            pay_count = len(ordered_payments)
            if ordered_payments:
                latest_pay = ordered_payments[-1]
                latest_pay_status = latest_pay.status
                latest_pay_ref = latest_pay.demo_reference

            ordered_hist = sorted(
                latest_po.status_history or [],
                key=lambda h: (_ensure_utc(h.created_at), str(h.id)),
            )
            hist_count = len(ordered_hist)
            timeline_summary = [h.status for h in ordered_hist]

        entries.append(
            ProcurementHistoryEntryResponse(
                conversation_id=conv.id,
                conversation_title=conv.title,
                conversation_created_at=conv.created_at,
                conversation_updated_at=conv.updated_at,
                request_id=req_id,
                request_status=req_status,
                item_name=s_data.get("item_name"),
                category=s_data.get("category"),
                quantity=s_data.get("quantity"),
                delivery_location=s_data.get("delivery_location"),
                delivery_deadline_days=s_data.get("delivery_deadline_days"),
                priority_focus=s_data.get("priority_focus"),
                recommendation_decision=rec_decision,
                purchase_order_id=po_id,
                po_number=po_number,
                po_status=po_status,
                supplier_name=supplier_name,
                total_amount=total_amount,
                currency=currency,
                latest_payment_status=latest_pay_status,
                latest_payment_reference=latest_pay_ref,
                payment_attempts_count=pay_count,
                status_history_count=hist_count,
                status_timeline_summary=timeline_summary,
                approved_at=approved_at,
                placed_at=placed_at,
                confirmed_at=confirmed_at,
                shipped_at=shipped_at,
                delivered_at=delivered_at,
            )
        )

    return ProcurementHistoryListResponse(
        total_conversations=len(entries),
        total_purchase_orders=total_pos,
        entries=entries,
    )

