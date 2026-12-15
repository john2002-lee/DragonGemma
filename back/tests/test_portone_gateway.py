"""포트원 결제 조회 래퍼 — SDK 응답을 우리 어휘(`PaymentLookup`)로 옮기는가.

**SDK 를 가짜로 두지 않는다.** 실제 `PaymentClient` 에 httpx `MockTransport` 를 물려
포트원이 실제로 주는 모양의 JSON 을 흘린다. 그래야 SDK 의 역직렬화(필드 이름·
상태 판별)까지 이 테스트가 함께 본다 — 가짜 객체로는 우리가 SDK 를 잘못 읽어도
테스트가 같은 착각을 공유한다.
"""

import httpx
import pytest
from portone_server_sdk import PaymentClient

from app.integrations.payment.portone import PaymentLookup, PortOneGateway

CHANNEL_KEY = "channel-key-test-1"


def _paid_body(*, total: int = 1000, currency: str = "KRW", channel_key: str = CHANNEL_KEY):
    """포트원 V2 `GET /payments/{id}` 의 PAID 응답(필수 필드만)."""
    return {
        "status": "PAID",
        "id": "abc123",
        "transactionId": "tx-1",
        "merchantId": "merchant-1",
        "storeId": "store-1",
        "channel": {
            "type": "TEST",
            "id": "ch-1",
            "key": channel_key,
            "name": "KICC TEST",
            "pgProvider": "KICC_V2",
            "pgMerchantId": "T0000000",
        },
        "version": "V2",
        "requestedAt": "2026-12-14T00:00:00Z",
        "updatedAt": "2026-12-14T00:00:05Z",
        "statusChangedAt": "2026-12-14T00:00:05Z",
        "orderName": "AI Of Tellers 정밀 사주 리포트",
        "amount": {
            "total": total,
            "taxFree": 0,
            "vat": 91,
            "supply": 909,
            "discount": 0,
            "paid": total,
            "cancelled": 0,
            "cancelledTaxFree": 0,
        },
        "currency": currency,
        "customer": {},
        "origin": {"platformType": "PC", "ipAddress": "203.0.113.1"},
        "disputes": [],
        "isCulturalExpense": False,
        "paidAt": "2026-12-14T00:00:05Z",
        "pgTxId": "pg-tx-1",
    }


def _gateway(handler) -> PortOneGateway:
    client = PaymentClient(secret="test-secret")
    # SDK 는 자기 httpx 클라이언트를 만든다. 네트워크 대신 handler 로 답하게 바꾼다.
    client._async_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return PortOneGateway(client, timeout_seconds=5)


@pytest.mark.asyncio
async def test_paid_payment_is_read_with_amount_currency_and_channel():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_paid_body(total=1000))

    result = await _gateway(handler).lookup("abc123")

    assert result == PaymentLookup(
        status="PAID", amount=1000, currency="KRW", channel_key=CHANNEL_KEY
    )
    assert seen[0].url.path == "/payments/abc123"
    assert seen[0].headers["Authorization"] == "PortOne test-secret"


@pytest.mark.asyncio
async def test_not_paid_status_is_reported_as_is():
    def handler(_request: httpx.Request) -> httpx.Response:
        body = _paid_body()
        body.update(
            {
                "status": "FAILED",
                "failedAt": "2026-12-14T00:00:05Z",
                "failure": {"reason": "카드 한도 초과", "pgCode": "C1"},
            }
        )
        return httpx.Response(200, json=body)

    result = await _gateway(handler).lookup("abc123")

    assert result.status == "FAILED"
    assert not result.unknown


@pytest.mark.asyncio
async def test_missing_payment_is_not_found_not_unknown():
    """결제창을 열고 아무것도 안 한 주문. **확정적으로 안 된 것**이지 모르는 것이 아니다."""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, json={"type": "PAYMENT_NOT_FOUND", "message": "결제 건이 존재하지 않습니다."}
        )

    result = await _gateway(handler).lookup("abc123")

    assert result.status == "NOT_FOUND"
    assert not result.unknown


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"type": "UNAUTHORIZED", "message": "bad secret"}),
        httpx.Response(500, json={"type": "SOMETHING", "message": "boom"}),
        httpx.Response(502, text="<html>bad gateway</html>"),
    ],
)
@pytest.mark.asyncio
async def test_errors_we_cannot_interpret_are_unknown(response: httpx.Response):
    """인증 오류·5xx·HTML 본문 — 결제가 됐는지 **모른다.** 실패로 단정하지 않는다."""

    def handler(_request: httpx.Request) -> httpx.Response:
        return response

    result = await _gateway(handler).lookup("abc123")

    assert result.unknown


@pytest.mark.asyncio
async def test_network_failure_is_unknown():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    result = await _gateway(handler).lookup("abc123")

    assert result.unknown
