"""사주 주문 파기 배치 — 실패 기록과 재시도.

DB 없이 돈다. 세션·리포지토리를 가짜로 바꿔 **호출 순서**만 본다 — 여기서 지키려는
것은 "실패가 관리자 화면에 남는가" 와 "실패한 배치가 하루를 기다리지 않는가" 다.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.core import background
from app.core.config import settings
from app.repositories.saju_order import PurgeResult
from app.services import saju_purge_service
from app.services.saju_purge_service import PurgeOutcome


@pytest.fixture(autouse=True)
def clean_scheduler_state():
    """스케줄러 상태는 모듈 전역이다 — 잡아 둔 시각이 앞뒤 테스트로 새면 안 된다."""
    background._running.clear()
    background._next_allowed.clear()
    yield
    background._running.clear()
    background._next_allowed.clear()


class _FakeSession:
    """`AsyncSessionLocal()` 자리. 롤백이 기록보다 먼저 일어났는지를 남긴다."""

    def __init__(self, calls: list[str], *, rollback_error: Exception | None = None) -> None:
        self._calls = calls
        self._rollback_error = rollback_error

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def rollback(self) -> None:
        self._calls.append("rollback")
        if self._rollback_error is not None:
            raise self._rollback_error


class _FakeRuns:
    def __init__(self, calls: list[str], details: list[str] | None = None) -> None:
        self._calls = calls
        self._details = details if details is not None else []

    async def record(self, name: str, *, ok: bool, detail: str = "", **_: object) -> None:
        self._calls.append(f"record:{name}:{'ok' if ok else 'fail'}")
        self._details.append(detail)


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[str],
    purge,
    *,
    rollback_error: Exception | None = None,
    details: list[str] | None = None,
) -> None:
    monkeypatch.setattr(
        saju_purge_service,
        "AsyncSessionLocal",
        lambda: _FakeSession(calls, rollback_error=rollback_error),
    )
    monkeypatch.setattr(
        saju_purge_service, "BatchRunRepository", lambda _s: _FakeRuns(calls, details)
    )
    monkeypatch.setattr(saju_purge_service, "SajuOrderRepository", lambda _s: object())
    monkeypatch.setattr(saju_purge_service, "purge_expired", purge)


async def test_db_failure_rolls_back_before_recording(monkeypatch: pytest.MonkeyPatch) -> None:
    """DB 오류가 난 트랜잭션은 Postgres 에서 **이미 중단된** 상태다.

    롤백 없이 같은 세션에 실패 기록을 쓰면 "current transaction is aborted" 로 기록마저
    실패하고, `_record` 가 그것을 경고로 삼켜 관리자 화면의 실패 경보가 영영 켜지지 않는다.
    """
    calls: list[str] = []

    async def failing_purge(_repo: object) -> int:
        raise RuntimeError("connection lost")

    _wire(monkeypatch, calls, failing_purge)

    with pytest.raises(RuntimeError):
        await saju_purge_service._purge_in_new_session()

    assert calls == ["rollback", f"record:{saju_purge_service.BATCH}:fail"]


async def test_failed_purge_retries_in_minutes_not_a_day(monkeypatch: pytest.MonkeyPatch) -> None:
    """`schedule_once` 는 띄우기 **전에** 하루 뒤를 찍는다. 실패를 아는 쪽이 앞당겨야 한다."""
    calls: list[str] = []

    async def failing_purge(_repo: object) -> int:
        raise RuntimeError("connection lost")

    _wire(monkeypatch, calls, failing_purge)
    background._next_allowed[saju_purge_service.BATCH] = datetime.now(UTC) + timedelta(days=1)

    with pytest.raises(RuntimeError):
        await saju_purge_service._purge_in_new_session()

    retry_at = background._next_allowed[saju_purge_service.BATCH]
    assert retry_at - datetime.now(UTC) <= timedelta(hours=1)


async def test_rollback_failure_still_schedules_retry_and_keeps_the_real_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """연결이 끊겨 롤백마저 실패해도 재시도는 잡혀야 하고, 올라가는 예외는 원래 원인이어야 한다."""
    calls: list[str] = []

    async def failing_purge(_repo: object) -> int:
        raise RuntimeError("connection lost")

    _wire(monkeypatch, calls, failing_purge, rollback_error=OSError("socket closed"))
    background._next_allowed[saju_purge_service.BATCH] = datetime.now(UTC) + timedelta(days=1)

    with pytest.raises(RuntimeError, match="connection lost"):
        await saju_purge_service._purge_in_new_session()

    retry_at = background._next_allowed[saju_purge_service.BATCH]
    assert retry_at - datetime.now(UTC) <= timedelta(hours=1)


async def test_successful_purge_is_recorded_without_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    details: list[str] = []
    outcome = PurgeOutcome(archived=2, deleted=3, records_expired=1)

    async def ok_purge(_repo: object) -> PurgeOutcome:
        return outcome

    _wire(monkeypatch, calls, ok_purge, details=details)

    assert await saju_purge_service._purge_in_new_session() == outcome
    assert calls == [f"record:{saju_purge_service.BATCH}:ok"]
    # 관리자 화면이 "장부로 옮겼는가" 에도 답해야 한다 — 숫자가 유일한 증거다.
    assert details == [
        f"보관 {settings.saju_order_retention_days}일 · 장부 이관 2건 · 장부 만료 1건"
    ]


class _FakeOrderRepo:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    async def delete_expired(self, cutoffs: object) -> PurgeResult:
        self.calls.append(("delete_expired", cutoffs))
        return PurgeResult(archived=2, deleted=3)

    async def delete_expired_records(self, cutoff: datetime) -> int:
        self.calls.append(("delete_expired_records", cutoff))
        return 1


async def test_purge_archives_orders_then_expires_old_records() -> None:
    """주문은 7일, 장부는 5년. 두 경계를 한 배치가 함께 지킨다."""
    repo = _FakeOrderRepo()
    now = datetime(2031, 12, 23, 12, 0, tzinfo=UTC)

    outcome = await saju_purge_service.purge_expired(repo, now=now)  # type: ignore[arg-type]

    assert outcome == PurgeOutcome(archived=2, deleted=3, records_expired=1)
    # 장부 만료가 먼저다. 그쪽이 실패하면 아무것도 커밋되지 않은 채 재시도되고,
    # 이미 커밋된 주문 파기의 숫자가 실패 기록에 묻히지 않는다.
    assert [name for name, _ in repo.calls] == ["delete_expired_records", "delete_expired"]
    assert repo.calls[0][1] == datetime(
        2031 - settings.transaction_record_retention_years, 12, 23, 12, 0, tzinfo=UTC
    )


# ── 스케줄러 (`core/background.py`) — 파기 배치가 기대는 유일한 예약 장치 ──────


async def test_schedule_once_is_single_flight_and_respects_min_interval() -> None:
    started: list[int] = []

    async def job() -> None:
        started.append(1)

    assert background.schedule_once("batch", job, min_interval=timedelta(days=1)) is True
    # 같은 이름이 아직 돌고 있으면 띄우지 않는다.
    assert background.schedule_once("batch", job, min_interval=timedelta(days=1)) is False

    await background._running["batch"]
    # 끝났어도 최소 간격 안이면 띄우지 않는다.
    assert background.schedule_once("batch", job, min_interval=timedelta(days=1)) is False
    assert started == [1]


def test_retry_after_only_moves_the_next_attempt_earlier() -> None:
    """늦추는 데 쓰이면 두 호출의 **순서**가 결과를 바꾼다 — 그래서 앞당기기만 한다."""
    background.retry_after("batch", timedelta(minutes=30))
    first = background._next_allowed["batch"]

    background.retry_after("batch", timedelta(days=1))

    assert background._next_allowed["batch"] == first
