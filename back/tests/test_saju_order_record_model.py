"""거래 장부 모델에 개인정보 칼럼이 들어오지 않게 지킨다. DB 없이 돈다.

장부는 5년 산다. 생년월일이나 리포트 본문이 한 칼럼이라도 섞이면 "7일 뒤 파기" 라는
개인정보처리방침의 약속이 5년짜리로 조용히 바뀐다.
"""

from app.models.saju_order import SajuOrderRecordRow, SajuOrderRow

#: 장부가 들어도 되는 칼럼 — 거래 사실뿐이다. 늘리려면 개인정보가 아닌지 먼저 따진다.
ALLOWED = {
    "order_id",
    "amount",
    "currency",
    "status",
    "attention_reason",
    "payment_key",
    "ordered_at",
    "paid_at",
    "report_delivered_at",
    "report_source",
    "follow_ups_spent",
    "created_at",
    "updated_at",
}


def test_record_columns_are_only_transaction_facts() -> None:
    assert set(SajuOrderRecordRow.__table__.columns.keys()) == ALLOWED


def test_record_has_no_foreign_key_to_the_order() -> None:
    """주문이 지워진 뒤에 남는 것이 장부다. FK 가 있으면 CASCADE 로 같이 사라진다."""
    assert not SajuOrderRecordRow.__table__.foreign_keys


def test_saju_order_has_a_payment_time() -> None:
    assert "paid_at" in SajuOrderRow.__table__.columns
