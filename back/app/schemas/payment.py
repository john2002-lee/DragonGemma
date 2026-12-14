"""결제(포트원) 관련 응답 조각. 사주·부적 주문 응답이 함께 쓴다."""

from pydantic import BaseModel


class PortOneCheckout(BaseModel):
    """브라우저가 포트원 결제창을 열 때 쓰는 값. **둘 다 비밀이 아니다.**

    결제 id 는 따로 싣지 않는다 — 주문 id 가 곧 결제 id 다(영문·숫자 32자,
    KPN 의 "영문 대소문자·숫자만" 규칙을 만족한다).
    """

    store_id: str
    channel_key: str
