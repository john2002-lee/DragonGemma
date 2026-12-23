"""saju order records: 사주 주문 거래 장부(5년)와 결제 시각

Revision ID: 0002_saju_order_records
Revises: 0001_baseline
Create Date: 2026-12-23

## 왜

사주 주문은 생년월일시와 리포트를 들고 있어 7일 뒤 행째 지운다. 그 바람에 결제·제공
기록까지 사라졌다. KICC 이지페이 계약 제4조 ②와 전자상거래법 시행령 제6조는 거래
기록을 5년 보관하라고 요구한다.

- `saju_order_records`: 파기 직전에 거래 사실만 옮겨 두는 장부. 개인정보 없음, FK 없음
  (주문이 지워진 뒤에 남는 것이 목적이다).
- `saju_orders.paid_at`: 결제 시각. 기존 행은 널이다 — 그 시각은 포트원 기록에 있다.

운영 DB 는 다른 앱(Prisma)과 같이 쓴다. 새 이름 `saju_order_records` 는 그쪽 테이블과
겹치지 않는다(2026-12-23 확인).
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_saju_order_records"
down_revision: Union[str, Sequence[str], None] = "0001_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("saju_orders", sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "saju_order_records",
        sa.Column("order_id", sa.String(length=40), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attention_reason", sa.Text(), nullable=True),
        sa.Column("payment_key", sa.String(length=200), nullable=True),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report_delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report_source", sa.String(length=16), nullable=True),
        sa.Column("follow_ups_spent", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("order_id"),
    )
    op.create_index(
        "ix_saju_order_records_ordered_at", "saju_order_records", ["ordered_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_saju_order_records_ordered_at", table_name="saju_order_records")
    op.drop_table("saju_order_records")
    op.drop_column("saju_orders", "paid_at")
