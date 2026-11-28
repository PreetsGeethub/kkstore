import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.tools.cart import add_to_cart, get_cart, prepare_checkout_order


# ── helpers ───────────────────────────────────────────────────────────────────

def _mock_response(status_code: int, payload: dict) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    resp.raise_for_status = MagicMock()
    return resp


def _mock_client(response: MagicMock) -> AsyncMock:
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.post.return_value = response
    client.get.return_value = response
    return client


_VARIANT = {
    "id": "variant-1",
    "color": "Gold",
    "size": "M",
    "price": "349.00",
    "stock": 10,
    "product": {
        "id": "prod-1",
        "name": "Aria Necklace",
        "slug": "aria-necklace",
        "status": True,
        "images": [{"imageUrl": "https://example.com/img.jpg"}],
    },
}

_CART_ITEM = {"id": "ci-1", "cartId": "cart-1", "variantId": "variant-1", "quantity": 2, "variant": _VARIANT}

_CART_PAYLOAD = {
    "data": {
        "cartItems": [_CART_ITEM],
        "totalItems": 2,
        "subtotal": 698.0,
    }
}

_SHIPPING = dict(
    full_name="Priya Sharma",
    phone="9876543210",
    address_line1="12 MG Road",
    city="Mumbai",
    state="Maharashtra",
    postal_code="400001",
)


# ── add_to_cart ───────────────────────────────────────────────────────────────

def test_add_to_cart_returns_auth_error_without_token():
    async def run():
        return await add_to_cart("variant-1", 1, access_token=None)

    result = asyncio.run(run())
    assert result["success"] is False
    assert result["error_code"] == "AUTHENTICATION_REQUIRED"


def test_add_to_cart_returns_not_found_on_404():
    async def run():
        resp = _mock_response(404, {"message": "Variant not found."})
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await add_to_cart("bad-id", 1, access_token="tok")

    result = asyncio.run(run())
    assert result["success"] is False
    assert result["error_code"] == "NOT_FOUND"


def test_add_to_cart_returns_invalid_request_on_400():
    async def run():
        resp = _mock_response(400, {"message": "Quantity exceeds available stock."})
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await add_to_cart("variant-1", 999, access_token="tok")

    result = asyncio.run(run())
    assert result["success"] is False
    assert result["error_code"] == "INVALID_REQUEST"


def test_add_to_cart_new_cart_response():
    """When the cart is created for the first time the backend wraps the item
    inside a cartItems array."""
    async def run():
        payload = {
            "data": {
                "id": "cart-1",
                "userId": "user-1",
                "cartItems": [_CART_ITEM],
            }
        }
        resp = _mock_response(201, payload)
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await add_to_cart("variant-1", 2, access_token="tok")

    result = asyncio.run(run())
    assert result["success"] is True
    assert result["item"]["product_name"] == "Aria Necklace"
    assert result["item"]["quantity"] == 2
    assert result["item"]["line_total"] == pytest.approx(698.0)


def test_add_to_cart_existing_cart_response():
    """When the cart already exists the backend returns a single CartItem."""
    async def run():
        resp = _mock_response(200, {"data": _CART_ITEM})
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await add_to_cart("variant-1", 2, access_token="tok")

    result = asyncio.run(run())
    assert result["success"] is True
    assert result["item"]["color"] == "Gold"


# ── get_cart ──────────────────────────────────────────────────────────────────

def test_get_cart_returns_auth_error_without_token():
    async def run():
        return await get_cart(access_token=None)

    result = asyncio.run(run())
    assert result["success"] is False
    assert result["error_code"] == "AUTHENTICATION_REQUIRED"


def test_get_cart_returns_summary():
    async def run():
        resp = _mock_response(200, _CART_PAYLOAD)
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await get_cart(access_token="tok")

    result = asyncio.run(run())
    assert result["total_items"] == 2
    assert result["subtotal"] == pytest.approx(698.0)
    assert len(result["items"]) == 1
    assert result["items"][0]["product_name"] == "Aria Necklace"
    assert result["items"][0]["image_url"] == "https://example.com/img.jpg"


def test_get_cart_returns_empty_summary_when_no_items():
    async def run():
        resp = _mock_response(200, {"data": {"cartItems": [], "totalItems": 0, "subtotal": 0}})
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await get_cart(access_token="tok")

    result = asyncio.run(run())
    assert result["items"] == []
    assert result["total_items"] == 0
    assert result["subtotal"] == 0.0


# ── prepare_checkout_order ────────────────────────────────────────────────────

def test_prepare_checkout_returns_auth_error_without_token():
    async def run():
        return await prepare_checkout_order(**_SHIPPING, access_token=None)

    result = asyncio.run(run())
    assert result["success"] is False
    assert result["error_code"] == "AUTHENTICATION_REQUIRED"


def test_prepare_checkout_rejects_invalid_phone():
    async def run():
        return await prepare_checkout_order(
            **{**_SHIPPING, "phone": "1234567890"},
            access_token="tok",
        )

    result = asyncio.run(run())
    assert result["success"] is False
    assert result["error_code"] == "INVALID_ADDRESS"
    assert "10-digit" in result["message"]


def test_prepare_checkout_rejects_invalid_postal_code():
    async def run():
        return await prepare_checkout_order(
            **{**_SHIPPING, "postal_code": "40001"},
            access_token="tok",
        )

    result = asyncio.run(run())
    assert result["success"] is False
    assert result["error_code"] == "INVALID_ADDRESS"


def test_prepare_checkout_returns_empty_cart_error():
    async def run():
        resp = _mock_response(200, {"data": {"cartItems": [], "totalItems": 0, "subtotal": 0}})
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await prepare_checkout_order(**_SHIPPING, access_token="tok")

    result = asyncio.run(run())
    assert result["success"] is False
    assert result["error_code"] == "EMPTY_CART"


def test_prepare_checkout_free_shipping_above_threshold():
    """Subtotal >= ₹499 → shipping fee is 0."""
    async def run():
        resp = _mock_response(200, _CART_PAYLOAD)  # subtotal = 698
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await prepare_checkout_order(**_SHIPPING, access_token="tok")

    result = asyncio.run(run())
    assert result["success"] is True
    assert result["shipping_fee"] == 0.0
    assert result["total"] == pytest.approx(698.0)
    assert result["shipping_address"]["city"] == "Mumbai"


def test_prepare_checkout_paid_shipping_below_threshold():
    """Subtotal < ₹499 → shipping fee is ₹49."""
    async def run():
        cheap_item = {**_CART_ITEM, "quantity": 1}
        cheap_variant = {**_VARIANT, "price": "299.00"}
        cheap_item = {**cheap_item, "variant": cheap_variant}
        payload = {"data": {"cartItems": [cheap_item], "totalItems": 1, "subtotal": 299.0}}
        resp = _mock_response(200, payload)
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await prepare_checkout_order(**_SHIPPING, access_token="tok")

    result = asyncio.run(run())
    assert result["success"] is True
    assert result["shipping_fee"] == 49.0
    assert result["total"] == pytest.approx(348.0)


def test_prepare_checkout_uppercases_coupon_code():
    async def run():
        resp = _mock_response(200, _CART_PAYLOAD)
        client = _mock_client(resp)
        with patch("app.tools.cart.httpx.AsyncClient", return_value=client):
            return await prepare_checkout_order(**_SHIPPING, coupon_code="save10", access_token="tok")

    result = asyncio.run(run())
    assert result["coupon_code"] == "SAVE10"
