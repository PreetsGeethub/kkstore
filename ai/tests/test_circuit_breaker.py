from app.circuit_breaker import CircuitBreaker, CircuitState


def test_starts_closed():
    breaker = CircuitBreaker()

    assert breaker.state == CircuitState.CLOSED
    assert breaker.allow_request() is True
    
def test_opens_after_failure_threshold():
    breaker = CircuitBreaker(failure_threshold=5)

    for _ in range(5):
        breaker.record_failure()

    assert breaker.state == CircuitState.OPEN
    assert breaker.allow_request() is False
    
def test_transitions_to_half_open_after_cooldown(monkeypatch):
    fake_time = 100.0

    monkeypatch.setattr(
        "app.circuit_breaker.time.monotonic",
        lambda: fake_time,
    )

    breaker = CircuitBreaker(failure_threshold=2, cooldown=20)

    breaker.record_failure()
    breaker.record_failure()

    assert breaker.state == CircuitState.OPEN
    assert breaker.allow_request() is False

    fake_time += 20

    assert breaker.allow_request() is True
    assert breaker.state == CircuitState.HALF_OPEN

def test_successful_probe_closes_circuit(monkeypatch):
    fake_time = 100.0

    monkeypatch.setattr(
        "app.circuit_breaker.time.monotonic",
        lambda: fake_time,
    )

    breaker = CircuitBreaker(failure_threshold=2, cooldown=20)

    breaker.record_failure()
    breaker.record_failure()

    fake_time += 20
    assert breaker.allow_request() is True
    assert breaker.state == CircuitState.HALF_OPEN

    breaker.record_success()

    assert breaker.state == CircuitState.CLOSED
    assert len(breaker.failures) == 0
    assert breaker.opened_at is None
    assert breaker.allow_request() is True
    
def test_failed_probe_reopens_circuit(monkeypatch):
    fake_time = 100.0

    monkeypatch.setattr(
        "app.circuit_breaker.time.monotonic",
        lambda: fake_time,
    )

    breaker = CircuitBreaker(failure_threshold=2, cooldown=20)

    # Open the circuit
    breaker.record_failure()
    breaker.record_failure()

    assert breaker.state == CircuitState.OPEN

    # Cooldown expires → HALF_OPEN
    fake_time += 20

    assert breaker.allow_request() is True
    assert breaker.state == CircuitState.HALF_OPEN

    # Probe fails → OPEN again
    breaker.record_failure()

    assert breaker.state == CircuitState.OPEN
    assert breaker.allow_request() is False

    # New cooldown must be respected
    fake_time += 19
    assert breaker.allow_request() is False

    fake_time += 1
    assert breaker.allow_request() is True
    assert breaker.state == CircuitState.HALF_OPEN
    
def test_old_failures_expire_from_window(monkeypatch):
    fake_time = 100.0

    monkeypatch.setattr(
        "app.circuit_breaker.time.monotonic",
        lambda: fake_time,
    )

    breaker = CircuitBreaker(
        failure_threshold=3,
        failure_window=30,
    )

    breaker.record_failure()  # t=100

    fake_time += 5
    breaker.record_failure()  # t=105

    fake_time += 35  # t=140; both old failures expired
    breaker.record_failure()

    assert breaker.state == CircuitState.CLOSED
    assert len(breaker.failures) == 1