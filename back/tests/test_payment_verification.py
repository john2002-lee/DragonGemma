"""결제 판정 — 포트원이 말한 결제가 **이 주문의 값**인가.

조회 결과(`PaymentLookup`)를 가짜 게이트웨이로 흘리고 판정만 본다. 조회 자체의
해석은 `test_portone_gateway.py` 가 실제 SDK 로 본다.
"""

import pytest

from app.core.config import Settings, settings
from app.integrations.payment.portone import NOT_FOUND, UNKNOWN, PaymentLookup
from app.services import payment_verification
from app.services.payment_verification import Verdict, checkout_info, verify

CHANNEL = "channel-live-1"


class FakeGateway:
    def __init__(self, result: PaymentLookup):
        self.result = result
        self.asked: list[str] = []

    async def lookup(self, payment_id: str) -> PaymentLookup:
        self.asked.append(payment_id)
        return self.result


@pytest.fixture(autouse=True)
def portone(monkeypatch):
    monkeypatch.setattr(settings, "payment_provider", "portone")
    monkeypatch.setattr(settings, "portone_store_id", "store-1")
    monkeypatch.setattr(settings, "portone_channel_key", CHANNEL)
    monkeypatch.setattr(settings, "portone_api_secret", "api-secret")


def _use(monkeypatch, result: PaymentLookup) -> FakeGateway:
    gateway = FakeGateway(result)
    monkeypatch.setattr(payment_verification, "gateway", lambda: gateway)
    return gateway


def _paid(**overrides) -> PaymentLookup:
    values = {"status": "PAID", "amount": 1000, "currency": "KRW", "channel_key": CHANNEL}
    values.update(overrides)
    return PaymentLookup(**values)


class TestVerify:
    @pytest.mark.asyncio
    async def test_paid_with_matching_amount_currency_and_channel(self, monkeypatch):
        gateway = _use(monkeypatch, _paid())

        assert await verify("order1", expected_amount=1000) is Verdict.PAID
        assert gateway.asked == ["order1"]

    @pytest.mark.parametrize("status", [NOT_FOUND, "READY", "FAILED", "CANCELLED", "PAY_PENDING"])
    @pytest.mark.asyncio
    async def test_anything_but_paid_is_not_paid(self, monkeypatch, status):
        _use(monkeypatch, PaymentLookup(status=status))

        assert await verify("order1", expected_amount=1000) is Verdict.NOT_PAID

    @pytest.mark.asyncio
    async def test_lookup_failure_is_unknown_not_a_refusal(self, monkeypatch):
        _use(monkeypatch, PaymentLookup(status=UNKNOWN))

        assert await verify("order1", expected_amount=1000) is Verdict.UNKNOWN

    @pytest.mark.parametrize(
        "lookup",
        [
            _paid(amount=100),  # 100원으로 1,000원짜리를 사려는 시도
            _paid(currency="USD"),
            # 공개된 **테스트** 채널키로 결제하고 실 상품을 받는 경로
            _paid(channel_key="channel-test-1"),
            _paid(channel_key=None),
        ],
    )
    @pytest.mark.asyncio
    async def test_paid_but_not_for_this_order_is_a_mismatch(self, monkeypatch, lookup):
        """돈은 나갔지만 우리가 판 값이 아니다 — 실패도 성공도 아니고 사람이 볼 일이다."""
        _use(monkeypatch, lookup)

        assert await verify("order1", expected_amount=1000) is Verdict.MISMATCH


class TestCheckoutInfo:
    def test_portone_mode_gives_the_browser_what_it_needs(self):
        info = checkout_info()

        assert info is not None
        assert info.store_id == "store-1"
        assert info.channel_key == CHANNEL

    def test_stub_mode_has_no_checkout(self, monkeypatch):
        monkeypatch.setattr(settings, "payment_provider", "stub")

        assert checkout_info() is None


class TestPaymentEnabled:
    """`saju_payment_enabled` — 주문을 받을 수 있는가. **설정이 빠지면 닫힌다.**"""

    def _settings(self, **values) -> Settings:
        base = {"saju_access_token_secret": "s3cret", "_env_file": None}
        base.update(values)
        return Settings(**base)

    def test_default_provider_is_portone_so_a_bare_server_does_not_sell_for_free(
        self, monkeypatch
    ):
        # conftest loads the developer's .env into os.environ — clear the PortOne keys.
        for name in (
            "PAYMENT_PROVIDER",
            "PORTONE_STORE_ID",
            "PORTONE_CHANNEL_KEY",
            "PORTONE_API_SECRET",
        ):
            monkeypatch.delenv(name, raising=False)
        s = self._settings()

        assert s.payment_provider == "portone"
        assert not s.saju_payment_enabled

    def test_portone_needs_store_channel_and_secret(self):
        full = {
            "payment_provider": "portone",
            "portone_store_id": "store-1",
            "portone_channel_key": CHANNEL,
            "portone_api_secret": "api-secret",
        }
        assert self._settings(**full).saju_payment_enabled
        for missing in ("portone_store_id", "portone_channel_key", "portone_api_secret"):
            assert not self._settings(**{**full, missing: None}).saju_payment_enabled

    def test_stub_needs_only_the_token_secret(self):
        assert self._settings(payment_provider="stub").saju_payment_enabled

    def test_nothing_sells_without_the_token_secret(self):
        assert not self._settings(
            payment_provider="stub", saju_access_token_secret=None
        ).saju_payment_enabled
