import httpx
from pydantic import ValidationError

from app.config import BACKEND_URL, HTTP_TIMEOUT_SECONDS
from app.schemas.cart import (
    CartItem,
    CartSummary,
    ShippingAddress,
    PendingOrderSummary,
)

_FREE_SHIPPING_THRESHOLD = 499.0
_STANDARD_SHIPPING_FEE = 49.0


def _auth_required() -> dict:
    return {
        "success": False,
        "error_code": "AUTHENTICATION_REQUIRED",
        "message": "An authenticated user is required for cart operations.",
    }


def _parse_cart_item(item: dict) -> CartItem:
    variant = item["variant"]
    product = variant["product"]
    images = product.get("images") or []
    return CartItem(
        variant_id=variant["id"],
        quantity=item["quantity"],
        product_name=product["name"],
        color=variant["color"],
        size=variant["size"],
        unit_price=float(variant["price"]),
        line_total=float(variant["price"]) * item["quantity"],
        image_url=images[0]["imageUrl"] if images else None,
    )


async def add_to_cart(
    variant_id: str,
    quantity: int,
    access_token: str | None = None,
) -> dict:
    if not access_token:
        return _auth_required()

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        response = await client.post(
            f"{BACKEND_URL}/api/v1/cart",
            json={"variantId": variant_id, "quantity": quantity},
            cookies={"accessToken": access_token},
        )

    if response.status_code == 404:
        return {
            "success": False,
            "error_code": "NOT_FOUND",
            "message": response.json().get("message", "Variant not found."),
        }
    if response.status_code == 400:
        return {
            "success": False,
            "error_code": "INVALID_REQUEST",
            "message": response.json().get("message", "Invalid request."),
        }

    response.raise_for_status()
    data = response.json()["data"]

    # Cart created for the first time — items are nested under cartItems.
    # Subsequent adds return the CartItem directly.
    raw_item = data["cartItems"][0] if "cartItems" in data else data
    item = _parse_cart_item(raw_item)

    return {
        "success": True,
        "item": item.model_dump(),
        "message": (
            f"Added {quantity}× {item.product_name} "
            f"({item.color}, {item.size}) to cart."
        ),
    }


async def get_cart(access_token: str | None = None) -> dict:
    if not access_token:
        return _auth_required()

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        response = await client.get(
            f"{BACKEND_URL}/api/v1/cart",
            cookies={"accessToken": access_token},
        )

    response.raise_for_status()
    data = response.json()["data"]

    items = [_parse_cart_item(raw) for raw in data.get("cartItems", [])]
    summary = CartSummary(
        items=items,
        total_items=data.get("totalItems", 0),
        subtotal=float(data.get("subtotal", 0.0)),
    )
    return summary.model_dump()


async def prepare_checkout_order(
    full_name: str,
    phone: str,
    address_line1: str,
    city: str,
    state: str,
    postal_code: str,
    country: str = "India",
    address_line2: str | None = None,
    coupon_code: str | None = None,
    access_token: str | None = None,
) -> dict:
    """Validate address + live cart and return a pending order summary.

    Does NOT place or charge an order. The user must complete payment
    through the store's checkout flow.
    """
    if not access_token:
        return _auth_required()

    try:
        shipping = ShippingAddress(
            full_name=full_name,
            phone=phone,
            address_line1=address_line1,
            address_line2=address_line2,
            city=city,
            state=state,
            postal_code=postal_code,
            country=country,
        )
    except ValidationError as exc:
        return {
            "success": False,
            "error_code": "INVALID_ADDRESS",
            "message": exc.errors()[0]["msg"],
        }

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        response = await client.get(
            f"{BACKEND_URL}/api/v1/cart",
            cookies={"accessToken": access_token},
        )

    response.raise_for_status()
    data = response.json()["data"]

    raw_items = data.get("cartItems", [])
    if not raw_items:
        return {
            "success": False,
            "error_code": "EMPTY_CART",
            "message": "The cart is empty. Add items before checking out.",
        }

    items = [_parse_cart_item(raw) for raw in raw_items]
    subtotal = sum(i.line_total for i in items)
    shipping_fee = (
        0.0 if subtotal >= _FREE_SHIPPING_THRESHOLD else _STANDARD_SHIPPING_FEE
    )
    total_items = sum(i.quantity for i in items)

    summary = PendingOrderSummary(
        items=items,
        total_items=total_items,
        subtotal=round(subtotal, 2),
        shipping_fee=shipping_fee,
        total=round(subtotal + shipping_fee, 2),
        shipping_address=shipping,
        coupon_code=coupon_code.upper() if coupon_code else None,
    )
    return {"success": True, **summary.model_dump()}
