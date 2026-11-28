import re
from pydantic import BaseModel, Field, field_validator


class CartItem(BaseModel):
    variant_id: str
    quantity: int
    product_name: str
    color: str
    size: str
    unit_price: float
    line_total: float
    image_url: str | None = None


class CartSummary(BaseModel):
    items: list[CartItem]
    total_items: int
    subtotal: float


class ShippingAddress(BaseModel):
    full_name: str
    phone: str
    address_line1: str
    address_line2: str | None = None
    city: str
    state: str
    postal_code: str
    country: str = "India"

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        if not re.match(r"^[6-9]\d{9}$", v):
            raise ValueError(
                "Phone must be a 10-digit Indian mobile number starting with 6–9."
            )
        return v

    @field_validator("postal_code")
    @classmethod
    def validate_postal_code(cls, v: str) -> str:
        if not re.match(r"^\d{6}$", v):
            raise ValueError("Postal code must be exactly 6 digits.")
        return v


class PendingOrderSummary(BaseModel):
    items: list[CartItem]
    total_items: int
    subtotal: float
    shipping_fee: float
    total: float
    shipping_address: ShippingAddress
    coupon_code: str | None = None


# ── LLM tool request schemas ──────────────────────────────────────────────────

class AddToCartRequest(BaseModel):
    variant_id: str
    quantity: int = Field(default=1, ge=1)


class PrepareCheckoutRequest(BaseModel):
    full_name: str
    phone: str
    address_line1: str
    city: str
    state: str
    postal_code: str
    country: str = "India"
    address_line2: str | None = None
    coupon_code: str | None = None
