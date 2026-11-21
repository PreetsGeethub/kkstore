import asyncio
import httpx
import pytest

from app.tools import products
from app.circuit_breaker import CircuitState




def make_response(status_code):
    return httpx.Response(
        status_code,
        json={
            "data": {
                "products": [],
                "pagination": {"total": 0},
            }
        },
    )


def run_async(coro):
    return asyncio.run(coro)


@pytest.fixture
def mock_sleep(monkeypatch):
    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(products.asyncio, "sleep", fake_sleep)
    return delays

@pytest.fixture
def fresh_breaker(monkeypatch):
    breaker = products.CircuitBreaker(
        failure_threshold=5,
        failure_window=30,
        cooldown=20,
    )

    monkeypatch.setattr(products, "product_api_breaker", breaker)
    return breaker
def mock_client(monkeypatch, handler):
    real_client = httpx.AsyncClient

    def client_factory(*args, **kwargs):
        return real_client(
            transport=httpx.MockTransport(handler),
            **kwargs,
        )

    monkeypatch.setattr(products.httpx, "AsyncClient", client_factory)
    
def test_retries_503_then_succeeds(monkeypatch, mock_sleep):
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1

        if attempts < 3:
            return make_response(503)

        return make_response(200)

    mock_client(monkeypatch, handler)

    result = run_async(products.search_products(query="ring"))

    assert result == {"products": [], "total": 0}
    assert attempts == 3
    assert len(mock_sleep) == 2
    
def test_does_not_retry_400(monkeypatch, mock_sleep):
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        return make_response(400)

    mock_client(monkeypatch, handler)

    with pytest.raises(httpx.HTTPStatusError):
        run_async(products.search_products(query="ring"))

    assert attempts == 1
    assert len(mock_sleep) == 0


def test_stops_after_three_503s(monkeypatch, mock_sleep):
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        return make_response(503)

    mock_client(monkeypatch, handler)

    with pytest.raises(httpx.HTTPStatusError):
        run_async(products.search_products(query="ring"))

    assert attempts == 3
    assert len(mock_sleep) == 2
    
def test_retries_timeout_then_succeeds(monkeypatch, mock_sleep):
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            raise httpx.ReadTimeout("Server took too long")

        return make_response(200)

    mock_client(monkeypatch, handler)

    result = run_async(products.search_products(query="ring"))

    assert result == {"products": [], "total": 0}
    assert attempts == 2
    assert len(mock_sleep) == 1
    
def test_retries_429_respects_retry_after(monkeypatch, mock_sleep):
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "2"},
            )

        return make_response(200)

    mock_client(monkeypatch, handler)

    result = run_async(products.search_products(query="ring"))

    assert result == {"products": [], "total": 0}
    assert attempts == 2
    assert mock_sleep == [2.0]
    
    
def test_three_retries_count_as_one_breaker_failure(
    monkeypatch,
    mock_sleep,
    fresh_breaker,
):
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            503,
            json={"error": "Service unavailable"},
        )

    mock_client(monkeypatch, handler)

    with pytest.raises(httpx.HTTPStatusError):
        run_async(products.search_products(query="ring"))

    assert attempts == 3
    assert len(fresh_breaker.failures) == 1
    assert fresh_breaker.state == CircuitState.CLOSED
    
def test_open_breaker_skips_http_request(
    monkeypatch,
    fresh_breaker,
):
    fresh_breaker.state = CircuitState.OPEN
    fresh_breaker.opened_at = 10**12

    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        return httpx.Response(200, json={})

    mock_client(monkeypatch, handler)

    with pytest.raises(RuntimeError, match="temporarily unavailable"):
        run_async(products.search_products(query="ring"))

    assert attempts == 0
    
    
def test_successful_request_resets_breaker(
    monkeypatch,
    mock_sleep,
    fresh_breaker,
):
    fresh_breaker.record_failure()
    fresh_breaker.record_failure()

    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": {
                    "products": [],
                    "pagination": {"total": 0},
                }
            },
        )

    mock_client(monkeypatch, handler)

    result = run_async(products.search_products(query="ring"))

    assert result["products"] == []
    assert result["total"] == 0
    assert fresh_breaker.state == CircuitState.CLOSED
    assert len(fresh_breaker.failures) == 0