"""결제대행(포트원) 쪽에서 들어오는 요청. 지금은 웹훅 하나다.

**이 경로는 사람이 아니라 포트원 서버가 부른다.** 그래서 BFF 를 거치지 않고 포트원
콘솔에 이 서버의 주소를 직접 등록한다(`…/api/v1/payments/portone/webhook`). 인증은
헤더 서명(Standard Webhooks)이 맡는다 — 규칙은 `services/payment_webhook_service` 에.
"""

from fastapi import APIRouter, Request

from app.api.deps import SajuOrderRepo, TalismanRepo
from app.api.v1.endpoints.saju import _ask_report_llm
from app.services import payment_webhook_service

router = APIRouter(prefix="/payments", tags=["payment"])


@router.post("/portone/webhook", summary="포트원 웹훅 수신")
async def receive_portone_webhook(
    request: Request, saju_repo: SajuOrderRepo, talisman_repo: TalismanRepo
) -> dict[str, str]:
    """서명을 확인하고, 결제 완료면 주문 확인을 태운다.

    본문을 **원문 그대로** 읽는다. JSON 으로 파싱했다가 다시 직렬화하면 공백·키 순서가
    바뀌어 서명이 맞지 않는다.
    """
    # UTF-8 이 아닌 바이트는 대체 문자로 바꾼다 — 그러면 서명이 맞지 않아 400 이 된다
    # (디코드 예외가 500 으로 새지 않게).
    body = (await request.body()).decode("utf-8", errors="replace")
    outcome = await payment_webhook_service.handle_webhook(
        body=body,
        headers=request.headers,
        saju_repo=saju_repo,
        talisman_repo=talisman_repo,
        # 유료 리포트 생성이 쓰는 LLM 호출. 사주 라우터와 같은 것을 넘긴다.
        ask_llm=_ask_report_llm,
    )
    return {"outcome": outcome}
