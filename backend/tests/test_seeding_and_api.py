import uuid
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.models import Supplier, Product, SupplierOffer, DemoUser
from app.scripts.seed_sample_data import seed_data, SUPPLIERS_DATA, PROD_CHAIR_UUID

def test_seed_idempotency_and_preservation_of_unrelated_records(db_session: Session):
    """Verify running seed_data twice produces no duplicates and preserves unrelated records."""
    # Insert an unrelated custom supplier first
    unrelated_supplier = Supplier(
        name="Unrelated Custom Vendor Pvt Ltd",
        is_active=True,
        service_locations=["Chennai"],
        rating=Decimal("4.10")
    )
    db_session.add(unrelated_supplier)
    db_session.commit()

    # First seed run
    seed_data(db_session)

    supp_count_1 = db_session.execute(select(func.count(Supplier.id))).scalar_one()
    offer_count_1 = db_session.execute(select(func.count(SupplierOffer.id))).scalar_one()
    prod_count_1 = db_session.execute(select(func.count(Product.id))).scalar_one()
    user_count_1 = db_session.execute(select(func.count(DemoUser.id))).scalar_one()

    assert supp_count_1 == 7  # 6 seeded + 1 unrelated
    assert offer_count_1 == 6
    assert prod_count_1 == 1
    assert user_count_1 == 1

    # Second seed run (must be idempotent)
    seed_data(db_session)

    supp_count_2 = db_session.execute(select(func.count(Supplier.id))).scalar_one()
    offer_count_2 = db_session.execute(select(func.count(SupplierOffer.id))).scalar_one()
    prod_count_2 = db_session.execute(select(func.count(Product.id))).scalar_one()
    user_count_2 = db_session.execute(select(func.count(DemoUser.id))).scalar_one()

    assert supp_count_2 == 7
    assert offer_count_2 == 6
    assert prod_count_2 == 1
    assert user_count_2 == 1

    # Verify unrelated record is still intact
    unrelated_check = db_session.execute(
        select(Supplier).where(Supplier.name == "Unrelated Custom Vendor Pvt Ltd")
    ).scalar_one_or_none()
    assert unrelated_check is not None

def test_seed_halts_on_conflicting_uuid(db_session: Session):
    """Verify seeder halts if a demo supplier name exists with a different unexpected UUID."""
    conflicting_supplier = Supplier(
        id=uuid.uuid4(),  # Unexpected random UUID
        name=SUPPLIERS_DATA[0]["name"],
        is_active=True,
        rating=Decimal("3.00")
    )
    db_session.add(conflicting_supplier)
    db_session.commit()

    with pytest.raises(RuntimeError, match="CONFLICT"):
        seed_data(db_session)
    db_session.rollback()

def test_suppliers_and_offers_api_endpoints(client: TestClient, db_session: Session):
    """Verify GET /api/v1/suppliers and GET /api/v1/offers return seeded scenarios accurately."""
    seed_data(db_session)

    res_supp = client.get("/api/v1/suppliers")
    assert res_supp.status_code == 200
    suppliers = res_supp.json()
    assert len(suppliers) == 6

    # Filter active only
    res_active = client.get("/api/v1/suppliers?is_active=true")
    assert res_active.status_code == 200
    assert len(res_active.json()) == 5

    res_offers = client.get("/api/v1/offers")
    assert res_offers.status_code == 200
    offers = res_offers.json()
    assert len(offers) == 6

    # Check fields of first offer (sorted by price asc -> Heritage Woodcrafts at 5000.00)
    first = offers[0]
    assert first["product_id"] == str(PROD_CHAIR_UUID)
    assert Decimal(str(first["unit_price"])) == Decimal("5000.00")
    assert first["is_supplier_active"] is False
