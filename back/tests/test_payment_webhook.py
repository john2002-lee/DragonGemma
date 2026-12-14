"""포트원 웹훅 — 서명을 확인하고, 결제 완료면 **같은 확인 경로**를 탄다.

웹훅이 있는 이유: 결제는 끝났는데 고객이 완료 화면에 돌아오지 못하는 경우(모바일
리다이렉트 중 창 닫기, 네트워크 끊김)가 있다. 그때도 주문은 `paid` 가 되어야 한다.

서명은 실제 SDK 의 검증(`portone_server_sdk.webhook.verify`)을 그대로 통과시킨다 —
여기서는 Standard Webhooks 규칙대로 서명을 만들어 보낸다.
"""

import base64
import hashlib
import hmac
import json
import time

import pytest

from app.core.config import settings
from app.services import saju_order_service, talisman_order_service
from app.services.payment_verification import PaymentVerificationUnavailableError
from app.services.payment_webhook_service import (
    WebhookDisabledError,
    WebhookRejectedError,
    handle_webhook,
)

RAW_SECRET = b"0123456789abcdef0123456789abcdef"
SECRET = "whsec_" + base64.b64encode(RAW_SECRET).decode()


def _signed(body: dict, *, secret: bytes = RAW_SECRET, timestamp: int | None = None):
    payload = json.dumps(body)
    msg_id = "msg_1"
    ts = str(timestamp if timestamp is not None else int(time.time()))
    digest = hmac.new(secret, f"{msg_id}.{ts}.{payload}".encode(), hashlib.sha256).digest()
    headers = {
        "webhook-id": msg_id,
        "webhook-timestamp": ts,
        "webhook-signature": "v1," + base64.b64encode(digest).decode(),
    }
    return payload, headers


def _paid_event(payment_id: str = "order1") -> dict:
    return {
        "type": "Transaction.Paid",
        "timestamp": "2026-12-14T00:00:05Z",
        "data": {"paymentId": payment_id, "storeId": "store-1", "transactionId": "tx-1"},
    }


class FakeRepo:
    def __init__(self, order_ids: set[str]):
        self.order_ids = order_ids

    async def get(self, order_id: str):
        return object() if order_id in self.order_ids else None


class Calls:
    def __init__(self, monkeypatch):
        self.saju: list[str] = []
        self.talisman: list[str] = []

        async def saju_confirm(*, order_id, repo, ask_llm):
            self.saju.append(order_id)

        async def talisman_confirm(*, order_id, repo):
            self.talisman.append(order_id)

        monkeypatch.setattr(saju_order_service, "confirm_payment", saju_confirm)
        monkeypatch.setattr(talisman_order_service, "confirm_payment", talisman_confirm)


@pytest.fixture(autouse=True)
def webhook_secret(monkeypatch):
    monkeypatch.setattr(settings, "portone_webhook_secret", SECRET)


@pytest.fixture
def calls(monkeypatch) -> Calls:
    return Calls(monkeypatch)


async def _handle(payload, headers, *, saju=(), talisman=()):
    return await handle_webhook(
        body=payload,
        headers=headers,
        saju_repo=FakeRepo(set(saju)),
        talisman_repo=FakeRepo(set(talisman)),
        ask_llm=None,
    )


class TestPaid:
    @pytest.mark.asyncio
    async def test_paid_saju_order_runs_the_saju_confirmation(self, calls):
        payload, headers = _signed(_paid_event("order1"))

        outcome = await _handle(payload, headers, saju={"order1"})

        assert outcome == "saju"
        assert calls.saju == ["order1"]
        assert calls.talisman == []

    @pytest.mark.asyncio
    async def test_paid_talisman_order_runs_the_talisman_confirmation(self, calls):
        payload, headers = _signed(_paid_event("order2"))

        outcome = await _handle(payload, headers, talisman={"order2"})

        assert outcome == "talisman"
        assert calls.talisman == ["order2"]

    @pytest.mark.asyncio
    async def test_unknown_payment_is_acknowledged_without_action(self, calls):
        """우리 주문이 아니다(다른 상점·삭제된 주문). 재전송받아도 달라질 것이 없다."""
        payload, headers = _signed(_paid_event("nope"))

        assert await _handle(payload, headers) == "unknown_order"
        assert calls.saju == calls.talisman == []

    @pytest.mark.asyncio
    async def test_other_events_are_acknowledged_without_action(self, calls):
        event = {
            "type": "Transaction.Ready",
            "timestamp": "2026-12-14T00:00:00Z",
            "data": {"paymentId": "order1", "storeId": "store-1", "transactionId": "tx-1"},
        }
        payload, headers = _signed(event)

        assert await _handle(payload, headers, saju={"order1"}) == "ignored"
        assert calls.saju == []

    @pytest.mark.asyncio
    async def test_verification_outage_propagates_so_portone_retries(self, monkeypatch):
        """조회를 못 했으면 200 을 주면 안 된다 — 포트원이 다시 보내게 둔다."""

        async def unavailable(**_kwargs):
            raise PaymentVerificationUnavailableError()

        monkeypatch.setattr(saju_order_service, "confirm_payment", unavailable)
        payload, headers = _signed(_paid_event("order1"))

        with pytest.raises(PaymentVerificationUnavailableError):
            await _handle(payload, headers, saju={"order1"})

    @pytest.mark.asyncio
    async def test_business_refusals_are_acknowledged(self, monkeypatch):
        """불일치(사람 몫)·미결제는 재전송해도 같은 답이다. 기록만 하고 200."""

        async def needs_attention(**_kwargs):
            raise saju_order_service.PaymentNeedsAttentionError()

        monkeypatch.setattr(saju_order_service, "confirm_payment", needs_attention)
        payload, headers = _signed(_paid_event("order1"))

        assert await _handle(payload, headers, saju={"order1"}) == "refused"


class TestSignature:
    @pytest.mark.asyncio
    async def test_wrong_signature_is_rejected(self, calls):
        payload, headers = _signed(_paid_event(), secret=b"another-secret-another-secret!!")

        with pytest.raises(WebhookRejectedError):
            await _handle(payload, headers, saju={"order1"})
        assert calls.saju == []

    @pytest.mark.asyncio
    async def test_tampered_body_is_rejected(self, calls):
        payload, headers = _signed(_paid_event("order1"))
        tampered = payload.replace("order1", "order9")

        with pytest.raises(WebhookRejectedError):
            await _handle(tampered, headers, saju={"order9"})
        assert calls.saju == []

    @pytest.mark.asyncio
    async def test_replayed_old_message_is_rejected(self, calls):
        payload, headers = _signed(_paid_event(), timestamp=int(time.time()) - 3600)

        with pytest.raises(WebhookRejectedError):
            await _handle(payload, headers, saju={"order1"})

    @pytest.mark.asyncio
    async def test_missing_headers_are_rejected(self, calls):
        payload, _headers = _signed(_paid_event())

        with pytest.raises(WebhookRejectedError):
            await _handle(payload, {}, saju={"order1"})

    @pytest.mark.asyncio
    async def test_closed_when_no_secret_is_configured(self, monkeypatch, calls):
        monkeypatch.setattr(settings, "portone_webhook_secret", None)
        payload, headers = _signed(_paid_event())

        with pytest.raises(WebhookDisabledError):
            await _handle(payload, headers, saju={"order1"})


class TestEndpoint:
    """HTTP 경로 — **원문 바이트**로 서명을 검증하는지, 상태 코드가 규칙대로인지."""

    def _client(self):
        from httpx import ASGITransport, AsyncClient

        from app.api.deps import get_saju_order_repository, get_talisman_repository
        from app.main import create_app

        app = create_app()
        app.dependency_overrides[get_saju_order_repository] = lambda: FakeRepo({"order1"})
        app.dependency_overrides[get_talisman_repository] = lambda: FakeRepo(set())
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    @pytest.mark.asyncio
    async def test_valid_paid_webhook_is_acknowledged(self, calls):
        payload, headers = _signed(_paid_event("order1"))

        async with self._client() as client:
            response = await client.post(
                "/api/v1/payments/portone/webhook", content=payload, headers=headers
            )

        assert response.status_code == 200
        assert calls.saju == ["order1"]

    @pytest.mark.asyncio
    async def test_bad_signature_is_400(self, calls):
        payload, headers = _signed(_paid_event("order1"), secret=b"x" * 32)

        async with self._client() as client:
            response = await client.post(
                "/api/v1/payments/portone/webhook", content=payload, headers=headers
            )

        assert response.status_code == 400
        assert calls.saju == []

    @pytest.mark.asyncio
    async def test_verification_outage_is_503_so_portone_retries(self, monkeypatch):
        async def unavailable(**_kwargs):
            raise PaymentVerificationUnavailableError()

        monkeypatch.setattr(saju_order_service, "confirm_payment", unavailable)
        payload, headers = _signed(_paid_event("order1"))

        async with self._client() as client:
            response = await client.post(
                "/api/v1/payments/portone/webhook", content=payload, headers=headers
            )

        assert response.status_code == 503

    @pytest.mark.asyncio
    async def test_non_utf8_body_is_400_not_500(self, calls):
        _payload, headers = _signed(_paid_event("order1"))

        async with self._client() as client:
            response = await client.post(
                "/api/v1/payments/portone/webhook", content=b"\xff\xfe\x00", headers=headers
            )

        assert response.status_code == 400
