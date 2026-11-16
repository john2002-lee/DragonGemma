"""공용 의존성. 엔드포인트는 여기 있는 Annotated 별칭만 쓴다."""

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.repositories.batch_run import BatchRunRepository
from app.repositories.llm_usage import LlmUsageRepository
from app.repositories.saju_order import SajuOrderRepository
from app.repositories.saju_share import SajuShareRepository
from app.repositories.talisman import TalismanRepository
from app.repositories.visit import VisitRepository

DbSession = Annotated[AsyncSession, Depends(get_db)]


def get_batch_run_repository(db: DbSession) -> BatchRunRepository:
    return BatchRunRepository(db)


BatchRunRepo = Annotated[BatchRunRepository, Depends(get_batch_run_repository)]


def get_llm_usage_repository(db: DbSession) -> LlmUsageRepository:
    return LlmUsageRepository(db)


LlmUsageRepo = Annotated[LlmUsageRepository, Depends(get_llm_usage_repository)]


def get_visit_repository(db: DbSession) -> VisitRepository:
    return VisitRepository(db)


VisitRepo = Annotated[VisitRepository, Depends(get_visit_repository)]


async def get_owner_key(
    x_owner_key: str | None = Header(
        default=None,
        alias="X-Owner-Key",
        description="방문자 식별자. 프런트 BFF 가 httpOnly 쿠키에서 옮겨 붙인다.",
    ),
) -> str:
    """방문자(소유자) 식별자. 접속 기록(`/visits/touch`)이 쓴다.

    **인증이 아니라 식별이다.** 이 값은 브라우저가 만들지 않고 서버가 발급한
    추측 불가능한 난수다(프런트 `lib/watchlist/owner.ts`).

    없으면 400 이다. 빈 문자열이나 고정값으로 떨어뜨리면 **모든 익명 방문자가 한
    사람으로 세어지는데**, 그건 기록이 비는 것보다 훨씬 나쁘다.
    """
    key = (x_owner_key or "").strip()
    if not key:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "소유자 식별자(X-Owner-Key)가 필요합니다")
    if len(key) > 80:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "소유자 식별자가 너무 깁니다")
    return key


OwnerKey = Annotated[str, Depends(get_owner_key)]


def get_saju_order_repository(db: DbSession) -> SajuOrderRepository:
    return SajuOrderRepository(db)


SajuOrderRepo = Annotated[SajuOrderRepository, Depends(get_saju_order_repository)]


def get_saju_share_repository(db: DbSession) -> SajuShareRepository:
    return SajuShareRepository(db)


SajuShareRepo = Annotated[SajuShareRepository, Depends(get_saju_share_repository)]


def get_talisman_repository(db: DbSession) -> TalismanRepository:
    return TalismanRepository(db)


TalismanRepo = Annotated[TalismanRepository, Depends(get_talisman_repository)]
