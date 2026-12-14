"""포트원 V2 결제 조회. 공식 SDK(`portone-server-sdk`)를 감싼다.

## 승인 API 를 부르지 않는다 — 조회만 한다

포트원 V2 의 결제창 결제는 **결제창이 끝나는 순간 이미 승인되어 있다.** 서버가 할
일은 "정말 됐는가" 를 포트원에 직접 물어보는 것뿐이다. 브라우저가 "성공" 이라고
말하는 것은 아무 의미가 없다(누구나 그렇게 말할 수 있다).

## 이 모듈이 절대 하지 않는 것: 모르는 것을 실패라고 말하기

조회가 네트워크·타임아웃·인증 오류·5xx 로 끝나면 결제가 됐는지 **모른다.** 그것을
"결제 안 됨" 으로 보고하면 돈을 낸 고객이 거절 화면을 본다. 그래서 `unknown` 이
별도로 있고, 호출자는 그때 주문을 건드리지 않고 다시 시도하게 한다. 조회는 읽기라
몇 번을 다시 해도 결제 상태가 바뀌지 않는다.

반대로 `PAYMENT_NOT_FOUND` 는 **확정적인 답**이다 — 결제창을 열고 닫은 주문이다.
"""

import asyncio
import logging
from dataclasses import dataclass

from portone_server_sdk import PaymentClient
from portone_server_sdk.errors import PaymentNotFoundError
from portone_server_sdk.payment import (
    CancelledPayment,
    FailedPayment,
    PaidPayment,
    PartialCancelledPayment,
    Payment,
    PayPendingPayment,
    ReadyPayment,
    VirtualAccountIssuedPayment,
)

logger = logging.getLogger(__name__)

#: 조회 자체가 실패해 상태를 알 수 없을 때.
UNKNOWN = "UNKNOWN"
#: 포트원에 그 결제 id 가 없다(결제창을 열지 않았거나 닫았다).
NOT_FOUND = "NOT_FOUND"


@dataclass(frozen=True)
class PaymentLookup:
    #: 포트원 결제 상태(`PAID`·`READY`·`FAILED`·`CANCELLED` …) 또는 `NOT_FOUND`·`UNKNOWN`.
    status: str
    amount: int | None = None
    currency: str | None = None
    #: 결제가 거쳐 간 채널. 테스트 채널로 결제하고 실 상품을 받는 경로를 막는 데 쓴다.
    channel_key: str | None = None

    @property
    def unknown(self) -> bool:
        return self.status == UNKNOWN


class PortOneGateway:
    def __init__(self, client: PaymentClient, *, timeout_seconds: float) -> None:
        self._client = client
        self._timeout = timeout_seconds

    async def lookup(self, payment_id: str) -> PaymentLookup:
        """결제 하나의 현재 상태. 예외를 던지지 않는다 — 모르면 `UNKNOWN`."""
        try:
            # SDK 의 httpx 타임아웃은 60초 고정이다. 결제 화면이 그만큼 붙잡히지 않게
            # 우리 상한을 따로 건다.
            async with asyncio.timeout(self._timeout):
                payment = await self._client.get_payment_async(payment_id=payment_id)
        except PaymentNotFoundError:
            return PaymentLookup(status=NOT_FOUND)
        except Exception:  # noqa: BLE001 - 어떤 실패든 "모름" 이다(모듈 주석)
            # 결제 id 는 로그에 남겨도 된다(주문 id 와 같고 자격 증명이 아니다).
            logger.warning("포트원 결제 조회 실패 — 상태 미상 (%s)", payment_id, exc_info=True)
            return PaymentLookup(status=UNKNOWN)

        return _to_lookup(payment)


#: SDK 는 상태를 **클래스로** 구분한다 — `PaidPayment` 에는 `status` 속성이 없다.
_STATUS_BY_TYPE: tuple[tuple[type, str], ...] = (
    (CancelledPayment, "CANCELLED"),
    (FailedPayment, "FAILED"),
    (PartialCancelledPayment, "PARTIAL_CANCELLED"),
    (PayPendingPayment, "PAY_PENDING"),
    (ReadyPayment, "READY"),
    (VirtualAccountIssuedPayment, "VIRTUAL_ACCOUNT_ISSUED"),
)


def _to_lookup(payment: Payment) -> PaymentLookup:
    if isinstance(payment, PaidPayment):
        return PaymentLookup(
            status="PAID",
            amount=payment.amount.total,
            currency=payment.currency,
            channel_key=payment.channel.key,
        )
    for cls, status in _STATUS_BY_TYPE:
        if isinstance(payment, cls):
            return PaymentLookup(status=status)
    # 지금 SDK 는 모르는 상태를 만나면 역직렬화에서 `ValueError` 를 던지고, 그것은 위
    # `lookup` 이 `UNKNOWN` 으로 접는다. 타입이 `dict` 를 허용하므로 그 경우만 방어한다 —
    # 이름만 옮기고, 결제 완료로는 절대 보지 않는다.
    raw = payment.get("status") if isinstance(payment, dict) else None
    return PaymentLookup(status=raw if isinstance(raw, str) and raw != "PAID" else UNKNOWN)
