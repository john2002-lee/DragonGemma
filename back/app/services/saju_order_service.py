"""사주 유료 리포트의 주문·결제·전달 흐름.

라우터는 파라미터만 받고, 도메인은 순수 계산만 한다. "무엇을 어떤 순서로 부를지" 가
여기다.

## 결제는 두 방식이다 (`settings.payment_provider`)

- `portone` — 브라우저가 포트원 결제창(KICC)으로 결제하고, `confirm_payment` 가 포트원에
  **직접 물어** 이 주문의 금액·통화·채널로 결제됐는지 확인한 뒤에만 판다
  (`services/payment_verification`). 결제 id 는 주문 id 다.
- `stub` — PG 계약 전용. 화면의 확인 팝업이 곧 결제 완료이고 바로 `paid` 로 만든다.

## 이 파일이 지키는 것

**`paid` 가 된 주문에는 반드시 무언가를 준다.**

1. **리포트 생성이 실패할 때** — 에러를 내지 않고 규칙 기반 간이 리포트라도 저장해
   돌려준다. 빈손으로 보내지 않는다.
2. **같은 승인이 두 번 올 때** — 이미 `paid` 면 다시 처리하지 않고 있는 것을 돌려준다.
   새로고침·두 번 누르기가 전부 이 경로로 온다.
"""

import logging
from datetime import UTC, datetime

from app.core.config import settings
from app.core.exceptions import AppError
from app.domain.saju.followup import MAX_FOLLOW_UPS
from app.domain.saju_retention import RetentionCutoffs, retention_cutoffs
from app.integrations.saju.mapper import to_chart_out, to_luck_out, to_teaser_out
from app.models.saju_order import SajuOrderRow
from app.repositories.saju_order import (
    SajuOrderRepository,
    derive_access_token,
    hash_access_token,
    new_order_id,
    new_report_share_id,
)
from app.schemas.saju import (
    BirthInput,
    FollowUpResponse,
    LuckOut,
    SajuFollowUpState,
    SajuFollowUpTurn,
    SajuOrderCreated,
    SajuPaidReport,
    SajuPaymentConfirmed,
    SajuShareCreated,
    SajuSharedReport,
    SharedChartOut,
    SharedFollowUpTurn,
)
from app.services import payment_verification, saju_service
from app.services.payment_verification import (  # noqa: F401 - 라우터·테스트가 여기서 가져간다
    PaymentVerificationUnavailableError,
    Verdict,
)

logger = logging.getLogger(__name__)


class PaymentDisabledError(AppError):
    """결제 설정이 없다. 팔 수 없는 상태에서 주문을 만들지 않는다."""

    status_code = 503
    code = "saju_payment_disabled"
    message = "지금은 리포트를 구매할 수 없습니다. 잠시 후 다시 시도해 주세요."


class ReportRequiresPaymentError(AppError):
    """돈을 받고 파는 것을 돈 없이 달라고 했다.

    `PaymentDisabledError` 의 **거울상**이다. 저쪽은 "팔 수 없는 상태" 이고
    이쪽은 "팔 수 있는데 값을 치르지 않았다" 이다. 둘을 같은 에러로 뭉치면
    화면이 "잠시 후 다시 시도" 라고 안내하게 되는데, 기다린다고 열리지 않는다.

    402 를 쓴다 — 이 요청에 없는 것은 권한도 자원도 아니고 결제다.
    """

    status_code = 402
    code = "saju_report_requires_payment"
    message = "전체 풀이는 리포트를 구매하신 뒤 보실 수 있습니다."


class OrderNotFoundError(AppError):
    status_code = 404
    code = "saju_order_not_found"
    message = "주문을 찾을 수 없습니다."


class ReportNotReadyError(AppError):
    """결제가 아직 확인되지 않았다."""

    status_code = 409
    code = "saju_report_not_ready"
    message = "결제가 확인되지 않았습니다."


class ReportGeneratingError(AppError):
    """결제는 끝났고 리포트를 만드는 중이다. **오류가 아니라 진행 상황이다.**

    `ReportNotReadyError` 와 코드를 나누는 이유: 화면이 폴링을 해야 하는지 판단해야
    한다. 미결제(`saju_report_not_ready`)는 기다려도 바뀌지 않으니 멈춰야 하고,
    생성 중(`saju_report_generating`)은 기다리면 나온다. 같은 코드로 내려가면 화면은
    둘을 구분할 수 없어 **둘 중 하나에서 반드시 틀린 행동**을 한다.

    상태 코드가 202 가 아니라 409 인 것은 이것이 `GET` 의 정상 응답이 아니기
    때문이다 — 본문에 리포트가 없다.
    """

    status_code = 409
    code = "saju_report_generating"
    message = "리포트를 만들고 있습니다. 잠시만 기다려 주세요."


class NoFollowUpSlotsError(AppError):
    """이 주문의 추가 질문을 다 썼다.

    409 인 이유: 요청 자체는 올바르고(422 가 아니다), 권한도 있다(403 이 아니다) —
    **자원의 현재 상태**가 그 요청을 받을 수 없다.
    """

    status_code = 409
    code = "saju_follow_ups_exhausted"
    message = "이번 리포트의 추가 질문을 모두 사용하셨습니다."


class PaymentNeedsAttentionError(AppError):
    """결제 상태를 확정할 수 없어 사람이 확인 중이다. **자동으로 환불하지 않는다.**

    ## 이 문장은 약관 제6조와 글자까지 같아야 한다

    이 상태에서 실제로 일어나는 일은 **사람이 PG 대시보드에서 처리하는 것**이고,
    화면은 그 사실을 그대로 말해야 한다. 포트원 결제가 PAID 인데 금액·통화·채널이
    주문과 어긋날 때 생긴다(`payment_verification.Verdict.MISMATCH`).

    문구가 약관과 어긋나는 것이 가장 나쁘다 — 약관이 "환불 불가" 라고 적으면서
    화면은 환불을 약속하면 고객은 어느 쪽을 믿어야 하는지 알 수 없고, 분쟁에서는
    화면의 약속이 이긴다. 그래서 여기와
    `front/src/app/(legal)/terms/page.tsx` 제6조가 **같은 문장**을 쓴다.
    한쪽을 고치면 반드시 다른 쪽도 고친다.

    예전 문구는 "영업일 기준 1일 이내에 처리해 드립니다" 였다. **무엇을** 처리하는지
    말하지 않아서, 돈이 나간 사람이 환불을 받는지 리포트를 받는지 알 수 없었다.
    """

    status_code = 409
    code = "saju_payment_needs_attention"
    message = (
        "결제 처리 중 문제가 발생해 담당자가 직접 확인하고 있습니다. "
        "영업일 기준 1일 이내로 결제하신 금액을 전액 환불해 드립니다."
    )


def _token_for(order_id: str) -> str:
    return derive_access_token(order_id, settings.saju_access_token_secret or "")


async def create_order(birth: BirthInput, repo: SajuOrderRepository) -> SajuOrderCreated:
    """주문을 만든다. 티저를 함께 저장해 결제 화면이 다시 계산하지 않게 한다.

    **결제 설정이 없으면 여기서 막는다.** 주문만 만들어 두고 승인할 수 없으면,
    고객은 결제창까지 갔다가 실패하고 우리에게는 쓸모없는 행이 쌓인다.
    """
    if not settings.saju_payment_enabled:
        raise PaymentDisabledError()

    reading = saju_service.read_chart(birth)
    order_id = new_order_id()
    token = _token_for(order_id)

    await repo.create(
        order_id=order_id,
        birth=birth.model_dump(mode="json"),
        teaser=to_teaser_out(reading.teaser).model_dump(mode="json"),
        amount=settings.saju_report_price,
        access_token_hash=hash_access_token(token),
    )

    return SajuOrderCreated(
        order_id=order_id,
        amount=settings.saju_report_price,
        teaser=to_teaser_out(reading.teaser),
        checkout=payment_verification.checkout_info(),
    )


async def confirm_payment(
    *,
    order_id: str,
    repo: SajuOrderRepository,
    ask_llm,  # noqa: ANN001 - `(system, user) -> str` 코루틴
) -> SajuPaymentConfirmed:
    """결제 확인 → 접근 토큰 반환. **리포트를 기다리지 않는다.**

    결제창 완료 화면과 포트원 웹훅이 **둘 다** 이 함수를 부른다. 순서는 보장되지 않고
    둘 다 올 수 있다 — 이미 `paid` 면 다시 확인하지 않고 같은 토큰을 돌려준다.

    ## 왜 리포트를 이 요청에서 떼어냈나

    승인은 1초 남짓, 리포트 생성은 실측 36초다. 둘을 한 요청에 묶으면 **결제가
    됐는지조차 37초 동안 알 수 없고**, 그 사이 연결이 끊기면 돈은 나갔는데 화면은
    실패를 띄운다. 결제 화면에서 그것은 가장 나쁜 실패 방식이다.

    이제 승인이 확정되는 즉시 토큰이 손에 들어온다. 토큰이 있으면 리포트를 잃는
    경로가 없다 — 생성이 늦어도, 끊겨도, 나중에 다시 와도 같은 주소에서 열린다.
    """
    if not settings.saju_payment_enabled:
        raise PaymentDisabledError()

    order = await repo.get(order_id)
    if order is None:
        raise OrderNotFoundError()

    if order.status == "needs_attention":
        raise PaymentNeedsAttentionError()

    # 이미 `paid` 면 다시 처리하지 않는다. 새로고침·웹훅·두 번 누르기가 모두 여기로 온다.
    if order.status == "paid":
        return await _start_delivery(order, repo, ask_llm)

    payment_key: str | None = None
    if payment_verification.uses_portone():
        verdict = await payment_verification.verify(order.id, expected_amount=order.amount)
        if verdict is Verdict.UNKNOWN:
            raise PaymentVerificationUnavailableError()
        if verdict is Verdict.NOT_PAID:
            raise ReportNotReadyError("결제가 완료되지 않았습니다.")
        if verdict is Verdict.MISMATCH:
            # 사유에 결제 식별자를 넣지 않는다 — 운영 화면과 로그로 나간다.
            await repo.mark_needs_attention(order, "결제 금액·통화·채널 불일치")
            logger.warning("사주 결제 불일치 — 주문 %s", order_id)
            raise PaymentNeedsAttentionError()
        payment_key = order.id

    order = await repo.mark_paid(order, payment_key)
    return await _start_delivery(order, repo, ask_llm)


async def _start_delivery(
    order: SajuOrderRow,
    repo: SajuOrderRepository,
    ask_llm,  # noqa: ANN001
) -> SajuPaymentConfirmed:
    """리포트가 이미 있으면 그렇다고 답하고, 없으면 **뒤에서 만들기 시작한다.**

    어느 쪽이든 토큰은 지금 내려간다. 화면은 `ready` 가 거짓일 때만
    `GET /saju/reports/{token}` 을 폴링한다.
    """
    if await repo.get_report(order.id) is not None:
        return SajuPaymentConfirmed(
            access_token=_token_for(order.id), ready=True, amount=order.amount
        )

    _spawn_report_generation(order.id, ask_llm)
    return SajuPaymentConfirmed(
        access_token=_token_for(order.id), ready=False, amount=order.amount
    )


#: 지금 이 프로세스에서 리포트를 만들고 있는 주문들(`_spawn_report_generation`).
_generating: set[str] = set()


def _spawn_report_generation(order_id: str, ask_llm) -> None:  # noqa: ANN001
    """유료 리포트 생성을 요청 밖으로 내보낸다.

    ## 세션을 새로 연다 — 이것이 이 함수가 존재하는 이유다

    요청의 DB 세션은 **응답이 나가는 순간 닫힌다**(`get_db` 의 `async with`). 그
    세션을 들고 백그라운드로 넘어가면 저장하려는 시점에 이미 닫혀 있다. 그래서 여기서
    `AsyncSessionLocal` 로 자기 세션을 연다 — 배치 작업들(`market_service`,
    `snapshot_service`)이 쓰는 것과 같은 규약이다.

    ## 결과를 작업 저장소에 넣지 않는다

    유료 경로는 리포트를 `saju_reports` 에 저장하므로 조회할 곳이 이미 있다. 메모리
    작업 저장소에 또 넣으면 진실이 두 곳에 있게 되고, 재시작하면 그 둘이 어긋난다.
    화면은 DB 를 본다.

    ## 같은 주문은 하나만 돈다

    결제 완료 화면과 포트원 웹훅이 거의 동시에 같은 주문을 확인한다. 둘 다 "리포트가
    아직 없다" 를 보고 띄우면 36초짜리 LLM 생성이 두 번 돈다 — `_generate_and_store`
    의 존재 확인은 생성을 **시작할 때만** 본다. 그래서 띄우는 자리에서 막는다.
    프로세스 안의 막음이다 — 인스턴스가 갈리면 둘 다 돌 수 있고, 그때는 저장이 먼저
    끝난 쪽을 남긴다(`save_report`).
    """
    from app.services import saju_job_store

    if order_id in _generating:
        return
    _generating.add(order_id)

    async def run() -> None:
        from app.core.database import AsyncSessionLocal

        try:
            async with AsyncSessionLocal() as session:
                await _generate_and_store(order_id, SajuOrderRepository(session), ask_llm)
        finally:
            _generating.discard(order_id)

    # 실패 문장이 화면에 닿지 않는다 — 유료 경로는 DB 를 보고, 저장이 안 됐으면
    # `read_paid_report` 가 "만들고 있습니다" 로 답한다. 여기 문장은 로그용이다.
    saju_job_store.start(run, failure_message="리포트 생성에 실패했습니다.")


async def _generate_and_store(
    order_id: str,
    repo: SajuOrderRepository,
    ask_llm,  # noqa: ANN001
) -> None:
    """리포트를 만들어 저장한다. 이미 있으면 아무것도 하지 않는다.

    **결제는 이미 끝났다.** 그래서 생성이 실패해도 고객을 빈손으로 두지 않는다 —
    `generate_report` 가 규칙 기반 간이 리포트로 내려가고, 그것이라도 저장한다.

    맨 앞의 존재 확인은 **경합 방어**다. 승인 요청이 두 번 들어오면(토스 재시도,
    사용자 새로고침) 작업도 두 개 뜬다. 둘 다 저장하면 한 주문에 리포트가 둘이 되고
    LLM 도 두 번 태운다.
    """
    order = await repo.get(order_id)
    if order is None:
        logger.warning("사주 리포트 생성 대상 주문이 없습니다 — %s", order_id)
        return
    if await repo.get_report(order_id) is not None:
        return

    birth = BirthInput.model_validate(order.birth)
    report = await saju_service.generate_report(birth, ask_llm)

    # 화면의 계산 패널이 쓸 값. 리포트를 열 때마다 엔진을 다시 돌리지 않으려고
    # 함께 저장한다.
    reading = saju_service.read_chart(birth)
    chart_payload = {
        "chart": to_chart_out(reading.chart).model_dump(mode="json"),
        "luck": to_luck_out(reading.luck).model_dump(mode="json"),
        "strength_verdict": reading.strength.verdict,
    }

    await repo.save_report(
        order_id=order_id,
        markdown=report.markdown,
        chart=chart_payload,
        source=report.source,
    )
    logger.info("사주 유료 리포트 저장 — 주문 %s (source=%s)", order_id, report.source)


async def read_paid_report(token: str, repo: SajuOrderRepository) -> SajuPaidReport:
    """토큰으로 리포트를 연다.

    토큰은 **자격 증명 그 자체**다. 주소를 아는 사람이 곧 산 사람이므로 별도 로그인이
    없고, 그래서 이 화면은 색인되지 않아야 한다(프런트 metadata 의 `noindex`).
    """
    order = await repo.get_by_token_hash(hash_access_token(token))
    if order is None:
        raise OrderNotFoundError()

    if order.status == "needs_attention":
        raise PaymentNeedsAttentionError()
    if order.status != "paid":
        raise ReportNotReadyError()

    report = await repo.get_report(order.id)
    if report is None:
        # 결제는 됐는데 리포트가 아직 없다 — **정상적인 중간 상태다.** 승인이
        # 리포트를 기다리지 않고 내려가므로, 승인 직후 몇십 초는 반드시 여기를 지난다.
        #
        # 여기서 만들지 않는 이유: 이 경로는 `GET` 이고, 폴링이 들어오는 경로다.
        # 여기서 LLM 을 태우면 폴링 한 번마다 생성이 하나씩 뜬다.
        raise ReportGeneratingError()

    # 대화와 소모 개수를 함께 준다. **두 값이 따로인 이유**: 대화 길이는 화면에
    # 보이는 것이고, 소모 개수는 실패로 돌려준 슬롯을 뺀 회계 값이다. 우리 장애로
    # 슬롯을 돌려준 뒤에는 둘이 어긋나며, 그때 남은 개수의 근거는 **뒤쪽**이다.
    turns = await repo.list_follow_ups(order.id)
    spent = await repo.count_spent_slots(order.id)

    return SajuPaidReport(
        access_token=token,
        markdown=report.markdown,
        chart=report.chart,
        source=report.source,
        follow_ups=[
            SajuFollowUpTurn(
                question=turn.question,
                answer=turn.answer,
                status=turn.status,
                source=turn.source,
            )
            for turn in turns
        ],
        follow_ups_spent=spent,
        max_follow_ups=MAX_FOLLOW_UPS,
    )


async def read_follow_up_state(
    token: str, repo: SajuOrderRepository
) -> SajuFollowUpState:
    """대화와 소모 개수만 읽는다. 리포트 본문은 건드리지 않는다.

    리포트가 아직 없어도 답한다 — 결제만 확인되면 질문은 할 수 있고, 이 조회가
    리포트 생성을 기다릴 이유가 없다.
    """
    order = await repo.get_by_token_hash(hash_access_token(token))
    if order is None:
        raise OrderNotFoundError()
    if order.status == "needs_attention":
        raise PaymentNeedsAttentionError()
    if order.status != "paid":
        raise ReportNotReadyError()

    turns = await repo.list_follow_ups(order.id)
    return SajuFollowUpState(
        follow_ups=[
            SajuFollowUpTurn(
                question=turn.question,
                answer=turn.answer,
                status=turn.status,
                source=turn.source,
            )
            for turn in turns
        ],
        follow_ups_spent=await repo.count_spent_slots(order.id),
        max_follow_ups=MAX_FOLLOW_UPS,
    )


async def reserve_follow_up(
    *,
    token: str,
    question: str,
    repo: SajuOrderRepository,
) -> tuple[BirthInput, int]:
    """유료 경로의 추가 질문 슬롯을 **지금** 잡는다.

    돌려주는 것은 `(생년월일시, 예약된 행 id)` 다. 답을 만드는 일은 부르는 쪽이
    백그라운드로 돌린다 — LLM 한 번이 브라우저 타임아웃을 넘기기 때문이다.

    ## 예약이 답보다 먼저다

    답을 만든 뒤에 자리를 잡으면, 동시에 여덟 번 누른 사람의 요청이 여덟 개 다
    LLM 을 태우고 나서 셋만 살아남는다. 다섯 번의 비용은 이미 나갔다. 그래서
    **먼저 자리를 잡고** 그 자리를 들고 생성에 들어간다.
    """
    order = await repo.get_by_token_hash(hash_access_token(token))
    if order is None:
        raise OrderNotFoundError()
    if order.status == "needs_attention":
        raise PaymentNeedsAttentionError()
    if order.status != "paid":
        raise ReportNotReadyError()

    reserved = await repo.reserve_follow_up(order.id, question, MAX_FOLLOW_UPS)
    if reserved is None:
        raise NoFollowUpSlotsError()

    return BirthInput.model_validate(order.birth), reserved.id


async def answer_reserved_follow_up(
    *,
    follow_up_id: int,
    birth: BirthInput,
    question: str,
    ask_llm,  # noqa: ANN001
) -> FollowUpResponse:
    """예약된 슬롯의 답을 만들고 **결과에 따라 슬롯을 확정하거나 돌려준다.**

    자기 DB 세션을 연다 — 백그라운드에서 도는 함수이고, 요청의 세션은 응답이 나가는
    순간 닫힌다(`_spawn_report_generation` 과 같은 이유).

    소모 규칙은 `models/saju_order.SajuFollowUpRow` 의 "무엇이 슬롯을 소모하는가"
    절에 있다. 여기서 하는 일은 그 규칙을 그대로 적용하는 것뿐이다.
    """
    from app.core.database import AsyncSessionLocal

    outcome = await saju_service.answer_follow_up_detailed(birth, question, ask_llm)

    async with AsyncSessionLocal() as session:
        repo = SajuOrderRepository(session)
        if outcome.kind == "answered":
            await repo.complete_follow_up(
                follow_up_id,
                answer=outcome.response.answer,
                source=outcome.response.source,
            )
        elif outcome.kind == "refused":
            await repo.refuse_follow_up(follow_up_id, answer=outcome.response.answer)
        else:
            # 우리 쪽 실패다. 슬롯을 돌려준다 — 고객은 다시 물을 수 있다.
            await repo.fail_follow_up(follow_up_id)
            logger.warning("추가 질문 실패로 슬롯을 반환했습니다 — 행 %s", follow_up_id)

    return outcome.response


def _order_cutoffs() -> RetentionCutoffs:
    """지금 시각 기준의 파기 경계. 파기 배치와 **같은 함수**로 계산한다.

    `saju_purge_service.purge_expired` 가 부르는 것과 인자까지 같다 —
    공유 링크가 열리는 기간과 데이터가 남는 기간이 한 규칙에서 나와야 한다.
    """
    return retention_cutoffs(
        datetime.now(UTC),
        retention_days=settings.saju_order_retention_days,
        legacy_retention_days=settings.saju_order_retention_days_legacy,
        changed_on=settings.saju_retention_changed_on,
    )


async def share_paid_report(token: str, repo: SajuOrderRepository) -> SajuShareCreated:
    """구매한 리포트를 **읽기 전용으로 여는 링크**를 낸다. 없으면 만들고, 있으면 그것.

    ## 왜 토큰을 그대로 쓰지 않나

    `/saju/reports/{token}` 은 로그인을 대신하는 자격 증명이다. 받은 사람이 리포트
    전문과 **양력 생년월일**을 보고 `POST /saju/reports/{token}/follow-ups` 로
    **구매자의 남은 추가 질문까지 쓴다.** 입력창을 숨긴 페이지를 따로 만들어도
    주소를 고치면 그만이라 화면으로는 막히지 않는다.

    그래서 두 번째 난수를 낸다. 이 id 로 여는 응답(`SajuSharedReport`)에는 토큰도,
    생년월일도, 추가 질문도 실리지 않는다.

    ## 리포트가 있어야 발급한다

    아직 만드는 중이면 거절한다. 링크를 먼저 쥐여 주면 **받는 사람에게만 404 인**
    주소가 나가고, 보낸 쪽은 그 사실을 알 방법이 없다.

    ## 두 번 눌러도 같은 링크

    만료 확인을 하지 않는 것이 `saju_shares` 쪽과 다른 점이다. 이 링크는 주문과
    **함께** 죽으므로, 주문이 살아 있는 한 id 가 가리키는 것도 살아 있다.
    """
    order = await repo.get_by_token_hash(hash_access_token(token))
    if order is None:
        raise OrderNotFoundError()
    if order.status == "needs_attention":
        raise PaymentNeedsAttentionError()
    if order.status != "paid":
        raise ReportNotReadyError()

    if order.report_share_id is None:
        if await repo.get_report(order.id) is None:
            raise ReportGeneratingError()
        await repo.set_report_share_id(order, new_report_share_id())

    return SajuShareCreated(
        share_id=order.report_share_id or "",
        retention_days=settings.saju_order_retention_days,
    )


async def read_shared_report(share_id: str, repo: SajuOrderRepository) -> SajuSharedReport:
    """공유 링크로 리포트를 연다. **소유자를 묻지 않는다** — 링크가 곧 열쇠다.

    없는 링크·만료된 링크·아직 리포트가 없는 주문을 구분하지 않고 셋 다
    `OrderNotFoundError` 다. 구분해 주면 "있었지만 만료됐다" 가 곧 **그 사람이 이
    서비스에서 리포트를 샀다는 사실**을 아무에게나 확인해 주는 창구가 된다 —
    `saju_shares` 의 조회가 같은 이유로 둘을 합쳤다.

    좁히기는 여기서 손으로 하지 않는다. 저장된 값을 `SharedChartOut` 으로
    `model_validate` 하면 그 타입에 없는 `solar_date` 와 보정 분값이 **구조적으로**
    떨어진다. 지우는 코드를 적으면 필드가 하나 늘어나는 날 그 코드가 따라가지
    않지만, 타입은 따라간다.
    """
    order = await repo.get_by_report_share_id(share_id, _order_cutoffs())
    if order is None:
        raise OrderNotFoundError()

    report = await repo.get_report(order.id)
    if report is None:
        raise OrderNotFoundError()

    stored = report.chart or {}
    return SajuSharedReport(
        markdown=report.markdown,
        chart=SharedChartOut.model_validate(stored.get("chart") or {}),
        luck=LuckOut.model_validate(stored.get("luck") or {}),
        strength_verdict=str(stored.get("strength_verdict") or ""),
        source=report.source,  # type: ignore[arg-type]
        follow_ups=await _shared_follow_ups(order.id, repo),
        created_at=order.created_at.isoformat(),
        retention_days=settings.saju_order_retention_days,
    )


#: 공유 화면에 나갈 수 있는 턴의 상태. `pending` 이 빠진 이유는
#: `SharedFollowUpTurn` 주석에 있다 — 받은 사람은 기다릴 수 있는 쪽이 아니다.
_SHAREABLE_FOLLOW_UP_STATUSES = frozenset({"answered", "refused"})


async def _shared_follow_ups(
    order_id: str, repo: SajuOrderRepository
) -> list[SharedFollowUpTurn]:
    """끝난 추가 질문만 공유 모양으로 옮긴다.

    `list_follow_ups` 는 `failed` 를 이미 빼고 `pending` 은 **남긴다** — 구매자
    화면이 "답이 오는 중" 을 그려야 하기 때문이다. 공유 화면에는 그 턴이 있으면 안
    되므로 여기서 한 번 더 좁힌다.

    답이 비어 있는 턴도 뺀다. 상태가 `answered` 인데 본문이 없는 행은 없어야
    하지만, 있다면 그것은 **질문만 실려 나가는** 턴이다 — 구매자가 물은 내용만
    남고 답이 없으면 공유의 값어치는 없으면서 노출은 그대로다.
    """
    turns = await repo.list_follow_ups(order_id)
    return [
        SharedFollowUpTurn(
            question=turn.question,
            answer=turn.answer or "",
            status=turn.status,  # type: ignore[arg-type]
        )
        for turn in turns
        if turn.status in _SHAREABLE_FOLLOW_UP_STATUSES and (turn.answer or "").strip()
    ]


async def birth_for_token(token: str, repo: SajuOrderRepository) -> BirthInput:
    """토큰이 가리키는 주문의 생년월일시.

    추가 질문이 쓴다 — 유료 리포트에서는 사주를 서버가 갖고 있으므로 브라우저가
    생년월일시를 다시 보낼 이유가 없다. **결제된 주문에만** 답한다: 결제 전 주문의
    토큰으로 LLM 을 태울 수 있으면 결제를 건너뛰고 질문만 무한히 쓸 수 있다.
    """
    order = await repo.get_by_token_hash(hash_access_token(token))
    if order is None:
        raise OrderNotFoundError()
    if order.status != "paid":
        raise ReportNotReadyError()
    return BirthInput.model_validate(order.birth)
