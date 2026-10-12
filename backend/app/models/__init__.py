import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional, List, Any
from sqlalchemy import (
    String, Boolean, Integer, Numeric, Text, DateTime, ForeignKey, UniqueConstraint, func
)
from sqlalchemy.types import JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

class Base(DeclarativeBase):
    pass

class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

# 1. Demo User / Organization
class DemoUser(Base, TimestampMixin):
    __tablename__ = "demo_users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String(50), default="procurement_officer", nullable=False)

    conversations: Mapped[List["Conversation"]] = relationship(back_populates="user")

# 2. Supplier
class Supplier(Base, TimestampMixin):
    __tablename__ = "suppliers"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    service_locations: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 2), default=Decimal("0.00"), nullable=False)
    contact_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    offers: Mapped[List["SupplierOffer"]] = relationship(back_populates="supplier")
    purchase_orders: Mapped[List["PurchaseOrder"]] = relationship(back_populates="supplier")

# 3. Product
class Product(Base, TimestampMixin):
    __tablename__ = "products"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    specifications: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    brand: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    offers: Mapped[List["SupplierOffer"]] = relationship(back_populates="product")

# 4. Supplier Offer
class SupplierOffer(Base):
    __tablename__ = "supplier_offers"
    __table_args__ = (
        UniqueConstraint("supplier_id", "product_id", name="uq_supplier_product"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("suppliers.id"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    available_stock: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    delivery_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    supplier: Mapped["Supplier"] = relationship(back_populates="offers")
    product: Mapped["Product"] = relationship(back_populates="offers")

# 5. Conversation
class Conversation(Base, TimestampMixin):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("demo_users.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), default="New Procurement Conversation", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    user: Mapped[Optional["DemoUser"]] = relationship(back_populates="conversations")
    messages: Mapped[List["Message"]] = relationship(back_populates="conversation")
    procurement_requests: Mapped[List["ProcurementRequest"]] = relationship(back_populates="conversation")

# 6. Message
class Message(Base, TimestampMixin):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # user, assistant, system
    content: Mapped[str] = mapped_column(Text, nullable=False)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")

# 7. Procurement Request
class ProcurementRequest(Base, TimestampMixin):
    __tablename__ = "procurement_requests"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id"), nullable=False)
    raw_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    structured_data: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="DRAFT", nullable=False)

    conversation: Mapped["Conversation"] = relationship(back_populates="procurement_requests")
    recommendation_snapshots: Mapped[List["RecommendationSnapshot"]] = relationship(
        back_populates="procurement_request"
    )
    purchase_orders: Mapped[List["PurchaseOrder"]] = relationship(back_populates="procurement_request")

# 8. Recommendation Snapshot (Entity #8 in Spec Section 6.3)
class RecommendationSnapshot(Base, TimestampMixin):
    __tablename__ = "recommendation_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("procurement_requests.id"), nullable=False
    )
    candidate_evaluations: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    recommended_offer_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("supplier_offers.id", ondelete="SET NULL"), nullable=True
    )
    ranking_rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    user_decision: Mapped[str] = mapped_column(String(50), default="PENDING", nullable=False)  # PENDING, APPROVED, REJECTED, MODIFIED
    decision_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    procurement_request: Mapped["ProcurementRequest"] = relationship(
        back_populates="recommendation_snapshots"
    )

# 9. Purchase Order (Entity #9 in Spec Section 6.3)
class PurchaseOrder(Base, TimestampMixin):
    __tablename__ = "purchase_orders"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    po_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    request_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("procurement_requests.id", ondelete="SET NULL"), nullable=True
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("suppliers.id"), nullable=False)
    snapshot_data: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="DRAFT", nullable=False)

    procurement_request: Mapped[Optional["ProcurementRequest"]] = relationship(
        back_populates="purchase_orders"
    )
    supplier: Mapped["Supplier"] = relationship(back_populates="purchase_orders")
    status_history: Mapped[List["OrderStatusHistory"]] = relationship(back_populates="purchase_order")
    payments: Mapped[List["Payment"]] = relationship(back_populates="purchase_order")

# 10. Order Status History (Entity #10 in Spec Section 6.3)
class OrderStatusHistory(Base, TimestampMixin):
    __tablename__ = "order_status_history"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_orders.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    transition_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="status_history")

# 11. Payment (Entity #11 in Spec Section 6.3)
class Payment(Base, TimestampMixin):
    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_orders.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="INR", nullable=False)
    demo_reference: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="PENDING", nullable=False)  # SUCCESS, FAILED, PENDING

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="payments")

# 12. Document Metadata (Entity #12 in Spec Section 6.3)
class DocumentMetadata(Base, TimestampMixin):
    __tablename__ = "document_metadata"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    related_entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    related_entity_id: Mapped[Optional[uuid.UUID]] = mapped_column(nullable=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
