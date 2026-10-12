from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Base,
    DemoUser,
    Supplier,
    Product,
    SupplierOffer,
    Conversation,
    Message,
    ProcurementRequest,
    RecommendationSnapshot,
    PurchaseOrder,
    OrderStatusHistory,
    Payment,
    DocumentMetadata,
)

def test_all_twelve_entities_registered():
    """Verify all 12 domain entities from Version 2.0 specification are registered in metadata."""
    expected_tables = {
        "demo_users",
        "suppliers",
        "products",
        "supplier_offers",
        "conversations",
        "messages",
        "procurement_requests",
        "recommendation_snapshots",
        "purchase_orders",
        "order_status_history",
        "payments",
        "document_metadata",
    }
    actual_tables = set(Base.metadata.tables.keys())
    assert actual_tables == expected_tables

def test_purchase_order_default_status_is_draft(db_session: Session):
    """Issue A verification: PurchaseOrder default status must be DRAFT, not PLACED."""
    supp = Supplier(name="Test Supplier", is_active=True, rating=Decimal("4.50"))
    db_session.add(supp)
    db_session.flush()

    po = PurchaseOrder(
        po_number="PO-2026-0001",
        supplier_id=supp.id,
        snapshot_data={"item": "Chair", "qty": 10},
        total_amount=Decimal("65000.00"),
    )
    db_session.add(po)
    db_session.commit()
    db_session.refresh(po)

    assert po.status == "DRAFT"

def test_purchase_order_to_procurement_request_traceability(db_session: Session):
    """Issue B verification: PurchaseOrder links to ProcurementRequest and Conversation with safe traceability."""
    user = DemoUser(name="Buyer", email="buyer@example.com")
    supp = Supplier(name="Trace Supplier", is_active=True, rating=Decimal("4.20"))
    db_session.add_all([user, supp])
    db_session.flush()

    conv = Conversation(user_id=user.id, title="Office Chairs Request")
    db_session.add(conv)
    db_session.flush()

    req = ProcurementRequest(
        conversation_id=conv.id,
        raw_prompt="Need 50 office chairs under 8000",
        structured_data={"quantity": 50, "max_unit_price": 8000},
        status="CONFIRMED",
    )
    db_session.add(req)
    db_session.flush()

    po = PurchaseOrder(
        po_number="PO-2026-0002",
        request_id=req.id,
        supplier_id=supp.id,
        snapshot_data={"product": "Ergonomic Chair", "qty": 50, "unit_price": 6500},
        total_amount=Decimal("325000.00"),
    )
    db_session.add(po)
    db_session.commit()
    db_session.refresh(po)

    # Trace from PO -> Request -> Conversation -> User
    assert po.request_id == req.id
    assert po.procurement_request is not None
    assert po.procurement_request.raw_prompt == "Need 50 office chairs under 8000"
    assert po.procurement_request.conversation.title == "Office Chairs Request"
    assert po.snapshot_data["qty"] == 50

def test_duplicate_supplier_product_offer_rejected(db_session: Session):
    """Verify multiple suppliers can offer the same product, but duplicate (supplier_id, product_id) is rejected."""
    s1 = Supplier(name="Supplier One", is_active=True)
    s2 = Supplier(name="Supplier Two", is_active=True)
    prod = Product(name="Canonical Mesh Chair", category="Furniture")
    db_session.add_all([s1, s2, prod])
    db_session.flush()

    # Both s1 and s2 can offer the same product
    o1 = SupplierOffer(supplier_id=s1.id, product_id=prod.id, unit_price=Decimal("6000.00"), available_stock=50, delivery_days=4)
    o2 = SupplierOffer(supplier_id=s2.id, product_id=prod.id, unit_price=Decimal("6500.00"), available_stock=40, delivery_days=5)
    db_session.add_all([o1, o2])
    db_session.commit()

    # Adding a second offer for (s1, prod) must violate unique constraint uq_supplier_product
    o1_dup = SupplierOffer(supplier_id=s1.id, product_id=prod.id, unit_price=Decimal("5800.00"), available_stock=30, delivery_days=3)
    db_session.add(o1_dup)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
