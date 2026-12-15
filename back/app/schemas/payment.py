"""결제(포트원) 관련 응답 조각. 사주·부적 주문 응답이 함께 쓴다."""

from pydantic import BaseModel


class PortOneCheckout(BaseModel):
    """브라우저가 포트원 결제창을 열 때 쓰는 값. **둘 다 비밀이 아니다.**

    결제 id 는 따로 싣지 않는다 — 주문 id 가 곧 결제 id 다(영문·숫자 32자,
    PG 가 결제 id 에 특수문자를 막아도 통과하는 영문·숫자만 쓴다).
    """

    store_id: str
    channel_key: str
