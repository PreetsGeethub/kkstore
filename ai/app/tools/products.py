import httpx
import asyncio
import random
from app.circuit_breaker import CircuitBreaker
from app.config import BACKEND_URL, HTTP_TIMEOUT_SECONDS
from app.schemas.product import (
    ProductDetails,
    ProductSearchItem,
    ProductSearchResult,
)

MAX_ATTEMPTS = 3
BASE_DELAY = 0.5
product_api_breaker = CircuitBreaker(
    failure_threshold=5,
    failure_window=30,
    cooldown=20,
)

async def search_products(
    query: str = "",
    max_price: float | None = None,
    color: str | None = None,
):
    params = {}

    if query:
        params["search"] = query
    if max_price is not None:
        params["maxPrice"] = max_price
    if color:
        params["color"] = color

    if not product_api_breaker.allow_request():
        raise RuntimeError(
            "Product service is temporarily unavailable. "
            "Please try again shortly."
        )

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        for attempt in range(MAX_ATTEMPTS):
            try:
                response = await client.get(
                    f"{BACKEND_URL}/api/v1/products",
                    params=params,
                )

                response.raise_for_status()
                product_api_breaker.record_success()
                break

            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code

                retryable = status in (429, 500, 502, 503, 504)

                if not retryable:
                    product_api_breaker.record_success()
                    raise

                if attempt == MAX_ATTEMPTS - 1:
                    product_api_breaker.record_failure()
                    raise

                retry_after = exc.response.headers.get("Retry-After")

                if status == 429 and retry_after:
                    try:
                        delay = min(float(retry_after), 10.0)
                    except ValueError:
                        delay = BASE_DELAY * (2 ** attempt)
                        delay += random.uniform(0, 0.25)
                else:
                    delay = BASE_DELAY * (2 ** attempt)
                    delay += random.uniform(0, 0.25)

                await asyncio.sleep(delay)

            except httpx.TransportError:
                if attempt == MAX_ATTEMPTS - 1:
                    product_api_breaker.record_failure()
                    raise

                delay = BASE_DELAY * (2 ** attempt)
                delay += random.uniform(0, 0.25)

                await asyncio.sleep(delay)

    response.raise_for_status()
    data = response.json()["data"]

    products = [
        ProductSearchItem(
            id=product["id"],
            name=product["name"],
            category=product["category"]["name"],
            price=product["startingPrice"],
            stock=product["totalStock"],
            image_url=product["thumbnail"],
        )
        for product in data["products"]
    ]

    result = ProductSearchResult(
        products=products,
        total=data["pagination"]["total"],
    )
    return result.model_dump()


async def get_product_details(product_id: str):
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        response = await client.get(
            f"{BACKEND_URL}/api/v1/products/{product_id}"
        )

    response.raise_for_status()
    data = response.json()["data"]

    product = ProductDetails(
        id=data["id"],
        name=data["name"],
        description=data["description"],
        material=data["material"],
        category=data["category"]["name"],
        variants=[
            {
                "color": variant["color"],
                "size": variant["size"],
                "price": variant["price"],
                "stock": variant["stock"],
            }
            for variant in data["variants"]
        ],
        features={
            "anti_tarnish": data["isAntiTarnish"],
            "waterproof": data["isWaterproof"],
            "skin_friendly": data["isSkinFriendly"],
        },
        is_new_arrival=data["isNewArrival"],
        image_url=(
            data["images"][0]["imageUrl"]
            if data["images"]
            else None
        ),
    )
    return product.model_dump()
