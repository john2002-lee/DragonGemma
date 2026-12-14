"""부적 판매 API 의 요청·응답."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.payment import PortOneCheckout


class TalismanOrderRequest(BaseModel):
    talisman_id: str = Field(min_length=1, max_length=32)


class TalismanOrderCreated(BaseModel):
    """결제창을 열기 위한 최소한. 금액과 주문명은 **서버가** 정한다."""

    order_id: str
    amount: int
    order_name: str
    #: 포트원 결제창을 열 값. `None` 이면 스텁 결제다(화면은 확인 팝업을 띄운다).
    checkout: PortOneCheckout | None = None


class TalismanConfirmRequest(BaseModel):
    """주문번호만 받는다. 주문 id 가 곧 포트원 결제 id 이고, 금액은 서버가 주문에서
    읽어 포트원 응답과 대조한다 — 클라이언트가 보낸 금액·결제 키를 믿지 않는다."""

    order_id: str = Field(min_length=1, max_length=40)


class TalismanPaymentConfirmed(BaseModel):
    #: 원본을 받는 열쇠. 주소를 아는 사람이 곧 산 사람이다.
    access_token: str


class TalismanOrderOut(BaseModel):
    """구매 완료 화면이 그리는 것. 원본 바이트는 싣지 않는다 — 그것은 다운로드 경로다."""

    talisman_id: str
    name: str
    download_expires_at: datetime
    expired: bool
    #: 일회 다운로드를 이미 썼는가.
    downloaded: bool
