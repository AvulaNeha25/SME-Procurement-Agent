import sys
import uuid
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import SessionLocal
from app.models import DemoUser, Supplier, Product, SupplierOffer

# Stable Deterministic UUIDs for Sample Records
DEMO_USER_UUID = uuid.UUID("00000000-0000-4000-8000-000000000001")
PROD_CHAIR_UUID = uuid.UUID("11111111-1111-4111-8111-111111111111")

SUPPLIERS_DATA = [
    {
        "id": uuid.UUID("22222222-2222-4222-8222-222222222221"),
        "name": "Apex Office Solutions (Sample)",
        "is_active": True,
        "service_locations": ["Hyderabad", "Secunderabad"],
        "rating": Decimal("4.80"),
        "contact_email": "sales@apexoffice.demo",
        "offer": {
            "id": uuid.UUID("33333333-3333-4333-8333-333333333331"),
            "unit_price": Decimal("6500.00"),
            "available_stock": 100,
            "delivery_days": 4,
        },
    },
    {
        "id": uuid.UUID("22222222-2222-4222-8222-222222222222"),
        "name": "Bharat Ergonomics Pvt Ltd (Sample)",
        "is_active": True,
        "service_locations": ["Hyderabad", "Bengaluru"],
        "rating": Decimal("4.50"),
        "contact_email": "orders@bharatergo.demo",
        "offer": {
            "id": uuid.UUID("33333333-3333-4333-8333-333333333332"),
            "unit_price": Decimal("7200.00"),
            "available_stock": 70,
            "delivery_days": 5,
        },
    },
    {
        "id": uuid.UUID("22222222-2222-4222-8222-222222222223"),
        "name": "QuickSeat Dynamics (Sample - Low Stock)",
        "is_active": True,
        "service_locations": ["Hyderabad"],
        "rating": Decimal("4.90"),
        "contact_email": "info@quickseat.demo",
        "offer": {
            "id": uuid.UUID("33333333-3333-4333-8333-333333333333"),
            "unit_price": Decimal("5900.00"),
            "available_stock": 25,  # Fails 50-unit order requirement
            "delivery_days": 2,
        },
    },
    {
        "id": uuid.UUID("22222222-2222-4222-8222-222222222224"),
        "name": "Royal Comfort Systems (Sample - Over Budget)",
        "is_active": True,
        "service_locations": ["Hyderabad", "Mumbai"],
        "rating": Decimal("4.70"),
        "contact_email": "support@royalcomfort.demo",
        "offer": {
            "id": uuid.UUID("33333333-3333-4333-8333-333333333334"),
            "unit_price": Decimal("9800.00"),  # Exceeds ₹8,000 ceiling
            "available_stock": 150,
            "delivery_days": 3,
        },
    },
    {
        "id": uuid.UUID("22222222-2222-4222-8222-222222222225"),
        "name": "Deccan Furniture Works (Sample - Late Delivery)",
        "is_active": True,
        "service_locations": ["Hyderabad"],
        "rating": Decimal("4.20"),
        "contact_email": "contact@deccanfurniture.demo",
        "offer": {
            "id": uuid.UUID("33333333-3333-4333-8333-333333333335"),
            "unit_price": Decimal("6200.00"),
            "available_stock": 80,
            "delivery_days": 14,  # Exceeds 7-day delivery deadline
        },
    },
    {
        "id": uuid.UUID("22222222-2222-4222-8222-222222222226"),
        "name": "Heritage Woodcrafts (Sample - Inactive)",
        "is_active": False,  # Inactive supplier
        "service_locations": ["Hyderabad"],
        "rating": Decimal("3.80"),
        "contact_email": "legacy@heritagewood.demo",
        "offer": {
            "id": uuid.UUID("33333333-3333-4333-8333-333333333336"),
            "unit_price": Decimal("5000.00"),
            "available_stock": 200,
            "delivery_days": 3,
        },
    },
]

def seed_data(db: Session):
    """Idempotent seed function that verifies stable UUIDs and updates only designated demo rows."""
    # 1. Seed Demo User
    existing_user = db.execute(
        select(DemoUser).where(DemoUser.email == "demo.buyer@smeprocurement.local")
    ).scalar_one_or_none()

    if existing_user:
        if existing_user.id != DEMO_USER_UUID:
            raise RuntimeError(
                f"CONFLICT: DemoUser 'demo.buyer@smeprocurement.local' exists with unexpected ID {existing_user.id}"
            )
        existing_user.name = "Demo Procurement Officer"
        existing_user.role = "procurement_officer"
    else:
        db.add(
            DemoUser(
                id=DEMO_USER_UUID,
                name="Demo Procurement Officer",
                email="demo.buyer@smeprocurement.local",
                role="procurement_officer"
            )
        )

    # 2. Seed Canonical Product
    product_name = "Ergonomic High-Back Mesh Office Chair"
    existing_product = db.execute(
        select(Product).where(Product.name == product_name)
    ).scalar_one_or_none()

    if existing_product:
        if existing_product.id != PROD_CHAIR_UUID:
            raise RuntimeError(
                f"CONFLICT: Product '{product_name}' exists with unexpected ID {existing_product.id}"
            )
        existing_product.category = "Office Furniture"
        existing_product.brand = "WorkPro"
        existing_product.specifications = {
            "material": "Breathable Mesh",
            "lumbar_support": True,
            "adjustable_arms": True,
            "warranty_years": 3
        }
    else:
        db.add(
            Product(
                id=PROD_CHAIR_UUID,
                name=product_name,
                category="Office Furniture",
                brand="WorkPro",
                specifications={
                    "material": "Breathable Mesh",
                    "lumbar_support": True,
                    "adjustable_arms": True,
                    "warranty_years": 3
                }
            )
        )

    db.flush()

    # 3. Seed Suppliers and Offers
    for s_data in SUPPLIERS_DATA:
        existing_supp = db.execute(
            select(Supplier).where(Supplier.name == s_data["name"])
        ).scalar_one_or_none()

        if existing_supp:
            if existing_supp.id != s_data["id"]:
                raise RuntimeError(
                    f"CONFLICT: Supplier '{s_data['name']}' exists with unexpected ID {existing_supp.id}"
                )
            existing_supp.is_active = s_data["is_active"]
            existing_supp.service_locations = s_data["service_locations"]
            existing_supp.rating = s_data["rating"]
            existing_supp.contact_email = s_data["contact_email"]
        else:
            db.add(
                Supplier(
                    id=s_data["id"],
                    name=s_data["name"],
                    is_active=s_data["is_active"],
                    service_locations=s_data["service_locations"],
                    rating=s_data["rating"],
                    contact_email=s_data["contact_email"]
                )
            )

        db.flush()

        # Check offer by (supplier_id, product_id)
        offer_meta = s_data["offer"]
        existing_offer = db.execute(
            select(SupplierOffer).where(
                SupplierOffer.supplier_id == s_data["id"],
                SupplierOffer.product_id == PROD_CHAIR_UUID
            )
        ).scalar_one_or_none()

        if existing_offer:
            if existing_offer.id != offer_meta["id"]:
                raise RuntimeError(
                    f"CONFLICT: Offer for supplier '{s_data['name']}' has unexpected ID {existing_offer.id}"
                )
            existing_offer.unit_price = offer_meta["unit_price"]
            existing_offer.available_stock = offer_meta["available_stock"]
            existing_offer.delivery_days = offer_meta["delivery_days"]
        else:
            db.add(
                SupplierOffer(
                    id=offer_meta["id"],
                    supplier_id=s_data["id"],
                    product_id=PROD_CHAIR_UUID,
                    unit_price=offer_meta["unit_price"],
                    available_stock=offer_meta["available_stock"],
                    delivery_days=offer_meta["delivery_days"]
                )
            )

    db.commit()

def run_seeder():
    print("Running deterministic sample data seeder...")
    with SessionLocal() as session:
        try:
            seed_data(session)
            print("SUCCESS: Deterministic sample data seeded cleanly (1 DemoUser, 1 Product, 6 Suppliers, 6 Offers).")
        except Exception as e:
            session.rollback()
            print(f"ERROR during seeding: {e}", file=sys.stderr)
            sys.exit(1)

if __name__ == "__main__":
    run_seeder()
