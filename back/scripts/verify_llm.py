"""LLM 경로 라이브 검증.

자격 증명이 생긴 뒤 한 번 돌려서, 테스트로는 덮을 수 없는 "네트워크 왕복"을 확인한다.
앱이 실제로 쓰는 함수(`ask_text` · `saju_service.generate_report`)를 그대로 호출하므로,
통과하면 `POST /saju/report` 의 LLM 경로가 검증된 것과 같다.

    uv run python -m scripts.verify_llm

(`-m`으로 실행해야 프로젝트 루트가 sys.path에 올라 `app` 패키지를 찾는다.)

각 단계는 독립적으로 실패 원인을 좁힌다:
    1. 자격 증명 + 모델 접근  → 키가 유효한지, 모델 ID가 맞는지
    2. ask_text               → 요청 형태(thinking/max_output_tokens)가 맞는지
    3. 사주 리포트            → 프롬프트·정책 검사까지 통과해 `source="llm"` 이 나오는지
"""

import asyncio
import sys

from app.core.config import settings
from app.core.logging import configure_logging
from app.integrations import llm
from app.schemas.saju import BirthInput
from app.services import saju_service

#: 리포트 검증용 생년월일시. 실존 인물과 무관한 임의 값이다.
_PROBE_BIRTH = BirthInput(
    year=1990, month=5, day=15, hour=10, minute=30, gender="F", birth_place_code="SEOUL"
)


def _ok(label: str, detail: str = "") -> None:
    print(f"  [PASS] {label}" + (f" - {detail}" if detail else ""))


def _fail(label: str, exc: BaseException, hint: str) -> None:
    print(f"  [FAIL] {label}")
    print(f"         {type(exc).__name__}: {exc}")
    print(f"         → {hint}")


async def check_credentials() -> bool:
    print("1. 자격 증명 + 모델 접근")
    try:
        client = llm.get_client()
        # 모델 이름을 `models/` 접두 없이 넘겨도 SDK 가 붙여 준다.
        model = await client.aio.models.get(model=settings.gemini_model)
    except Exception as exc:
        _fail(
            settings.gemini_model,
            exc,
            "GEMINI_API_KEY를 .env에 넣는다. 401/403 이면 키가 폐기됐거나 이 API 권한이 "
            "없고, 404 면 모델 ID가 틀렸다 — GEMINI_MODEL을 확인한다.",
        )
        return False

    thinking = (
        "thinking 지원" if llm.supports_thinking(settings.gemini_model) else "thinking 미지원"
    )
    _ok(model.name or settings.gemini_model, f"출력상한={model.output_token_limit} · {thinking}")
    return True


async def check_text() -> bool:
    print("2. ask_text (자유 서술)")
    try:
        text = await llm.ask_text(
            "너는 간결한 한국어 비서다.",
            "'사주'가 무엇인지 한 문장으로 설명해라.",
        )
    except Exception as exc:
        _fail(
            "ask_text",
            exc,
            "thinkingConfig 에서 400이면 GEMINI_MODEL이 그 파라미터를 안 받는 모델이다 "
            "(gemini-2.5/3 정식 모델을 쓴다. -latest 별칭은 400이 날 수 있다). "
            "503 이면 그 모델이 일시적으로 혼잡한 것이라 잠시 뒤 다시 돌린다.",
        )
        return False

    if not text:
        print("  [WARN] ask_text - 빈 응답. 생각 토큰이 LLM_MAX_TOKENS를 다 썼을 수 있다.")
        return False

    _ok("ask_text", f"{len(text)}자 · {text[:60]}...")
    return True


async def check_report() -> bool:
    print("3. 사주 리포트 (generate_report)")
    try:
        report = await saju_service.generate_report(_PROBE_BIRTH, llm.ask_text)
    except Exception as exc:
        _fail(
            "generate_report",
            exc,
            "ask_text 는 통과했는데 여기서 죽으면 프롬프트·정책 검사 쪽이다. "
            "504 면 LLM_TIMEOUT_SECONDS 안에 답이 오지 않은 것이다 — GEMINI_MODEL 을 확인한다.",
        )
        return False

    if report.source != "llm":
        print("  [WARN] 리포트가 간이 리포트(fallback)로 떨어졌다. 서버 로그의 원인을 본다.")
        return False

    _ok("generate_report", f"source={report.source}")
    return True


async def main() -> int:
    # 윈도우 기본 콘솔(cp949)에서 못 찍는 기호로 죽지 않게 한다.
    sys.stdout.reconfigure(errors="replace")
    configure_logging()
    print(f"모델: {settings.gemini_model} (effort={settings.llm_effort})\n")

    if not await check_credentials():
        await llm.close_client()
        return 1

    text_ok = await check_text()
    report_ok = await check_report()

    await llm.close_client()

    print()
    if text_ok and report_ok:
        print("전부 통과. LLM 경로가 검증됐다.")
        print("마지막으로 실제 엔드포인트를 확인한다 (결제가 꺼진 로컬에서만 열린다):")
        print(
            '  curl -s -X POST -H "content-type: application/json" '
            "-d '{\"birth\":{\"year\":1990,\"month\":5,\"day\":15,\"hour\":10,"
            "\"minute\":30,\"gender\":\"F\",\"birth_place_code\":\"SEOUL\"}}' "
            "http://127.0.0.1:8001/api/v1/saju/report"
        )
        print('  → 응답의 source 가 "llm" 이면 성공이다.')
        return 0

    print("위 [FAIL] 항목의 조치를 먼저 처리한다.")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
