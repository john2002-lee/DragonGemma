"""서버-서버 공유 비밀키 자물쇠 — 관리자(`X-Admin-Key`).

사주 백엔드에서 잠그는 것은 관리자 경로뿐이다. 사주·부적 경로는 결제 확인과
HMAC 접근 토큰이 각자 지키고(`services/saju_order_service`·`talisman_order_service`),
리포트 생성은 결제 게이트가 막는다(`endpoints/saju.py`).

이 프로젝트는 "브라우저는 FastAPI 를 직접 호출하지 않는다" 는 규칙이 있어서, 키를
실을 자리가 프런트 BFF 서버 한 곳으로 좁혀져 있다.

    브라우저 ──(키 없음)──▶ Next BFF ──(X-Admin-Key)──▶ FastAPI /admin/*
                             └ 키는 서버 측 env 에만 있다
"""

import logging
import secrets

from fastapi import Header, HTTPException, status

from app.core.config import settings

logger = logging.getLogger(__name__)

_ADMIN_HEADER = "X-Admin-Key"


async def require_admin_key(
    x_admin_key: str | None = Header(
        default=None,
        alias=_ADMIN_HEADER,
        description="관리자 엔드포인트 공유 비밀키. 프런트 BFF가 서버 측에서 붙인다.",
    ),
) -> None:
    """관리자 엔드포인트의 자물쇠.

    ## 이건 인증이 아니라 **2차 방어선**이다

    "누가 관리자인가" 는 프런트가 판단한다 — 세션과 `users.role` 을 보는 쪽이 거기다
    (`front/src/lib/auth/admin.ts`). 이 키는 그 판단을 우회해 백엔드를 직접 두드리는
    것을 막을 뿐이고, 그 이상을 주장하지 않는다.

        브라우저 ──(세션 쿠키)──▶ Next /admin/*   ← 여기서 role 을 검증한다
                                     │
                                     └──(X-Admin-Key)──▶ FastAPI /admin/*

    그러므로 **프런트의 검사를 이 키로 대체할 수 없다.** 이 키만 아는 사람은
    로그인 없이도 관리자 API 를 부를 수 있기 때문이다. 두 겹이 함께 있어야 한다.

    ## 미설정이면 **막는다**

    설정을 빠뜨린 서버가 관리자 API 를 열어 두는 것보다, 관리자 화면이 안 열리는
    편이 비교할 수 없이 낫다 — 조용히 열려 있는 것이 가장 나쁘다.
    """
    expected = (settings.admin_api_key or "").strip()
    if not expected:
        logger.error(
            "ADMIN_API_KEY 가 설정되지 않아 관리자 엔드포인트를 거절했습니다 — "
            "관리자 기능을 쓰려면 백엔드와 프런트에 같은 값을 넣으세요"
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="관리자 기능이 설정되지 않았습니다.",
        )

    if x_admin_key is None or not secrets.compare_digest(x_admin_key, expected):
        logger.warning("관리자 요청이 잘못된 키로 거절되었습니다")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="관리자 엔드포인트에 접근할 수 없습니다.",
        )
