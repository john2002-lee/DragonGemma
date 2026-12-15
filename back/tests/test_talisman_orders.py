"""부적 판매 — 주문·승인·다운로드의 계약 테스트.

사주 리포트 결제(`test_saju_orders.py`)와 같은 방식이다: 저장소와 토스를 가짜로 두고
**분기**를 본다. 이 파일이 지키는 약속은 셋이다.

1. 돈을 받기 전에는 원본 바이트에 닿는 경로가 없다.
2. 같은 결제를 두 번 긁지 않고, 모르는 결과를 실패로 단정하지 않는다.
3. 원본이 올라와 있지 않은 부적은 팔지 않는다 — 받을 수 없는 것을 팔면 안 된다.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import settings
from app.domain.talisman.catalog import TALISMANS, find_talisman
from app.integrations.payment.portone import NOT_FOUND, UNKNOWN, PaymentLookup
from app.services import payment_verification
from app.services.payment_verification import PaymentVerificationUnavailableError
from app.services.talisman_order_service import (
    DownloadExpiredError,
    TalismanAlreadyDownloadedError,
    TalismanAssetMissingError,
    TalismanNotFoundError,
    TalismanOrderNotFoundError,
    TalismanPaymentDisabledError,
    TalismanPaymentNeedsAttentionError,
    TalismanPaymentNotConfirmedError,
    confirm_payment,
    create_order,
    download,
    read_order,
)
from scripts.repo_paths import saju_front_dir

PAID_AT = datetime(2026, 10, 20, 3, 0, tzinfo=UTC)


@dataclass
class FakeOrder:
    id: str = "order-1"
    talisman_id: str = "jinheung"
    amount: int = 3000
    status: str = "pending"
    idempotency_key: str = "idem-1"
    payment_key: str | None = None
    attention_reason: str | None = None
    paid_at: datetime | None = None
    created_at: datetime = PAID_AT
    downloaded_at: datetime | None = None


@dataclass
class FakeAsset:
    talisman_id: str
    content: bytes
    media_type: str = "image/png"
    filename: str = "jinheung.png"


class FakeRepo:
    def __init__(self, order: FakeOrder | None = None, assets: dict[str, FakeAsset] | None = None):
        self.order = order
        self.assets = (
            assets
            if assets is not None
            else {
                t.id: FakeAsset(t.id, f"PNG-{t.id}".encode(), filename=f"{t.id}.png")
                for t in TALISMANS
            }
        )
        self.created: list[dict] = []
        self.marked_paid = 0
        self.attention: list[str] = []
        self.token_hashes: list[str] = []

    async def create(self, *, order_id, talisman_id, amount, access_token_hash):
        self.created.append({"order_id": order_id, "talisman_id": talisman_id, "amount": amount})
        self.order = FakeOrder(id=order_id, talisman_id=talisman_id, amount=amount)
        return self.order

    async def get(self, order_id):
        return self.order if self.order and self.order.id == order_id else None

    async def get_by_token_hash(self, token_hash):
        self.token_hashes.append(token_hash)
        return self.order

    async def mark_paid(self, order, payment_key, paid_at):
        self.marked_paid += 1
        order.status, order.payment_key, order.paid_at = "paid", payment_key, paid_at
        return order

    async def mark_needs_attention(self, order, reason):
        """실제 저장소처럼 **`pending` 일 때만** 바꾼다. 바꿨는지를 돌려준다."""
        if order.status != "pending":
            return False
        self.attention.append(reason)
        order.status = "needs_attention"
        return True

    async def claim_download(self, order, now):
        """실제 저장소처럼 **아직 안 받은 결제 주문만** 표시한다. 표시했는지를 돌려준다."""
        if order.status != "paid" or order.downloaded_at is not None:
            return False
        order.downloaded_at = now
        return True

    async def has_asset(self, talisman_id):
        return talisman_id in self.assets

    async def get_asset(self, talisman_id):
        return self.assets.get(talisman_id)


@pytest.fixture(autouse=True)
def selling(monkeypatch: pytest.MonkeyPatch) -> None:
    """주문을 받을 수 있는 상태(스텁 결제). 포트원 경로는 `portone` 픽스처가 바꾼다."""
    monkeypatch.setattr(settings, "saju_access_token_secret", "s3cret", raising=False)
    monkeypatch.setattr(settings, "payment_provider", "stub")


CHANNEL = "channel-live-1"


class FakeGateway:
    def __init__(self, result: PaymentLookup):
        self.result = result
        self.asked: list[str] = []

    async def lookup(self, payment_id: str) -> PaymentLookup:
        self.asked.append(payment_id)
        return self.result


@pytest.fixture
def portone(monkeypatch: pytest.MonkeyPatch) -> FakeGateway:
    monkeypatch.setattr(settings, "payment_provider", "portone")
    monkeypatch.setattr(settings, "portone_store_id", "store-1")
    monkeypatch.setattr(settings, "portone_channel_key", CHANNEL)
    monkeypatch.setattr(settings, "portone_api_secret", "api-secret")
    gateway = FakeGateway(
        PaymentLookup(status="PAID", amount=3000, currency="KRW", channel_key=CHANNEL)
    )
    monkeypatch.setattr(payment_verification, "gateway", lambda: gateway)
    return gateway


# ---------------------------------------------------------------------------


class TestCatalog:
    def test_three_talismans_in_display_order(self):
        assert [t.id for t in TALISMANS] == ["jinheung", "heukgeum", "silver"]
        assert [t.name for t in TALISMANS] == ["진흥부적", "흑금수호인장", "실버수호창"]

    def test_unknown_id_is_none(self):
        assert find_talisman("jinheung") is TALISMANS[0]
        assert find_talisman("../etc/passwd") is None

    def test_price_is_set_by_code(self):
        assert settings.talisman_price == 3000


_FRONT = saju_front_dir() / "src"


class TestFrontAgrees:
    """화면이 적는 값과 서버가 받는 값이 같은가.

    가격과 상품명은 서버가 정하지만 화면에도 적혀 있다(약관·카드). 한쪽만 고치면
    화면은 3,000원이라 적고 결제창은 다른 금액을 열거나, 카드 명세서의 이름이
    사이트에 없게 된다. 프런트 파일을 직접 읽어 대조한다.
    """

    def test_display_price_and_days_match(self):
        legal = (_FRONT / "shared" / "legal" / "talisman.ts").read_text(encoding="utf-8")
        assert f"TALISMAN_PRICE = {settings.talisman_price};" in legal
        assert f"TALISMAN_DOWNLOAD_DAYS = {settings.talisman_download_days};" in legal

    def test_needs_attention_sentence_matches_the_terms(self):
        """화면이 띄우는 환불 약속은 약관 제6조(`REFUND_ON_FAILURE`)와 같은 문장이어야 한다."""
        refund = (_FRONT / "shared" / "legal" / "refund.ts").read_text(encoding="utf-8")
        promise = TalismanPaymentNeedsAttentionError.message.split(". ", 1)[1]
        assert f'"{promise}"' in refund

    def test_names_match_the_order_names(self):
        legal = (_FRONT / "shared" / "legal" / "talisman.ts").read_text(encoding="utf-8")
        for t in TALISMANS:
            pattern = rf'id:\s*"{re.escape(t.id)}",\s*name:\s*"{re.escape(t.name)}",'
            assert re.search(pattern, legal), t.id


class TestCreateOrder:
    async def test_server_sets_the_amount_and_order_name(self):
        repo = FakeRepo()
        created = await create_order("heukgeum", repo)

        assert created.amount == 3000
        assert created.order_name == "흑금수호인장"
        assert repo.created == [
            {"order_id": created.order_id, "talisman_id": "heukgeum", "amount": 3000}
        ]

    async def test_unknown_talisman_is_refused(self):
        repo = FakeRepo()
        with pytest.raises(TalismanNotFoundError):
            await create_order("gold", repo)
        assert repo.created == []

    async def test_does_not_sell_what_it_cannot_deliver(self):
        """원본이 올라와 있지 않으면 주문을 만들지 않는다 — 결제 뒤에 줄 것이 없다."""
        repo = FakeRepo(assets={})
        with pytest.raises(TalismanAssetMissingError):
            await create_order("silver", repo)
        assert repo.created == []

    async def test_closed_when_orders_are_not_configured(self, monkeypatch):
        monkeypatch.setattr(settings, "saju_access_token_secret", None, raising=False)
        with pytest.raises(TalismanPaymentDisabledError):
            await create_order("jinheung", FakeRepo())


class TestConfirmPayment:
    """승인 **스텁**. PG 연동이 없는 동안 확인 버튼 = 결제 완료로 본다."""

    async def test_pending_order_becomes_paid_with_paid_at(self):
        """`paid_at` 이 다운로드 기한(7일)의 기준이다 — 비면 기한이 어긋난다."""
        repo = FakeRepo(FakeOrder())

        confirmed = await confirm_payment(order_id="order-1", repo=repo)

        assert repo.marked_paid == 1
        assert repo.order.status == "paid"
        assert repo.order.payment_key is None
        assert repo.order.paid_at is not None
        assert confirmed.access_token

    async def test_already_paid_is_not_marked_again(self):
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT))

        first = await confirm_payment(order_id="order-1", repo=repo)
        second = await confirm_payment(order_id="order-1", repo=repo)

        assert repo.marked_paid == 0
        assert repo.order.paid_at == PAID_AT
        assert first.access_token == second.access_token

    async def test_needs_attention_order_is_refused(self):
        repo = FakeRepo(FakeOrder(status="needs_attention"))

        with pytest.raises(TalismanPaymentNeedsAttentionError):
            await confirm_payment(order_id="order-1", repo=repo)
        assert repo.marked_paid == 0

    async def test_unknown_order(self):
        with pytest.raises(TalismanOrderNotFoundError):
            await confirm_payment(order_id="nope", repo=FakeRepo())

    async def test_refused_when_orders_are_disabled(self, monkeypatch):
        monkeypatch.setattr(settings, "saju_access_token_secret", None, raising=False)
        repo = FakeRepo(FakeOrder())

        with pytest.raises(TalismanPaymentDisabledError):
            await confirm_payment(order_id="order-1", repo=repo)
        assert repo.marked_paid == 0


class TestConfirmPaymentPortOne:
    """포트원 모드 — 포트원에 직접 물어 이 주문의 값으로 결제됐을 때만 판다."""

    async def test_verified_payment_marks_paid_with_the_payment_id(self, portone):
        repo = FakeRepo(FakeOrder())

        confirmed = await confirm_payment(order_id="order-1", repo=repo)

        assert portone.asked == ["order-1"]
        assert repo.order.status == "paid"
        assert repo.order.payment_key == "order-1"
        assert repo.order.paid_at is not None
        assert confirmed.access_token

    @pytest.mark.parametrize("status", [NOT_FOUND, "READY", "FAILED", "CANCELLED"])
    async def test_unpaid_order_stays_pending(self, portone, status):
        portone.result = PaymentLookup(status=status)
        repo = FakeRepo(FakeOrder())

        with pytest.raises(TalismanPaymentNotConfirmedError):
            await confirm_payment(order_id="order-1", repo=repo)

        assert repo.marked_paid == 0
        assert repo.order.status == "pending"

    async def test_lookup_failure_is_retryable_and_touches_nothing(self, portone):
        portone.result = PaymentLookup(status=UNKNOWN)
        repo = FakeRepo(FakeOrder())

        with pytest.raises(PaymentVerificationUnavailableError):
            await confirm_payment(order_id="order-1", repo=repo)

        assert repo.marked_paid == 0
        assert repo.attention == []
        assert repo.order.status == "pending"

    async def test_paid_with_the_wrong_channel_goes_to_a_human(self, portone):
        """공개된 테스트 채널키로 결제하고 실 상품을 받으려는 경로."""
        portone.result = PaymentLookup(
            status="PAID", amount=3000, currency="KRW", channel_key="channel-test-1"
        )
        repo = FakeRepo(FakeOrder())

        with pytest.raises(TalismanPaymentNeedsAttentionError):
            await confirm_payment(order_id="order-1", repo=repo)

        assert repo.marked_paid == 0
        assert len(repo.attention) == 1


class TestCheckoutInOrder:
    """주문 생성 응답이 결제 방식을 알려 준다 — 화면이 결제창을 열지 팝업을 띄울지."""

    async def test_portone_mode_returns_store_and_channel(self, portone):
        created = await create_order("jinheung", FakeRepo())

        assert created.checkout is not None
        assert created.checkout.store_id == "store-1"
        assert created.checkout.channel_key == CHANNEL

    async def test_stub_mode_has_no_checkout(self):
        created = await create_order("jinheung", FakeRepo())

        assert created.checkout is None

    async def test_order_id_is_an_alphanumeric_payment_id(self):
        """주문 id 가 곧 결제 id 다. PG 가 특수문자를 막아도 통과하도록 영문·숫자만 쓴다."""
        created = await create_order("jinheung", FakeRepo())

        assert re.fullmatch(r"[A-Za-z0-9]+", created.order_id)


class TestDownload:
    async def test_paid_order_gets_the_original_bytes(self):
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT))
        file = await download("token", repo, now=PAID_AT + timedelta(hours=1))

        assert file.content == b"PNG-jinheung"
        assert file.media_type == "image/png"
        assert file.filename == "jinheung.png"

    async def test_only_one_download_per_order(self):
        """일회 다운로드 — 두 번째 요청에는 바이트가 나가지 않는다."""
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT))
        await download("t", repo, now=PAID_AT)
        assert repo.order.downloaded_at == PAID_AT

        with pytest.raises(TalismanAlreadyDownloadedError) as exc:
            await download("t", repo, now=PAID_AT + timedelta(minutes=1))
        assert exc.value.status_code == 410

    async def test_missing_asset_does_not_burn_the_download(self):
        """원본이 없어 못 준 요청이 1회분을 써 버리면, 원본을 올린 뒤에도 못 받는다."""
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT), assets={})
        with pytest.raises(TalismanAssetMissingError):
            await download("t", repo, now=PAID_AT)
        assert repo.order.downloaded_at is None

    async def test_expired_request_does_not_burn_the_download(self):
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT))
        with pytest.raises(DownloadExpiredError):
            await download("t", repo, now=PAID_AT + timedelta(days=8))
        assert repo.order.downloaded_at is None

    async def test_token_is_looked_up_by_hash_never_in_plain(self):
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT))
        await download("plain-token", repo, now=PAID_AT)
        assert repo.token_hashes and "plain-token" not in repo.token_hashes

    @pytest.mark.parametrize("status", ["pending", "needs_attention"])
    async def test_unpaid_order_cannot_reach_the_bytes(self, status):
        repo = FakeRepo(FakeOrder(status=status))
        with pytest.raises((TalismanPaymentNotConfirmedError, TalismanPaymentNeedsAttentionError)):
            await download("token", repo, now=PAID_AT)

    async def test_unknown_token(self):
        with pytest.raises(TalismanOrderNotFoundError):
            await download("token", FakeRepo(None), now=PAID_AT)

    async def test_window_is_seven_days_from_payment(self):
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT))
        days = settings.talisman_download_days
        assert days == 7

        last_moment = PAID_AT + timedelta(days=days) - timedelta(seconds=1)
        assert (await download("t", repo, now=last_moment)).content

        fresh = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT))
        with pytest.raises(DownloadExpiredError):
            await download("t", fresh, now=PAID_AT + timedelta(days=days))

    async def test_window_never_renews_when_paid_at_is_missing(self):
        """사람이 상태만 `paid` 로 고친 행 — 기간을 '지금부터' 세면 영구 링크가 된다."""
        month_ago = datetime.now(UTC) - timedelta(days=30)
        repo = FakeRepo(FakeOrder(status="paid", paid_at=None, created_at=month_ago))
        with pytest.raises(DownloadExpiredError):
            await download("t", repo)

    async def test_missing_asset_after_payment_is_not_a_404(self):
        """결제됐는데 원본이 사라졌다면 **우리 쪽 문제**다. 없는 주문처럼 답하면 안 된다."""
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT), assets={})
        with pytest.raises(TalismanAssetMissingError):
            await download("t", repo, now=PAID_AT)


class TestReadOrder:
    async def test_paid_order_reports_name_and_expiry(self):
        repo = FakeRepo(FakeOrder(talisman_id="silver", status="paid", paid_at=PAID_AT))
        out = await read_order("t", repo, now=PAID_AT)

        assert out.talisman_id == "silver"
        assert out.name == "실버수호창"
        assert out.download_expires_at == PAID_AT + timedelta(days=7)
        assert out.expired is False
        assert out.downloaded is False

    async def test_downloaded_order_says_so(self):
        order = FakeOrder(status="paid", paid_at=PAID_AT, downloaded_at=PAID_AT)
        out = await read_order("t", FakeRepo(order), now=PAID_AT)
        assert out.downloaded is True

    async def test_expired_order_still_reads_but_says_so(self):
        repo = FakeRepo(FakeOrder(status="paid", paid_at=PAID_AT))
        out = await read_order("t", repo, now=PAID_AT + timedelta(days=8))
        assert out.expired is True

    async def test_unpaid_order_is_not_ready(self):
        with pytest.raises(TalismanPaymentNotConfirmedError):
            await read_order("t", FakeRepo(FakeOrder()), now=PAID_AT)


# ---------------------------------------------------------------------------
# HTTP — 라우터가 바이트를 어떻게 내보내는가
# ---------------------------------------------------------------------------


@pytest.fixture
def http(request):
    from httpx import ASGITransport, AsyncClient

    from app.api.deps import get_talisman_repository
    from app.main import create_app

    repo: FakeRepo = request.param
    app = create_app()
    app.dependency_overrides[get_talisman_repository] = lambda: repo
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _paid_now() -> FakeOrder:
    return FakeOrder(status="paid", paid_at=datetime.now(UTC))


class TestHttp:
    @pytest.mark.parametrize("http", [FakeRepo(_paid_now())], indirect=True)
    async def test_download_is_an_uncached_attachment(self, http):
        async with http as client:
            res = await client.get("/api/v1/talismans/orders/tok/download")

        assert res.status_code == 200
        assert res.content == b"PNG-jinheung"
        assert res.headers["content-type"] == "image/png"
        assert res.headers["content-disposition"] == 'attachment; filename="jinheung.png"'
        assert "no-store" in res.headers["cache-control"]

    @pytest.mark.parametrize("http", [FakeRepo(_paid_now())], indirect=True)
    async def test_second_download_is_410_without_bytes(self, http):
        async with http as client:
            first = await client.get("/api/v1/talismans/orders/tok/download")
            second = await client.get("/api/v1/talismans/orders/tok/download")

        assert first.status_code == 200
        assert second.status_code == 410
        assert second.json()["error"]["code"] == "talisman_already_downloaded"
        assert b"PNG" not in second.content

    @pytest.mark.parametrize("http", [FakeRepo(FakeOrder())], indirect=True)
    async def test_unpaid_download_is_409_without_bytes(self, http):
        async with http as client:
            res = await client.get("/api/v1/talismans/orders/tok/download")

        assert res.status_code == 409
        assert b"PNG" not in res.content

    @pytest.mark.parametrize("http", [FakeRepo(None)], indirect=True)
    async def test_unknown_token_is_404(self, http):
        async with http as client:
            res = await client.get("/api/v1/talismans/orders/forged/download")
        assert res.status_code == 404

    @pytest.mark.parametrize("http", [FakeRepo()], indirect=True)
    async def test_order_endpoint_returns_server_price(self, http):
        async with http as client:
            res = await client.post("/api/v1/talismans/orders", json={"talisman_id": "silver"})

        assert res.status_code == 200
        body = res.json()
        assert body["amount"] == 3000
        assert body["order_name"] == "실버수호창"
