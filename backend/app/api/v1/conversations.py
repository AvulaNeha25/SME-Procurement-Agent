import logging
import uuid
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.core.database import get_db
from app.models import Conversation, DemoUser, Message, ProcurementRequest
from app.schemas.procurement import (
    AdvanceOrderTrackingRequest,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    CreateConversationRequest,
    EvaluateRecommendationsRequest,
    MessageResponse,
    OllamaStatusResponse,
    PlacePurchaseOrderRequest,
    ProcurementHistoryListResponse,
    ProcurementRequestResponse,
    PurchaseOrderResponse,
    RecommendationDecisionRequest,
    RecommendationSnapshotResponse,
    RequestLifecycleStatus,
    RequirementManualUpdateRequest,
    SendMessageRequest,
    SimulatedPaymentRequest,
)
from app.services.ollama_service import (
    OllamaServiceError,
    check_ollama_status,
    extract_requirements_with_llm,
)
from app.services.order_service import (
    OrderConflictError,
    OrderNotFoundError,
    OrderValidationError,
    advance_purchase_order_tracking,
    get_latest_purchase_order_for_request,
    list_procurement_history,
    place_purchase_order,
    process_recommendation_decision,
    simulate_purchase_order_payment,
)
from app.services.recommendation_engine import (
    evaluate_and_persist_recommendations,
    get_latest_recommendation_for_request,
)
from app.services.requirement_engine import (
    apply_manual_updates_to_state,
    build_initial_state,
    confirm_requirement_state,
    merge_extraction_into_state,
)

logger = logging.getLogger(__name__)
router = APIRouter()

def _get_default_demo_user_id(db: Session) -> Optional[uuid.UUID]:
    """Return the primary seeded DemoUser ID deterministically if present, or None."""
    user = (
        db.execute(
            select(DemoUser)
            .order_by(DemoUser.created_at.asc(), DemoUser.id.asc())
            .limit(1)
        )
        .scalar_one_or_none()
    )
    return user.id if user else None

def _load_conversation_or_404(db: Session, conversation_id: uuid.UUID) -> Conversation:
    active_user_id = _get_default_demo_user_id(db)
    stmt = (
        select(Conversation)
        .options(
            selectinload(Conversation.messages),
            selectinload(Conversation.procurement_requests),
        )
        .where(Conversation.id == conversation_id)
    )
    conv = db.execute(stmt).scalar_one_or_none()
    if not conv or (
        conv.user_id is not None
        and active_user_id is not None
        and conv.user_id != active_user_id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found.",
        )
    return conv

def _get_or_create_active_request(
    db: Session, conv: Conversation, initial_prompt: str = ""
) -> ProcurementRequest:
    if conv.procurement_requests:
        # Sort by created_at ascending and return the latest active request for this conversation
        ordered = sorted(conv.procurement_requests, key=lambda r: r.created_at)
        return ordered[-1]

    req = ProcurementRequest(
        conversation_id=conv.id,
        raw_prompt=initial_prompt or "",
        structured_data=build_initial_state(),
        status=RequestLifecycleStatus.DRAFT.value,
    )
    db.add(req)
    db.flush()
    conv.procurement_requests.append(req)
    return req

def _build_conversation_detail_response(
    db: Session, conv: Conversation
) -> ConversationDetailResponse:
    ordered_messages = sorted(conv.messages, key=lambda m: m.created_at)
    active_req: Optional[ProcurementRequest] = None
    if conv.procurement_requests:
        active_req = sorted(conv.procurement_requests, key=lambda r: r.created_at)[-1]

    latest_rec: Optional[RecommendationSnapshotResponse] = None
    latest_po: Optional[PurchaseOrderResponse] = None
    if active_req is not None:
        latest_rec = get_latest_recommendation_for_request(db, active_req)
        latest_po = get_latest_purchase_order_for_request(db, active_req)

    return ConversationDetailResponse(
        id=conv.id,
        user_id=conv.user_id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[MessageResponse.model_validate(m) for m in ordered_messages],
        procurement_request=(
            ProcurementRequestResponse.model_validate(active_req) if active_req else None
        ),
        latest_recommendation=latest_rec,
        latest_purchase_order=latest_po,
    )

def _process_user_message_turn(
    db: Session, conv: Conversation, proc_req: ProcurementRequest, user_text: str
) -> None:
    """
    Safeguard 3 & 4:
    1. Persist the user's message and raw prompt in the database FIRST so user input is never lost.
    2. Invoke local Ollama extraction.
    3. If Ollama succeeds, validate and merge into structured_data.
    4. If Ollama is unavailable or returns malformed output, retain existing valid requirement state,
       record the error message in structured_data['last_llm_error'], and append a clear assistant fallback reply.
    """
    cleaned_text = user_text.strip()
    user_msg = Message(
        conversation_id=conv.id,
        role="user",
        content=cleaned_text,
    )
    db.add(user_msg)

    if not proc_req.raw_prompt:
        proc_req.raw_prompt = cleaned_text
    else:
        proc_req.raw_prompt = f"{proc_req.raw_prompt}\n{cleaned_text}"

    if conv.title == "New Procurement Conversation" and len(cleaned_text) > 0:
        conv.title = cleaned_text[:72] + ("..." if len(cleaned_text) > 72 else "")

    conv.updated_at = datetime.now(timezone.utc)
    # Commit user message and raw prompt before calling external local Ollama process
    db.commit()
    db.refresh(conv)
    db.refresh(proc_req)

    existing_state = dict(proc_req.structured_data) if proc_req.structured_data else build_initial_state()

    try:
        candidate = extract_requirements_with_llm(
            user_message=cleaned_text,
            current_state=existing_state,
        )
        updated_state, new_status, assistant_reply = merge_extraction_into_state(
            existing_state=existing_state,
            candidate=candidate,
            user_message=cleaned_text,
        )
        proc_req.structured_data = dict(updated_state)
        flag_modified(proc_req, "structured_data")
        proc_req.status = new_status
        assistant_msg = Message(
            conversation_id=conv.id,
            role="assistant",
            content=assistant_reply,
        )
        db.add(assistant_msg)
        conv.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(proc_req)
    except OllamaServiceError as exc:
        logger.warning("Ollama extraction fallback triggered: %s", exc)
        # Retain existing valid requirement state and record error for UI visibility
        preserved_state = dict(existing_state)
        preserved_state["last_llm_error"] = str(exc)
        preserved_state["confirmed_at"] = None
        proc_req.structured_data = preserved_state
        flag_modified(proc_req, "structured_data")
        if proc_req.status == RequestLifecycleStatus.CONFIRMED.value:
            proc_req.status = RequestLifecycleStatus.PENDING_CONFIRMATION.value
        elif proc_req.status == RequestLifecycleStatus.DRAFT.value:
            proc_req.status = RequestLifecycleStatus.NEEDS_CLARIFICATION.value

        fallback_reply = (
            f"Your message has been saved, but the local AI extraction service could not process it ({exc}). "
            "Your existing requirement values have been preserved. You can retry sending a message or review and edit "
            "the requirement fields directly in the form."
        )
        assistant_msg = Message(
            conversation_id=conv.id,
            role="assistant",
            content=fallback_reply,
        )
        db.add(assistant_msg)
        conv.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(proc_req)

@router.get("/ollama/status", response_model=OllamaStatusResponse, status_code=status.HTTP_200_OK)
def get_ollama_status():
    """Check local Ollama runtime and model readiness."""
    return check_ollama_status()

@router.get("/conversations", response_model=List[ConversationSummaryResponse], status_code=status.HTTP_200_OK)
def list_conversations(db: Session = Depends(get_db)):
    """List saved procurement conversations ordered by most recently updated."""
    active_user_id = _get_default_demo_user_id(db)
    stmt = (
        select(Conversation)
        .options(
            selectinload(Conversation.procurement_requests).selectinload(
                ProcurementRequest.purchase_orders
            )
        )
        .order_by(Conversation.updated_at.desc())
    )
    if active_user_id is not None:
        stmt = stmt.where(
            (Conversation.user_id == active_user_id) | (Conversation.user_id.is_(None))
        )
    conversations = db.execute(stmt).scalars().all()
    summaries: List[ConversationSummaryResponse] = []
    for c in conversations:
        latest_status = RequestLifecycleStatus.DRAFT.value
        item_summary = None
        has_po = False
        latest_po_number = None
        latest_po_status = None
        if c.procurement_requests:
            latest_req = sorted(c.procurement_requests, key=lambda r: r.created_at)[-1]
            latest_status = latest_req.status
            s_data = latest_req.structured_data or {}
            item_name = s_data.get("item_name")
            qty = s_data.get("quantity")
            if item_name and qty:
                item_summary = f"{qty} x {item_name}"
            elif item_name:
                item_summary = str(item_name)

            if latest_req.purchase_orders:
                latest_po = sorted(
                    latest_req.purchase_orders, key=lambda p: p.created_at
                )[-1]
                has_po = True
                latest_po_number = latest_po.po_number
                latest_po_status = latest_po.status

        summaries.append(
            ConversationSummaryResponse(
                id=c.id,
                title=c.title,
                created_at=c.created_at,
                updated_at=c.updated_at,
                latest_request_status=latest_status,
                item_summary=item_summary,
                has_purchase_order=has_po,
                latest_po_number=latest_po_number,
                latest_po_status=latest_po_status,
            )
        )
    return summaries


@router.get(
    "/conversations/procurement-history",
    response_model=ProcurementHistoryListResponse,
    status_code=status.HTTP_200_OK,
)
def get_procurement_history(db: Session = Depends(get_db)):
    """
    Module 6: Retrieve chronological procurement history summaries across saved conversations
    and purchase orders owned by the active user.
    """
    active_user_id = _get_default_demo_user_id(db)
    return list_procurement_history(db, active_user_id=active_user_id)


@router.post("/conversations", response_model=ConversationDetailResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: CreateConversationRequest,
    db: Session = Depends(get_db),
):
    """Create a new procurement conversation and optionally process an initial natural-language request."""
    demo_user_id = _get_default_demo_user_id(db)
    title = (payload.title or "").strip() or "New Procurement Conversation"

    conv = Conversation(
        user_id=demo_user_id,
        title=title,
    )
    db.add(conv)
    db.flush()

    proc_req = ProcurementRequest(
        conversation_id=conv.id,
        raw_prompt="",
        structured_data=build_initial_state(),
        status=RequestLifecycleStatus.DRAFT.value,
    )
    db.add(proc_req)
    db.commit()
    db.refresh(conv)
    db.refresh(proc_req)

    if payload.initial_message and payload.initial_message.strip():
        _process_user_message_turn(db, conv, proc_req, payload.initial_message)

    conv = _load_conversation_or_404(db, conv.id)
    return _build_conversation_detail_response(db, conv)

@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse, status_code=status.HTTP_200_OK)
def get_conversation_detail(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """Retrieve a saved conversation, its ordered message transcript, and its structured procurement state."""
    conv = _load_conversation_or_404(db, conversation_id)
    return _build_conversation_detail_response(db, conv)

@router.post("/conversations/{conversation_id}/messages", response_model=ConversationDetailResponse, status_code=status.HTTP_200_OK)
def send_conversation_message(
    conversation_id: uuid.UUID,
    payload: SendMessageRequest,
    db: Session = Depends(get_db),
):
    """Append a user clarification or follow-up message and update the structured procurement request."""
    conv = _load_conversation_or_404(db, conversation_id)
    proc_req = _get_or_create_active_request(db, conv)

    _process_user_message_turn(db, conv, proc_req, payload.content)

    conv = _load_conversation_or_404(db, conversation_id)
    return _build_conversation_detail_response(db, conv)

@router.put("/conversations/{conversation_id}/requirements", response_model=ConversationDetailResponse, status_code=status.HTTP_200_OK)
def update_conversation_requirements(
    conversation_id: uuid.UUID,
    payload: RequirementManualUpdateRequest,
    db: Session = Depends(get_db),
):
    """Update structured procurement requirements from the user review/edit form."""
    conv = _load_conversation_or_404(db, conversation_id)
    proc_req = _get_or_create_active_request(db, conv)

    existing_state = dict(proc_req.structured_data) if proc_req.structured_data else build_initial_state()
    updated_state, new_status = apply_manual_updates_to_state(existing_state, payload)

    proc_req.structured_data = dict(updated_state)
    flag_modified(proc_req, "structured_data")
    proc_req.status = new_status
    if updated_state.get("item_name") and conv.title == "New Procurement Conversation":
        conv.title = f"Procurement: {updated_state['item_name']}"

    system_msg = Message(
        conversation_id=conv.id,
        role="system",
        content=(
            "Requirement fields were updated via the review form. "
            + (
                "All required fields are complete and ready for confirmation."
                if updated_state.get("is_complete_for_review")
                else "Some required fields are still missing before confirmation."
            )
        ),
    )
    db.add(system_msg)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(proc_req)

    conv = _load_conversation_or_404(db, conversation_id)
    return _build_conversation_detail_response(db, conv)

@router.post("/conversations/{conversation_id}/confirm", response_model=ConversationDetailResponse, status_code=status.HTTP_200_OK)
def confirm_conversation_requirements(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """Explicitly confirm reviewed procurement requirements so they are ready for supplier evaluation."""
    conv = _load_conversation_or_404(db, conversation_id)
    proc_req = _get_or_create_active_request(db, conv)

    existing_state = dict(proc_req.structured_data) if proc_req.structured_data else build_initial_state()
    try:
        confirmed_state, confirmed_status = confirm_requirement_state(existing_state)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    proc_req.structured_data = dict(confirmed_state)
    flag_modified(proc_req, "structured_data")
    proc_req.status = confirmed_status

    confirm_msg = Message(
        conversation_id=conv.id,
        role="system",
        content=(
            f"Requirements explicitly confirmed by user ({confirmed_state.get('quantity')} units of "
            f"{confirmed_state.get('item_name')}, delivery to {confirmed_state.get('delivery_location')} "
            f"within {confirmed_state.get('delivery_deadline_days')} days). Ready for supplier evaluation."
        ),
    )
    db.add(confirm_msg)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(proc_req)

    conv = _load_conversation_or_404(db, conversation_id)
    return _build_conversation_detail_response(db, conv)

@router.post(
    "/conversations/{conversation_id}/recommendations/evaluate",
    response_model=RecommendationSnapshotResponse,
    status_code=status.HTTP_200_OK,
)
def evaluate_conversation_recommendations(
    conversation_id: uuid.UUID,
    payload: Optional[EvaluateRecommendationsRequest] = None,
    db: Session = Depends(get_db),
):
    """
    Module 3: Evaluate all catalog supplier offers against the confirmed procurement request,
    rank eligible suppliers deterministically, persist an immutable RecommendationSnapshot,
    and return the evaluation result.
    """
    conv = _load_conversation_or_404(db, conversation_id)
    if not conv.procurement_requests:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No procurement request found for this conversation.",
        )

    proc_req = sorted(conv.procurement_requests, key=lambda r: r.created_at)[-1]
    use_llm = payload.use_llm_explanation if payload is not None else True

    try:
        snapshot_resp = evaluate_and_persist_recommendations(
            db=db,
            proc_req=proc_req,
            use_llm_explanation=use_llm,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    return snapshot_resp

@router.get(
    "/conversations/{conversation_id}/recommendations/latest",
    response_model=Optional[RecommendationSnapshotResponse],
    status_code=status.HTTP_200_OK,
)
def get_latest_conversation_recommendations(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """
    Module 3: Retrieve the most recent persisted RecommendationSnapshot for the conversation
    along with live staleness detection against current requirement state.
    """
    conv = _load_conversation_or_404(db, conversation_id)
    if not conv.procurement_requests:
        return None
    proc_req = sorted(conv.procurement_requests, key=lambda r: r.created_at)[-1]
    return get_latest_recommendation_for_request(db, proc_req)


@router.post(
    "/conversations/{conversation_id}/recommendations/{snapshot_id}/decision",
    response_model=ConversationDetailResponse,
    status_code=status.HTTP_200_OK,
)
def submit_conversation_recommendation_decision(
    conversation_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    payload: RecommendationDecisionRequest,
    db: Session = Depends(get_db),
):
    """
    Module 4: Record an explicit human approval, rejection, or revision request on a
    Module 3 RecommendationSnapshot.
    - When APPROVED: validates selected eligible offer and generates a PurchaseOrder in DRAFT status.
    - When REJECTED: persists rejection without creating a PurchaseOrder.
    - When MODIFIED: unlocks ProcurementRequest back to PENDING_CONFIRMATION.
    """
    conv = _load_conversation_or_404(db, conversation_id)
    if not conv.procurement_requests:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No procurement request found for this conversation.",
        )
    proc_req = sorted(conv.procurement_requests, key=lambda r: r.created_at)[-1]

    try:
        process_recommendation_decision(
            db=db,
            conv=conv,
            proc_req=proc_req,
            snapshot_id=snapshot_id,
            payload=payload,
        )
    except OrderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except OrderConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except OrderValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    conv = _load_conversation_or_404(db, conversation_id)
    return _build_conversation_detail_response(db, conv)


@router.get(
    "/conversations/{conversation_id}/purchase-orders/latest",
    response_model=Optional[PurchaseOrderResponse],
    status_code=status.HTTP_200_OK,
)
def get_latest_conversation_purchase_order(
    conversation_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    """
    Module 4: Retrieve the latest persisted PurchaseOrder (including immutable snapshot_data,
    payments, and status_history) for the conversation.
    """
    conv = _load_conversation_or_404(db, conversation_id)
    if not conv.procurement_requests:
        return None
    proc_req = sorted(conv.procurement_requests, key=lambda r: r.created_at)[-1]
    return get_latest_purchase_order_for_request(db, proc_req)


@router.post(
    "/conversations/{conversation_id}/purchase-orders/{po_id}/place",
    response_model=PurchaseOrderResponse,
    status_code=status.HTTP_200_OK,
)
def place_conversation_purchase_order(
    conversation_id: uuid.UUID,
    po_id: uuid.UUID,
    payload: PlacePurchaseOrderRequest,
    db: Session = Depends(get_db),
):
    """
    Module 4: Separate explicit user action to transition a DRAFT PurchaseOrder to PLACED.
    """
    conv = _load_conversation_or_404(db, conversation_id)
    try:
        return place_purchase_order(
            db=db,
            conv=conv,
            po_id=po_id,
            payload=payload,
        )
    except OrderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except OrderConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except OrderValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/conversations/{conversation_id}/purchase-orders/{po_id}/payments/simulate",
    response_model=PurchaseOrderResponse,
    status_code=status.HTTP_200_OK,
)
def simulate_conversation_purchase_order_payment(
    conversation_id: uuid.UUID,
    po_id: uuid.UUID,
    payload: SimulatedPaymentRequest,
    db: Session = Depends(get_db),
):
    """
    Module 4: Execute a clearly labelled simulated payment (SUCCESS or FAILED) against a
    PLACED or PAYMENT_FAILED PurchaseOrder.
    """
    conv = _load_conversation_or_404(db, conversation_id)
    try:
        return simulate_purchase_order_payment(
            db=db,
            conv=conv,
            po_id=po_id,
            payload=payload,
        )
    except OrderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except OrderConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except OrderValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/conversations/{conversation_id}/purchase-orders/{po_id}/advance-tracking",
    response_model=PurchaseOrderResponse,
    status_code=status.HTTP_200_OK,
)
def advance_conversation_purchase_order_tracking(
    conversation_id: uuid.UUID,
    po_id: uuid.UUID,
    payload: AdvanceOrderTrackingRequest,
    db: Session = Depends(get_db),
):
    """
    Module 6: Advance post-confirmation simulated fulfillment tracking strictly one step at a time
    (CONFIRMED -> SHIPPED, and SHIPPED -> DELIVERED).
    """
    conv = _load_conversation_or_404(db, conversation_id)
    try:
        return advance_purchase_order_tracking(
            db=db,
            conv=conv,
            po_id=po_id,
            payload=payload,
        )
    except OrderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except OrderConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except OrderValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc



