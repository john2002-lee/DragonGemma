"""사주 주문 거래 장부(`saju_order_records`) — 파기 직전 이관과 5년 만료.

**Postgres 에서만 돈다**(`db_session`). INSERT … SELECT · ON CONFLICT · CASCADE 가
한 트랜잭션에서 어떻게 맞물리는지는 가짜 객체로 확인할 수 없다.

지키려는 약속은 셋이다.
  1. 결제가 있었던 주문은 7일 뒤 지워져도 **거래 사실은 장부에 남는다**
     (KICC 이지페이 계약 제4조 ②, 전자상거래법 시행령 제6조 — 5년).
  2. 장부에는 **개인정보가 들어가지 않는다.** 생년월일·리포트 본문·질문은 7일 뒤
     지금처럼 사라진다.
  3. **장부에 남지 않은 주문은 지우지 않는다.** 옮기기와 지우기 사이에 결제가 확인돼도
     기록 없이 사라지는 주문이 없어야 한다.

`pending` 도 옮긴다 — "결제했는데 아무것도 못 받았다" 는 분쟁에서 서버가 결제를
확인하지 못한 주문이 바로 그 증빙이다.
"""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.saju_retention import RetentionCutoffs
from app.models.saju_order import (
    SajuFollowUpRow,
    SajuOrderRecordRow,
    SajuOrderRow,
    SajuReportRow,
)
from app.repositories.saju_order import SajuOrderRepository

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
#: 보관 7일. 정책 변경일을 아주 과거로 두어 모든 주문이 `current` 경계를 따른다.
CUTOFFS = RetentionCutoffs(
    changed_at=datetime(2000, 1, 1, tzinfo=UTC),
    legacy=NOW - timedelta(days=7),
    current=NOW - timedelta(days=7),
)
EXPIRED_AT = NOW - timedelta(days=10)
FRESH_AT = NOW - timedelta(days=1)


async def _order(
    db: AsyncSession,
    order_id: str,
    *,
    status: str,
    created_at: datetime,
    payment_key: str | None = None,
    paid_at: datetime | None = None,
    attention_reason: str | None = None,
) -> SajuOrderRow:
    row = SajuOrderRow(
        id=order_id,
        birth={"year": 1990, "month": 1, "day": 1, "hour": 12, "gender": "male"},
        teaser={"summary": "무료 요약"},
        amount=1000,
        currency="KRW",
        status=status,
        attention_reason=attention_reason,
        idempotency_key=f"idem-{order_id}",
        payment_key=payment_key,
        access_token_hash=hashlib.sha256(order_id.encode()).hexdigest(),
        paid_at=paid_at,
        created_at=created_at,
        updated_at=created_at,
    )
    db.add(row)
    await db.flush()
    return row


async def _record(db: AsyncSession, order_id: str) -> SajuOrderRecordRow | None:
    return await db.get(SajuOrderRecordRow, order_id)


async def _count(db: AsyncSession, model) -> int:  # noqa: ANN001
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


@pytest.fixture
def repo(db_session: AsyncSession) -> SajuOrderRepository:
    return SajuOrderRepository(db_session)


async def test_mark_paid_records_the_payment_time(db_session, repo) -> None:
    """`updated_at` 은 공유 링크를 만들 때도 움직여 결제 시각이 될 수 없다."""
    row = await _order(db_session, "o-pay", status="pending", created_at=FRESH_AT)

    before = datetime.now(UTC)
    row = await repo.mark_paid(row, "pay-1")

    assert row.paid_at is not None
    assert before - timedelta(seconds=5) <= row.paid_at <= datetime.now(UTC) + timedelta(seconds=5)


async def test_expired_paid_order_is_archived_then_deleted(db_session, repo) -> None:
    paid_at = EXPIRED_AT + timedelta(minutes=2)
    delivered_at = EXPIRED_AT + timedelta(minutes=3)
    await _order(
        db_session,
        "o-paid",
        status="paid",
        created_at=EXPIRED_AT,
        payment_key="o-paid",
        paid_at=paid_at,
    )
    db_session.add(
        SajuReportRow(
            order_id="o-paid",
            markdown="리포트 본문",
            chart={},
            source="llm",
            created_at=delivered_at,
            updated_at=delivered_at,
        )
    )
    db_session.add_all(
        [
            SajuFollowUpRow(order_id="o-paid", question="q1", answer="a1", status="answered"),
            SajuFollowUpRow(order_id="o-paid", question="q2", answer="a2", status="answered"),
            SajuFollowUpRow(order_id="o-paid", question="q3", answer="a3", status="refused"),
            SajuFollowUpRow(order_id="o-paid", question="q4", status="failed"),
        ]
    )
    await db_session.flush()

    result = await repo.delete_expired(CUTOFFS)

    assert (result.archived, result.deleted) == (1, 1)
    assert await db_session.get(SajuOrderRow, "o-paid") is None
    assert await _count(db_session, SajuReportRow) == 0
    assert await _count(db_session, SajuFollowUpRow) == 0

    record = await _record(db_session, "o-paid")
    assert record is not None
    assert record.amount == 1000
    assert record.currency == "KRW"
    assert record.status == "paid"
    assert record.payment_key == "o-paid"
    assert record.ordered_at == EXPIRED_AT
    assert record.paid_at == paid_at
    assert record.report_delivered_at == delivered_at
    assert record.report_source == "llm"
    # 소모된 질문(답함·거절)만 센다. 우리 쪽 실패는 제공한 것이 아니다.
    assert record.follow_ups_spent == 3


async def test_paid_order_without_a_report_is_archived_with_no_delivery(db_session, repo) -> None:
    """리포트가 없었다는 사실도 증빙이다 — 환불 분쟁에서 그쪽이 중요하다."""
    await _order(db_session, "o-noreport", status="paid", created_at=EXPIRED_AT)

    await repo.delete_expired(CUTOFFS)

    record = await _record(db_session, "o-noreport")
    assert record is not None
    assert record.report_delivered_at is None
    assert record.report_source is None
    assert record.follow_ups_spent == 0


async def test_needs_attention_order_is_archived_with_its_reason(db_session, repo) -> None:
    """돈이 오갔는지 모르는 주문이다. 사람이 대조할 근거가 남아야 한다."""
    await _order(
        db_session,
        "o-attn",
        status="needs_attention",
        created_at=EXPIRED_AT,
        attention_reason="amount_mismatch",
    )

    result = await repo.delete_expired(CUTOFFS)

    assert (result.archived, result.deleted) == (1, 1)
    record = await _record(db_session, "o-attn")
    assert record is not None
    assert record.status == "needs_attention"
    assert record.attention_reason == "amount_mismatch"


async def test_expired_pending_order_is_archived_too(db_session, repo) -> None:
    """확인되지 않은 결제도 분쟁의 대상이다. 장부에는 개인정보가 없어 남겨도 잃을 것이 없다."""
    await _order(db_session, "o-pending", status="pending", created_at=EXPIRED_AT)

    result = await repo.delete_expired(CUTOFFS)

    assert (result.archived, result.deleted) == (1, 1)
    record = await _record(db_session, "o-pending")
    assert record is not None
    assert record.status == "pending"
    assert await db_session.get(SajuOrderRow, "o-pending") is None


async def test_an_order_missing_from_the_record_is_not_deleted(
    db_session, repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """옮기기와 지우기는 서로 다른 문장이다. 그 사이에 바뀐 주문이 기록 없이 지워지면 안 된다.

    옮기기가 이 주문을 놓친 상황을 만들어, 지우기가 장부를 기준으로 거르는지 본다.
    놓친 주문은 다음 배치에서 옮겨지고 지워진다.
    """
    await _order(db_session, "o-missed", status="paid", created_at=EXPIRED_AT)

    async def archive_nothing(_cutoffs: RetentionCutoffs) -> int:
        return 0

    monkeypatch.setattr(repo, "_archive_expired", archive_nothing)

    result = await repo.delete_expired(CUTOFFS)

    assert result.deleted == 0
    assert await db_session.get(SajuOrderRow, "o-missed") is not None


async def test_unexpired_orders_are_left_alone(db_session, repo) -> None:
    await _order(db_session, "o-fresh", status="paid", created_at=FRESH_AT)

    result = await repo.delete_expired(CUTOFFS)

    assert (result.archived, result.deleted) == (0, 0)
    assert await db_session.get(SajuOrderRow, "o-fresh") is not None
    assert await _record(db_session, "o-fresh") is None


async def test_an_existing_record_is_not_duplicated_or_overwritten(db_session, repo) -> None:
    """이관은 몇 번 돌아도 같은 결과여야 한다. 먼저 남은 기록이 원본이다."""
    db_session.add(
        SajuOrderRecordRow(
            order_id="o-again",
            amount=1000,
            currency="KRW",
            status="paid",
            payment_key="first",
            ordered_at=EXPIRED_AT,
            follow_ups_spent=0,
        )
    )
    await _order(db_session, "o-again", status="paid", created_at=EXPIRED_AT, payment_key="second")

    result = await repo.delete_expired(CUTOFFS)

    assert (result.archived, result.deleted) == (0, 1)
    assert await _count(db_session, SajuOrderRecordRow) == 1
    record = await _record(db_session, "o-again")
    assert record is not None
    assert record.payment_key == "first"


async def test_records_older_than_the_retention_are_deleted(db_session, repo) -> None:
    cutoff = NOW - timedelta(days=5 * 365)
    for order_id, ordered_at in (
        ("old", cutoff - timedelta(days=1)),
        ("young", cutoff + timedelta(days=1)),
    ):
        db_session.add(
            SajuOrderRecordRow(
                order_id=order_id,
                amount=1000,
                currency="KRW",
                status="paid",
                ordered_at=ordered_at,
                follow_ups_spent=0,
            )
        )
    await db_session.flush()

    assert await repo.delete_expired_records(cutoff) == 1
    assert await _record(db_session, "old") is None
    assert await _record(db_session, "young") is not None
