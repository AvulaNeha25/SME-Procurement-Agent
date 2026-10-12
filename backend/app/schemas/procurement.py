import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

class FieldProvenance(str, Enum):
    EXPLICIT = "EXPLICIT"
    INFERRED = "INFERRED"
    MISSING = "MISSING"
    AMBIGUOUS = "AMBIGUOUS"
    USER_CONFIRMED = "USER_CONFIRMED"

class PriorityFocus(str, Enum):
    PRICE = "price"
    DELIVERY_SPEED = "delivery_speed"
    QUALITY = "quality"
    BALANCED = "balanced"

class RequestLifecycleStatus(str, Enum):
    DRAFT = "DRAFT"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    CONFIRMED = "CONFIRMED"

class LLMCandidateExtraction(BaseModel):
    """Schema for validating candidate fields extracted by the local Ollama LLM."""
    item_name: Optional[str] = None
    category: Optional[str] = None
    quantity: Optional[int] = None
    max_unit_price: Optional[Decimal] = None
    total_budget: Optional[Decimal] = None
    currency: str = "INR"
    delivery_location: Optional[str] = None
    delivery_deadline_days: Optional[int] = None
    specifications: Dict[str, Any] = Field(default_factory=dict)
    brand_preference: Optional[str] = None
    minimum_supplier_rating: Optional[Decimal] = None
    supplier_preferences: Optional[str] = None
    priority_focus: Optional[str] = None
    cleared_fields: List[str] = Field(default_factory=list)
    ambiguous_notes: List[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="ignore")

    @field_validator("item_name", "category", "delivery_location", "brand_preference", "supplier_preferences", mode="before")
    @classmethod
    def clean_empty_strings(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        s = str(v).strip()
        if not s or s.lower() in {"null", "none", "n/a", "unknown", "unspecified"}:
            return None
        return s

    @field_validator("quantity", "delivery_deadline_days", mode="before")
    @classmethod
    def validate_positive_integers(cls, v: Any) -> Optional[int]:
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            return None
        try:
            iv = int(float(str(v).strip()))
            return iv if iv > 0 else None
        except (ValueError, TypeError):
            return None

    @field_validator("max_unit_price", "total_budget", mode="before")
    @classmethod
    def validate_positive_amounts(cls, v: Any) -> Optional[Decimal]:
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            return None
        try:
            cleaned = str(v).replace("₹", "").replace("INR", "").replace("Rs.", "").replace("Rs", "").replace(",", "").strip()
            if not cleaned or cleaned.lower() in {"null", "none"}:
                return None
            dv = Decimal(cleaned)
            return dv.quantize(Decimal("0.01")) if dv > Decimal("0") else None
        except Exception:
            return None

    @field_validator("minimum_supplier_rating", mode="before")
    @classmethod
    def validate_rating_range(cls, v: Any) -> Optional[Decimal]:
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            return None
        try:
            dv = Decimal(str(v).strip())
            if Decimal("0") < dv <= Decimal("5"):
                return dv.quantize(Decimal("0.01"))
            return None
        except Exception:
            return None

    @field_validator("specifications", mode="before")
    @classmethod
    def validate_specs_dict(cls, v: Any) -> Dict[str, Any]:
        if isinstance(v, dict):
            return {
                str(k).strip(): val
                for k, val in v.items()
                if val is not None and str(val).strip().lower() not in {"", "null", "none"}
            }
        return {}

class StructuredRequirementState(BaseModel):
    """Authoritative validated procurement requirement state persisted in ProcurementRequest.structured_data."""
    item_name: Optional[str] = None
    category: Optional[str] = None
    quantity: Optional[int] = None
    max_unit_price: Optional[Decimal] = None
    total_budget: Optional[Decimal] = None
    currency: str = "INR"
    delivery_location: Optional[str] = None
    delivery_deadline_days: Optional[int] = None
    specifications: Dict[str, Any] = Field(default_factory=dict)
    brand_preference: Optional[str] = None
    minimum_supplier_rating: Optional[Decimal] = None
    supplier_preferences: Optional[str] = None
    priority_focus: str = PriorityFocus.BALANCED.value
    field_provenance: Dict[str, str] = Field(default_factory=dict)
    missing_fields: List[str] = Field(default_factory=list)
    ambiguous_fields: List[str] = Field(default_factory=list)
    clarification_questions: List[str] = Field(default_factory=list)
    is_complete_for_review: bool = False
    confirmed_at: Optional[str] = None
    last_llm_error: Optional[str] = None

class RequirementManualUpdateRequest(BaseModel):
    """Schema for user review/edit form submissions (PUT /requirements)."""
    item_name: Optional[str] = None
    category: Optional[str] = None
    quantity: Optional[int] = None
    max_unit_price: Optional[Decimal] = None
    total_budget: Optional[Decimal] = None
    currency: str = "INR"
    delivery_location: Optional[str] = None
    delivery_deadline_days: Optional[int] = None
    specifications: Dict[str, Any] = Field(default_factory=dict)
    brand_preference: Optional[str] = None
    minimum_supplier_rating: Optional[Decimal] = None
    supplier_preferences: Optional[str] = None
    priority_focus: Optional[str] = PriorityFocus.BALANCED.value

    @field_validator("quantity", "delivery_deadline_days")
    @classmethod
    def check_positive_int(cls, v: Optional[int], info) -> Optional[int]:
        if v is not None and v <= 0:
            raise ValueError(f"{info.field_name} must be greater than 0")
        return v

    @field_validator("max_unit_price", "total_budget")
    @classmethod
    def check_non_negative_decimal(cls, v: Optional[Decimal], info) -> Optional[Decimal]:
        if v is not None and v <= Decimal("0"):
            raise ValueError(f"{info.field_name} must be greater than 0")
        return v

    @field_validator("minimum_supplier_rating")
    @classmethod
    def check_rating_bounds(cls, v: Optional[Decimal]) -> Optional[Decimal]:
        if v is not None and (v <= Decimal("0") or v > Decimal("5.0")):
            raise ValueError("minimum_supplier_rating must be between 0.1 and 5.0")
        return v

class CreateConversationRequest(BaseModel):
    title: Optional[str] = None
    initial_message: Optional[str] = None

class SendMessageRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)

class MessageResponse(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ProcurementRequestResponse(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    raw_prompt: str
    structured_data: Dict[str, Any]
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ConversationSummaryResponse(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime
    latest_request_status: str = "DRAFT"
    item_summary: Optional[str] = None
    has_purchase_order: bool = False
    latest_po_number: Optional[str] = None
    latest_po_status: Optional[str] = None

class EligibilityStatus(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    PARTIALLY_ELIGIBLE = "PARTIALLY_ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"

class ScoreBreakdown(BaseModel):
    price_score: float
    delivery_score: float
    quality_score: float
    composite_score: float

class CandidateOfferEvaluation(BaseModel):
    offer_id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    is_supplier_active: bool
    supplier_rating: Decimal
    supplier_locations: List[str] = Field(default_factory=list)
    product_id: uuid.UUID
    product_name: str
    product_category: str
    product_brand: Optional[str] = None
    product_specifications: Dict[str, Any] = Field(default_factory=dict)
    unit_price: Decimal
    requested_quantity: int
    total_price: Decimal
    available_stock: int
    delivery_days: int
    eligibility_status: str
    is_eligible: bool
    failure_reasons: List[str] = Field(default_factory=list)
    passed_checks: List[str] = Field(default_factory=list)
    rank: Optional[int] = None
    score_breakdown: Optional[ScoreBreakdown] = None
    is_recommended: bool = False

class EvaluateRecommendationsRequest(BaseModel):
    use_llm_explanation: bool = True

class RecommendationSnapshotResponse(BaseModel):
    id: uuid.UUID
    request_id: uuid.UUID
    conversation_id: uuid.UUID
    created_at: datetime
    request_status: str
    is_stale: bool = False
    stale_reason: Optional[str] = None
    priority_focus: str
    total_candidates_evaluated: int
    eligible_count: int
    partially_eligible_count: int
    ineligible_count: int
    recommended_offer_id: Optional[uuid.UUID] = None
    recommended_offer: Optional[CandidateOfferEvaluation] = None
    candidate_evaluations: List[CandidateOfferEvaluation] = Field(default_factory=list)
    ranking_rationale: str
    explanation_source: str = "deterministic"
    user_decision: str = "PENDING"
    decision_at: Optional[datetime] = None
    requirement_snapshot: Dict[str, Any] = Field(default_factory=dict)

class RecommendationDecisionType(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    MODIFIED = "MODIFIED"


class PurchaseOrderStatus(str, Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    PAYMENT_FAILED = "PAYMENT_FAILED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class PaymentStatus(str, Enum):
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class RecommendationDecisionRequest(BaseModel):
    decision: RecommendationDecisionType
    selected_offer_id: Optional[uuid.UUID] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class PlacePurchaseOrderRequest(BaseModel):
    confirm_order_placement: bool = False
    placement_notes: Optional[str] = Field(default=None, max_length=500)


class SimulatedPaymentRequest(BaseModel):
    simulated_outcome: str = Field(..., pattern="^(SUCCESS|FAILED)$")
    payment_method: str = Field(
        default="Simulated NEFT / Corporate Bank Transfer",
        min_length=3,
        max_length=80,
    )
    failure_reason: Optional[str] = Field(default=None, max_length=200)


class OrderStatusHistoryResponse(BaseModel):
    id: uuid.UUID
    purchase_order_id: uuid.UUID
    status: str
    transition_reason: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PaymentResponse(BaseModel):
    id: uuid.UUID
    purchase_order_id: uuid.UUID
    amount: Decimal
    currency: str
    demo_reference: str
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PurchaseOrderResponse(BaseModel):
    id: uuid.UUID
    po_number: str
    request_id: Optional[uuid.UUID] = None
    conversation_id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    status: str
    total_amount: Decimal
    currency: str = "INR"
    created_at: datetime
    snapshot_data: Dict[str, Any] = Field(default_factory=dict)
    status_history: List[OrderStatusHistoryResponse] = Field(default_factory=list)
    payments: List[PaymentResponse] = Field(default_factory=list)


class ConversationDetailResponse(BaseModel):
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    title: str
    created_at: datetime
    updated_at: datetime
    messages: List[MessageResponse] = Field(default_factory=list)
    procurement_request: Optional[ProcurementRequestResponse] = None
    latest_recommendation: Optional[RecommendationSnapshotResponse] = None
    latest_purchase_order: Optional[PurchaseOrderResponse] = None


class OllamaStatusResponse(BaseModel):
    available: bool
    base_url: str
    configured_model: str
    model_present: bool
    error: Optional[str] = None


class AdvanceOrderTrackingRequest(BaseModel):
    target_status: str = Field(..., pattern="^(SHIPPED|DELIVERED)$")
    tracking_notes: Optional[str] = Field(default=None, max_length=300)


class ProcurementHistoryEntryResponse(BaseModel):
    conversation_id: uuid.UUID
    conversation_title: str
    conversation_created_at: datetime
    conversation_updated_at: datetime
    request_id: Optional[uuid.UUID] = None
    request_status: str = "DRAFT"
    item_name: Optional[str] = None
    category: Optional[str] = None
    quantity: Optional[int] = None
    delivery_location: Optional[str] = None
    delivery_deadline_days: Optional[int] = None
    priority_focus: Optional[str] = None
    recommendation_decision: Optional[str] = None
    purchase_order_id: Optional[uuid.UUID] = None
    po_number: Optional[str] = None
    po_status: Optional[str] = None
    supplier_name: Optional[str] = None
    total_amount: Optional[Decimal] = None
    currency: str = "INR"
    latest_payment_status: Optional[str] = None
    latest_payment_reference: Optional[str] = None
    payment_attempts_count: int = 0
    status_history_count: int = 0
    status_timeline_summary: List[str] = Field(default_factory=list)
    approved_at: Optional[str] = None
    placed_at: Optional[str] = None
    confirmed_at: Optional[str] = None
    shipped_at: Optional[str] = None
    delivered_at: Optional[str] = None


class ProcurementHistoryListResponse(BaseModel):
    total_conversations: int = 0
    total_purchase_orders: int = 0
    entries: List[ProcurementHistoryEntryResponse] = Field(default_factory=list)


