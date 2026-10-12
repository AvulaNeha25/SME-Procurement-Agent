import uuid
from datetime import datetime
from decimal import Decimal
from typing import List, Optional, Any
from pydantic import BaseModel, ConfigDict

class SupplierResponse(BaseModel):
    id: uuid.UUID
    name: str
    is_active: bool
    service_locations: List[str]
    rating: Decimal
    contact_email: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class OfferResponse(BaseModel):
    id: uuid.UUID
    supplier_id: uuid.UUID
    supplier_name: str
    is_supplier_active: bool
    supplier_rating: Decimal
    supplier_locations: List[str]
    product_id: uuid.UUID
    product_name: str
    product_category: str
    unit_price: Decimal
    available_stock: int
    delivery_days: int
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
