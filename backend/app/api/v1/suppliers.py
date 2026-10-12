from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from app.core.database import get_db
from app.models import Supplier, SupplierOffer, Product
from app.schemas.supplier import SupplierResponse, OfferResponse

router = APIRouter()

@router.get("/suppliers", response_model=List[SupplierResponse], status_code=status.HTTP_200_OK)
def list_suppliers(
    is_active: Optional[bool] = None,
    db: Session = Depends(get_db)
):
    """Retrieve list of suppliers from database."""
    stmt = select(Supplier).order_by(Supplier.name)
    if is_active is not None:
        stmt = stmt.where(Supplier.is_active == is_active)
    suppliers = db.execute(stmt).scalars().all()
    return suppliers

@router.get("/offers", response_model=List[OfferResponse], status_code=status.HTTP_200_OK)
def list_offers(
    is_active_supplier: Optional[bool] = None,
    db: Session = Depends(get_db)
):
    """Retrieve supplier offers joined with supplier and product details."""
    stmt = (
        select(SupplierOffer)
        .options(joinedload(SupplierOffer.supplier), joinedload(SupplierOffer.product))
        .join(SupplierOffer.supplier)
        .join(SupplierOffer.product)
        .order_by(SupplierOffer.unit_price.asc())
    )
    if is_active_supplier is not None:
        stmt = stmt.where(Supplier.is_active == is_active_supplier)

    offers = db.execute(stmt).scalars().all()
    result = []
    for offer in offers:
        result.append(
            OfferResponse(
                id=offer.id,
                supplier_id=offer.supplier.id,
                supplier_name=offer.supplier.name,
                is_supplier_active=offer.supplier.is_active,
                supplier_rating=offer.supplier.rating,
                supplier_locations=offer.supplier.service_locations or [],
                product_id=offer.product.id,
                product_name=offer.product.name,
                product_category=offer.product.category,
                unit_price=offer.unit_price,
                available_stock=offer.available_stock,
                delivery_days=offer.delivery_days,
                updated_at=offer.updated_at
            )
        )
    return result
