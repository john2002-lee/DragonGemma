"""포트원 웹훅 — 결제 완료 알림을 받아 **같은 확인 경로**를 태운다.

## 왜 필요한가

결제는 끝났는데 고객이 완료 화면으로 돌아오지 못하는 경우가 있다(모바일 리다이렉트
중 창 닫기, 네트워크 끊김). 브라우저만 믿으면 그 주문은 돈만 받고 `pending` 에
남는다. 웹훅은 그 빈틈을 메운다.

## 웹훅 본문을 믿지 않는다

서명이 맞아도 본문에서 쓰는 것은 결제 id 하나다. 결제가 정말 됐는지·얼마인지는
`confirm_payment` 가 포트원에 **다시 물어** 확인한다 — 브라우저 경로와 같은 판정이다.
둘 중 어느 쪽이 먼저 와도, 둘 다 와도 결과는 같다(이미 `paid` 면 다시 처리하지 않는다).

## 응답 규칙 — 포트원은 2xx 가 아니면 다시 보낸다

- 서명 불일치·헤더 누락·오래된 메시지 → 400(`WebhookRejectedError`). 다시 보내도 같다.
- 시크릿 미설정 → 503. 설정하면 재전송이 들어온다.
- 결제 조회 실패 → 503(`PaymentVerificationUnavailableError` 가 그대로 올라간다). 재전송을 받는다.
- 결제 완료가 아닌 이벤트, 우리 주문이 아닌 결제, 불일치·미결제 판정 → 200. 다시 받아도
  달라질 것이 없다. 불일치는 주문이 이미 `needs_attention` 이라 사람이 본다.
"""

import logging
from collections.abc import Mapping

from portone_server_sdk import webhook as portone_webhook

from app.core.config import settings
from app.core.exceptions import AppError
from app.repositories.saju_order import SajuOrderRepository
from app.repositories.talisman import TalismanRepository
from app.services import saju_order_service, talisman_order_service

logger = logging.getLogger(__name__)


class WebhookDisabledError(AppError):
    status_code = 503
    code = "payment_webhook_disabled"
    message = "웹훅을 받을 수 없는 상태입니다."


class WebhookRejectedError(AppError):
    status_code = 400
    code = "payment_webhook_invalid"
    message = "웹훅 서명을 확인할 수 없습니다."


#: 판정은 끝났고 재전송해도 같은 답인 거절들. 200 으로 받고 기록만 한다.
_SETTLED_REFUSALS: tuple[type[AppError], ...] = (
    saju_order_service.PaymentNeedsAttentionError,
    saju_order_service.ReportNotReadyError,
    talisman_order_service.TalismanPaymentNeedsAttentionError,
    talisman_order_service.TalismanPaymentNotConfirmedError,
)


async def handle_webhook(
    *,
    body: str,
    headers: Mapping[str, str],
    saju_repo: SajuOrderRepository,
    talisman_repo: TalismanRepository,
    ask_llm,  # noqa: ANN001 - `(system, user) -> str` 코루틴
) -> str:
    """처리 결과를 짧은 이름으로 돌려준다(로그·테스트용): `saju`·`talisman`·
    `unknown_order`·`ignored`·`refused`."""
    secret = (settings.portone_webhook_secret or "").strip()
    if not secret:
        raise WebhookDisabledError()

    try:
        event = portone_webhook.verify(secret, body, headers)
    except (portone_webhook.WebhookVerificationError, portone_webhook.InvalidInputError) as exc:
        logger.warning("포트원 웹훅 서명 검증 실패 — %s", exc)
        raise WebhookRejectedError() from exc
    except ValueError as exc:  # 서명은 맞는데 본문이 JSON 이 아니다
        raise WebhookRejectedError() from exc

    if not isinstance(event, portone_webhook.WebhookTransactionPaid):
        return "ignored"

    payment_id = event.data.payment_id
    try:
        if await saju_repo.get(payment_id) is not None:
            await saju_order_service.confirm_payment(
                order_id=payment_id, repo=saju_repo, ask_llm=ask_llm
            )
            return "saju"
        if await talisman_repo.get(payment_id) is not None:
            await talisman_order_service.confirm_payment(order_id=payment_id, repo=talisman_repo)
            return "talisman"
    except _SETTLED_REFUSALS as exc:
        logger.warning("포트원 웹훅 — 주문 %s 확인 거절 (%s)", payment_id, exc.code)
        return "refused"

    logger.info("포트원 웹훅 — 우리 주문이 아닌 결제 %s", payment_id)
    return "unknown_order"
