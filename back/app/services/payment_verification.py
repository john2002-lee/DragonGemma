"""결제 판정 — 포트원이 "결제됐다" 고 한 것이 **이 주문의 값**인가.

사주·부적 승인이 같은 판정을 쓴다. 판정 뒤의 처리(주문 상태 바꾸기·전달)는 각
서비스가 한다 — 둘의 주문 저장소와 에러 어휘가 다르기 때문이다.

## 네 가지 결론

- `PAID`     — PAID 이고 금액·통화·채널이 모두 맞다. 판다.
- `NOT_PAID` — 결제가 확정적으로 안 됐다(없음·대기·실패·취소). 주문은 그대로 두고
  다시 결제할 수 있게 한다.
- `MISMATCH` — 돈은 나갔는데 우리가 판 값이 아니다(금액 조작, 다른 통화, 테스트
  채널). 팔지도 거절하지도 않고 **사람에게 넘긴다**(자동 환불 없음).
- `UNKNOWN`  — 조회가 실패해 모른다. 주문을 건드리지 않고 다시 시도하게 한다.
"""

from enum import StrEnum
from functools import lru_cache

from portone_server_sdk import PaymentClient

from app.core.config import settings
from app.core.exceptions import AppError
from app.integrations.payment.portone import PaymentLookup, PortOneGateway
from app.schemas.payment import PortOneCheckout

_CURRENCY = "KRW"


class PaymentVerificationUnavailableError(AppError):
    """포트원에 결제 상태를 물었는데 답을 받지 못했다. **실패가 아니라 모름이다.**

    주문을 건드리지 않으므로 다시 시도하면 된다 — 조회는 읽기라 몇 번을 해도 결제
    상태가 바뀌지 않는다. "결제 실패" 로 말하면 돈을 낸 고객이 다시 결제한다.
    """

    status_code = 503
    code = "payment_verification_unavailable"
    message = (
        "결제 확인이 지연되고 있습니다. 다시 결제하지 마시고 잠시 후 다시 확인해 주세요."
    )


class Verdict(StrEnum):
    PAID = "paid"
    NOT_PAID = "not_paid"
    MISMATCH = "mismatch"
    UNKNOWN = "unknown"


@lru_cache(maxsize=1)
def gateway() -> PortOneGateway:
    """설정으로 게이트웨이를 **한 번** 만든다. 테스트가 이 함수를 바꿔 끼운다.

    캐시하는 이유: SDK 의 `PaymentClient` 는 만들 때마다 httpx 클라이언트를 여러 개
    연다. 확인 요청마다 새로 만들면 연결 풀이 쌓이고 TLS 연결을 재사용하지 못한다.
    """
    return PortOneGateway(
        PaymentClient(secret=settings.portone_api_secret or ""),
        timeout_seconds=settings.http_timeout_seconds,
    )


async def verify(payment_id: str, *, expected_amount: int) -> Verdict:
    return judge(await gateway().lookup(payment_id), expected_amount=expected_amount)


def judge(lookup: PaymentLookup, *, expected_amount: int) -> Verdict:
    if lookup.unknown:
        return Verdict.UNKNOWN
    if lookup.status != "PAID":
        return Verdict.NOT_PAID
    if (
        lookup.amount != expected_amount
        or lookup.currency != _CURRENCY
        or lookup.channel_key != settings.portone_channel_key
    ):
        return Verdict.MISMATCH
    return Verdict.PAID


def uses_portone() -> bool:
    return settings.payment_provider == "portone"


def checkout_info() -> PortOneCheckout | None:
    """브라우저가 결제창을 열 값. 스텁이면 `None` — 화면은 확인 팝업을 띄운다."""
    if not uses_portone():
        return None
    return PortOneCheckout(
        store_id=settings.portone_store_id or "",
        channel_key=settings.portone_channel_key or "",
    )
