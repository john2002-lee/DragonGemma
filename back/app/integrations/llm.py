"""LLM 호출 경계 (명세 6.4).

**앱 전체에서 이 파일 하나만 LLM SDK를 import한다.** 에이전트 계층은 `ask_text`와
`ask_structured` 두 함수만 보므로, 프로바이더를 바꾸려면 이 파일만 교체하면 된다
(그래서 파일명이 `gemini_client`가 아니라 `llm`이다).

이 원칙이 실제로 값을 한 것이 세 번이다: Anthropic → OpenAI(2회차) → **Gemini**(10회차).
세 번 모두 바뀐 것은 이 파일과 설정 몇 줄뿐이고, 에이전트·서비스·엔드포인트 코드는
한 줄도 손대지 않았다.

현재 구현은 공식 `google-genai` SDK의 비동기 클라이언트다.

## OpenAI 구현과 대응 관계

| 개념        | OpenAI (Responses)        | Gemini (`generate_content`)             |
|-------------|---------------------------|------------------------------------------|
| 시스템 지시 | `instructions=`           | `config.system_instruction=`             |
| 출력 상한   | `max_output_tokens=`      | `config.max_output_tokens=`              |
| 구조화 출력 | `text_format=Model`       | `response_schema=Model` + JSON mime      |
| 추론 강도   | `reasoning.effort`        | `thinking_config.thinking_budget`(토큰)  |
| 거절        | 출력 블록의 `refusal`     | `finish_reason` / `prompt_feedback`      |

가장 다른 곳은 **추론 강도**다. OpenAI 는 `low~max` 라벨을 받지만 Gemini 는 생각에
쓸 **토큰 예산**을 받는다. 그래서 `LLM_EFFORT` 를 예산으로 옮기는 표가 아래에 있다.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel

from app.core.config import settings
from app.core.exceptions import LLMRefusedError
from app.domain.llm_retry import is_transient
from app.domain.llm_usage import LlmTokens
from app.integrations import amplitude

logger = logging.getLogger(__name__)

_client: genai.Client | None = None

#: `LLM_EFFORT` → 생각 토큰 예산.
#:
#: Gemini 는 라벨이 아니라 토큰 수를 받는다. `-1` 은 "모델이 알아서 정한다"(동적)이고
#: `0` 은 생각을 끈다. 값은 `llm_max_tokens` 와 **함께** 소모되므로, 상한을 넉넉히
#: 두지 않으면 생각만 하다 본문이 빈 채로 끝난다(MAX_TOKENS).
_THINKING_BUDGET: dict[str, int] = {
    "low": 0,
    "medium": 4_096,
    "high": 12_288,
    "xhigh": 24_576,
    "max": -1,
}


def get_client() -> genai.Client:
    """프로세스 수명 동안 재사용되는 클라이언트.

    `api_key`를 넘기지 않으면 SDK가 `GOOGLE_API_KEY`/`GEMINI_API_KEY` 환경 변수를 읽는다.
    """
    global _client
    if _client is None:
        http_options = types.HttpOptions(
            # SDK 는 밀리초를 받는다. 설정은 초 단위라 여기서 환산한다.
            timeout=int(settings.llm_timeout_seconds * 1000),
            retry_options=types.HttpRetryOptions(attempts=settings.llm_max_retries + 1),
        )
        _client = genai.Client(
            api_key=settings.gemini_api_key or None, http_options=http_options
        )
    return _client


async def close_client() -> None:
    """SDK 가 명시적 close 를 요구하지 않으므로 참조만 버린다.

    호출부(main.py lifespan)는 프로바이더를 모른 채 이 함수만 부른다 — 시그니처를
    유지하는 것이 경계의 일이다.
    """
    global _client
    _client = None


def _thinking() -> types.ThinkingConfig | None:
    """생각 예산. 모델이 안 받으면 붙이지 않는다.

    `thinkingConfig` 를 지원하지 않는 모델(별칭 계열 등)에 붙이면 **요청 자체가 400**
    이라 응답을 한 줄도 못 받는다. OpenAI 시절 비추론 모델에 `reasoning` 을 보내
    같은 일이 났었고, 그때와 같은 이유로 모델을 보고 붙인다.
    """
    if not supports_thinking(settings.gemini_model):
        return None
    budget = _THINKING_BUDGET.get(settings.llm_effort, 4_096)
    return types.ThinkingConfig(thinking_budget=budget)


def supports_thinking(model: str) -> bool:
    """이 모델이 `thinking_config` 를 받는가. 2.5 이상 정식 모델만 받는다."""
    name = model.strip().lower()
    if name.endswith("-latest"):
        # `gemini-flash-latest` 는 실측에서 thinkingConfig 와 함께 400 이 났다.
        return False
    return name.startswith(("gemini-2.5", "gemini-3"))


def _base_config(system_prompt: str) -> dict:
    config: dict = {
        "system_instruction": system_prompt,
        "max_output_tokens": settings.llm_max_tokens,
    }
    thinking = _thinking()
    if thinking is not None:
        config["thinking_config"] = thinking
    return config


def _guard(response: types.GenerateContentResponse) -> None:
    """거절·중단을 예외나 로그로 바꾼다.

    Gemini 는 거절을 예외로 던지지 않는다. 두 자리에 나뉘어 실린다.

    * `prompt_feedback.block_reason` — **입력**이 막힌 경우. 후보 자체가 없다
    * `candidate.finish_reason` — 출력이 도중에 끊긴 경우(SAFETY·RECITATION 등)

    둘 다 검사하지 않으면 상위 계층에 "빈 응답"으로만 보여 원인을 못 찾는다.
    """
    feedback = getattr(response, "prompt_feedback", None)
    block_reason = getattr(feedback, "block_reason", None)
    if block_reason:
        raise LLMRefusedError(detail=f"프롬프트가 차단되었습니다 ({block_reason})")

    candidates = response.candidates or []
    if not candidates:
        raise LLMRefusedError("모델이 후보를 하나도 내지 않았습니다.")

    finish = getattr(candidates[0], "finish_reason", None)
    name = getattr(finish, "name", str(finish or ""))
    if name in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}:
        raise LLMRefusedError(detail=f"응답이 차단되었습니다 ({name})")

    # 생각 토큰이 상한을 다 먹으면 본문이 빈 채로 MAX_TOKENS 로 끝난다.
    # OpenAI 의 status=incomplete 와 같은 상황이라 같은 자세로 경고만 남긴다.
    if name == "MAX_TOKENS":
        logger.warning(
            "응답이 상한에서 끊겼습니다 (max_output_tokens=%d, effort=%s)",
            settings.llm_max_tokens,
            settings.llm_effort,
        )


def _usage(response: types.GenerateContentResponse | None) -> dict:
    """Gemini 의 사용량을 `track_ai_message` 의 인자 이름으로 옮긴다.

    이름이 다 다르다 (`prompt_token_count` ↔ `input_tokens`). 그 변환을 여기 한 번만
    두는 것이 이 파일의 원칙과 같다 — 프로바이더 어휘가 밖으로 새지 않는다.

    사용량이 없으면 빈 dict 다. 그러면 SDK 가 비용을 계산하지 않을 뿐, 이벤트 자체는
    나간다 — 지연과 모델만 있어도 없는 것보다 낫다.
    """
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return {}
    fields = {
        "input_tokens": "prompt_token_count",
        "output_tokens": "candidates_token_count",
        "total_tokens": "total_token_count",
        "reasoning_tokens": "thoughts_token_count",
        "cache_read_tokens": "cached_content_token_count",
    }
    return {
        key: value
        for key, attr in fields.items()
        if (value := getattr(meta, attr, None)) is not None
    }


#: 사용량을 받아 가는 쪽. 인자는 (모델, 토큰) 이다.
UsageSink = Callable[[str, LlmTokens], Awaitable[None]]

_usage_sink: UsageSink | None = None


def set_usage_sink(sink: UsageSink | None) -> None:
    """토큰 사용량을 저장할 곳을 꽂는다. **의존을 뒤집기 위한 것이다.**

    사용량은 DB 에 남아야 하는데 이 파일은 `repositories` 를 import 할 수 없다 —
    `integrations` 는 `core` 와 `domain` 만 본다(`back/README.md` 계층 구조). 여기서
    저장소를 직접 부르면 의존이 위로 흘러, 프로바이더 어댑터가 우리 스키마를 알게 된다.

    그래서 조립은 합성 루트(`app/main.py` 의 lifespan)가 하고, 이 파일은 "누군가
    받아 간다" 만 안다. 넘어가는 값도 우리 도메인 타입(`LlmTokens`)이라 Gemini 어휘가
    밖으로 새지 않는다 — 이 파일의 원칙 그대로다.

    **꽂히지 않았으면 아무것도 하지 않는다.** 테스트·워밍업·스크립트가 이 파일을
    부르는 경로가 있고, 그때 DB 를 요구할 이유가 없다 (`amplitude.active_session` 이
    없을 때와 같은 자세).
    """
    global _usage_sink
    _usage_sink = sink


async def _persist(response: types.GenerateContentResponse | None) -> None:
    """호출 한 건의 토큰을 싱크로 넘긴다. **절대 던지지 않는다.**

    거절된 응답에서도 부른다. SAFETY 로 막혀도 입력 토큰은 이미 태웠고, 그 구간이
    집계에서 빠지면 "토큰만 쓰고 결과가 없던" 시간이 화면에서 사라진다 (`_record` 가
    실패를 남기는 것과 같은 이유).

    계측이 판단을 죽이면 안 된다 — DB 가 잠깐 안 되는 것과 AI 판단이 실패하는 것은
    전혀 다른 사건이고, 전자 때문에 후자가 생기면 안 된다.
    """
    sink = _usage_sink
    if sink is None or response is None:
        return

    # 사용량을 **읽는 일까지** try 안이다. `_usage` 는 지금 안전하지만, SDK 가
    # 필드 타입을 바꾸면 덧셈 한 줄이 `TypeError` 가 되고 그것이 밖으로 나가면
    # 계측 때문에 사주 리포트가 실패한다 — 이 함수가 막으려는 바로 그 일이다.
    try:
        tokens = LlmTokens.from_usage(_usage(response))
        if tokens.empty:
            return
        await sink(settings.gemini_model, tokens)
    except Exception:
        logger.warning("토큰 사용량 기록에 실패했습니다", exc_info=True)


def _record(
    *,
    content: str,
    latency_ms: float,
    system_prompt: str | None = None,
    response: types.GenerateContentResponse | None = None,
    error: BaseException | None = None,
) -> None:
    """LLM 호출 한 건을 Agent Analytics 에 남긴다.

    **세션이 없으면 아무것도 하지 않는다.** 워밍업·배치·테스트가 이 파일을 부르는
    경로가 있고, 그때 계측을 강요할 이유가 없다 (`integrations/amplitude` 주석).

    실패 경로에서도 부른다. 성공만 기록하면 지연·오류율 차트가 **실패를 통째로
    못 보고**, 타임아웃난 호출은 대시보드에서 존재하지 않은 일이 된다.

    이 함수는 절대 던지지 않는다 — 계측 때문에 판단이 죽으면 안 된다.
    """
    session = amplitude.active_session()
    if session is None:
        return

    try:
        finish = None
        if response is not None and (candidates := response.candidates or []):
            raw = getattr(candidates[0], "finish_reason", None)
            finish = getattr(raw, "name", None) or (str(raw) if raw else None)

        session.track_ai_message(
            content,
            settings.gemini_model,
            "gemini",
            latency_ms,
            system_prompt=system_prompt,
            max_output_tokens=settings.llm_max_tokens,
            finish_reason=finish,
            is_error=error is not None,
            error_message=str(error) if error is not None else None,
            error_type=type(error).__name__ if error is not None else None,
            **_usage(response),
        )
    except Exception:
        logger.warning("Amplitude 기록에 실패했습니다", exc_info=True)


async def _with_transient_retry(call):
    """빨리 실패한 호출만 다시 부른다. 나머지는 그대로 올려보낸다.

    **타임아웃은 재시도하지 않는다.** 그것은 이미 상한을 다 쓴 실패라, 다시
    부르면 같은 시간을 한 번 더 쓰고 AI 판단 예산을 무너뜨린다. 무엇이
    일시적인지는 `domain/llm_retry.is_transient` 가 정하고, `config` 의 예산
    불변식이 같은 모듈의 계산을 쓴다 — 판정과 예산이 갈라지지 않게.

    운영 실측(2026-09-21): 503 은 1.7초 만에 돌아왔다. 한 번 더 물었으면
    답이 왔을 호출이 간이 리포트로 떨어지고 있었다.
    """
    attempt = 0
    while True:
        try:
            return await call()
        except APIError as exc:
            code = getattr(exc, "code", None)
            if attempt >= settings.llm_transient_retries or not is_transient(code):
                raise
            attempt += 1
            delay = settings.llm_transient_backoff_seconds * attempt
            logger.warning(
                "LLM 일시 오류(%s) — %.1f초 뒤 %d번째 재시도", code, delay, attempt
            )
            await asyncio.sleep(delay)


async def ask_text(system_prompt: str, user_content: str) -> str:
    """자유 서술 응답 한 건. 거절되면 `LLMRefusedError`."""
    client = get_client()
    started = time.monotonic()
    try:
        response = await _with_transient_retry(
            lambda: client.aio.models.generate_content(
                model=settings.gemini_model,
                contents=user_content,
                config=types.GenerateContentConfig(**_base_config(system_prompt)),
            )
        )
    except BaseException as exc:
        _record(
            content="",
            latency_ms=(time.monotonic() - started) * 1000,
            system_prompt=system_prompt,
            error=exc,
        )
        raise

    latency_ms = (time.monotonic() - started) * 1000
    try:
        _guard(response)
    except BaseException as exc:
        # 거절도 호출이다. 여기서 기록하지 않으면 SAFETY 로 막힌 호출이 차트에서
        # 사라져, 토큰만 태우고 결과가 없는 구간이 보이지 않게 된다.
        _record(
            content="",
            latency_ms=latency_ms,
            system_prompt=system_prompt,
            response=response,
            error=exc,
        )
        await _persist(response)
        raise

    text = (response.text or "").strip()
    _record(
        content=text,
        latency_ms=latency_ms,
        system_prompt=system_prompt,
        response=response,
    )
    await _persist(response)
    return text


async def ask_structured[ModelT: BaseModel](
    system_prompt: str,
    user_content: str,
    output_model: type[ModelT],
) -> ModelT:
    """스키마가 검증된 구조화 응답.

    `response_schema`에 Pydantic 모델을 그대로 넘기면 SDK가 스키마로 변환해 보내고,
    응답을 다시 그 모델로 파싱해 `parsed`에 담는다 — OpenAI 의 `text_format` 과 같은
    자리다. 최종 판단이 `InvestmentDecision` 스키마를 반드시 만족해야 하는 이 앱의
    요구가 프로바이더를 바꿔도 같은 방식으로 지켜진다.
    """
    client = get_client()
    started = time.monotonic()
    try:
        response = await _with_transient_retry(
            lambda: client.aio.models.generate_content(
                model=settings.gemini_model,
                contents=user_content,
                config=types.GenerateContentConfig(
                    **_base_config(system_prompt),
                    response_mime_type="application/json",
                    response_schema=output_model,
                ),
            )
        )
    except BaseException as exc:
        _record(
            content="",
            latency_ms=(time.monotonic() - started) * 1000,
            system_prompt=system_prompt,
            error=exc,
        )
        raise

    latency_ms = (time.monotonic() - started) * 1000
    try:
        _guard(response)

        parsed = response.parsed
        if not isinstance(parsed, output_model):
            raise LLMRefusedError("구조화 응답을 파싱하지 못했습니다.")
    except BaseException as exc:
        _record(
            content="",
            latency_ms=latency_ms,
            system_prompt=system_prompt,
            response=response,
            error=exc,
        )
        await _persist(response)
        raise

    # 본문은 모델이 실제로 낸 JSON 문자열이다. `parsed` 를 다시 직렬화하면 스키마
    # 기본값이 섞여 모델이 말하지 않은 필드가 들어간다.
    _record(
        content=(response.text or "").strip(),
        latency_ms=latency_ms,
        system_prompt=system_prompt,
        response=response,
    )
    await _persist(response)
    return parsed


__all__ = [
    "APIError",
    "ask_structured",
    "ask_text",
    "close_client",
    "get_client",
    "set_usage_sink",
    "supports_thinking",
]
