"""FastAPI 애플리케이션 조립. 라우팅·설정·수명주기만 담당한다."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.database import create_all, dispose_engine
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.integrations import amplitude
from app.integrations.llm import close_client, set_usage_sink
from app.services import llm_usage_service

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    if settings.db_create_all_on_startup:
        # 켜져 있다는 사실 자체가 경고다. 기본값은 False 이고(`core/config` 주석),
        # 이 경로는 alembic 을 아직 돌리지 않은 개발 DB 를 위한 것이다 —
        # 이미 마이그레이션이 관리하는 DB 면 `create_all` 이 기동을 거부한다.
        logger.warning(
            "DB_CREATE_ALL_ON_STARTUP 이 켜져 있습니다 — 스키마를 모델에서 직접 만듭니다. "
            "운영에서는 끄고 `alembic upgrade head` 를 쓰세요"
        )
        await create_all()
    logger.info("%s 시작 (model=%s)", settings.app_name, settings.gemini_model)

    # 계측이 꺼진 채로 도는 것은 정상이지만, **모르는 채로** 꺼져 있는 것은 아니다.
    # 아래 관리자·결제 안내와 같은 자세로 매 기동마다 말한다.
    if not amplitude.ENABLED:
        logger.info(
            "AMPLITUDE_AI_API_KEY 가 없어 Agent Analytics 계측이 꺼져 있습니다 "
            "— 사주 리포트는 평소대로 동작합니다"
        )

    # 닫혀 있는 것을 모르고 지나가면 안 된다 — 꺼져 있으면 매 기동마다 말한다.
    if not settings.admin_enabled:
        logger.warning("ADMIN_API_KEY 가 없어 관리자 엔드포인트가 닫혀 있습니다")
    if not settings.saju_payment_enabled:
        logger.warning(
            "유료 리포트·부적 주문이 닫혀 있습니다 — SAJU_ACCESS_TOKEN_SECRET, 그리고 "
            "PAYMENT_PROVIDER=portone 이면 PORTONE_STORE_ID·PORTONE_CHANNEL_KEY·"
            "PORTONE_API_SECRET 을 확인하세요"
        )
    elif settings.payment_provider == "stub":
        logger.warning("결제가 스텁입니다(PAYMENT_PROVIDER=stub) — 결제 없이 판매됩니다")

    # 토큰 사용량의 도착지를 여기서 꽂는다. **합성 루트가 하는 일이다** —
    # `integrations/llm.py` 는 저장소를 import 할 수 없고(계층이 뒤집힌다), 그래서
    # "누가 받아 가는지" 를 아는 자리는 애플리케이션을 조립하는 이 파일뿐이다.
    set_usage_sink(llm_usage_service.record)

    yield

    # LLM 클라이언트를 버리기 전에 보낸다 — 순서가 바뀌어도 동작은 같지만,
    # "남은 것을 비우고 나서 닫는다" 가 읽기 쉽다.
    await amplitude.shutdown()
    # 엔진을 버리기 전에 싱크를 뗀다. 종료 중에 늦게 끝난 호출이 이미 닫힌
    # 세션 팩토리로 내려가면 로그가 종료 소음으로 뒤덮인다.
    set_usage_sink(None)
    await close_client()
    await dispose_engine()
    logger.info("%s 종료", settings.app_name)


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        debug=settings.debug,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/health", tags=["meta"], summary="헬스체크")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
