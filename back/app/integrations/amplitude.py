"""Agent Analytics 경계 (Amplitude).

**앱 전체에서 이 파일 하나만 `amplitude_ai` 를 import 한다** — 옆의 `llm.py` 가
LLM SDK 에 대해 지키는 것과 같은 규칙이고, 이유도 같다. 계측을 걷어내거나
프로바이더를 바꿀 때 고칠 곳이 한 군데다.

## 왜 프로바이더 래퍼를 쓰지 않는가

`amplitude_ai` 는 `Gemini` 래퍼(= `wrap(genai_client)`)를 제공하지만 **이 앱에는
쓸 수 없다.** 래퍼는 동기 `client.generate_content` 만 감싸고, `.aio` 는
`__getattr__` 로 원본 클라이언트에 그대로 넘긴다 (`providers/gemini.py` 끝의
`TODO: Add async Gemini wrapper`). 실측:

    wrap(raw).aio.models.generate_content.__func__ is raw.aio.models.generate_content.__func__
    # True — 즉 감싸지지 않았다

`llm.py` 는 100% `client.aio` 경로다. 래퍼를 붙였다면 **에러 하나 없이 이벤트가
0건**이었을 것이다. 그래서 SDK 문서가 래퍼 없는 경로에 지시하는 대로 수동 추적
(`track_ai_message`)을 쓴다. 호출 경계가 `llm.py` 하나뿐이라 수동이어도 빠지는
호출이 없다.

## 본문은 보내지 않는다 (`metadata_only`)

프롬프트에 생년월일시 **원본이 실리지는 않는다** (실측: `build_prompt` 결과에
연·월·일·시·출생지 문자열이 없다). 실리는 것은 사주 원국 네 기둥과 대운이다.
그런데 그 조합은 **역산된다** — 네 기둥이 특정 날짜의 두 시간 창을 가리키고,
대운 시작 나이와 "현재" 구간이 연도를 좁힌다. 즉 가명화된 생년월일시이지 익명
데이터가 아니다.

이 저장소는 이미 그 값을 민감정보로 다루기로 했고(`saju_service.read_chart`
는 예외 메시지에서도 뺀다), 내장 PII 마스킹은 이메일·전화·카드·SSN 기준이라
네 기둥을 걸러 주지 않는다 — 그러므로 본문을 아예 보내지 않는다.
토큰·지연·비용만 남는다.

분리 전에는 주식 판단용 `full` 인스턴스가 옆에 있었다. 사주 백엔드에는 본문을
보내도 되는 호출이 없으므로 그 인스턴스는 주식 저장소에만 남았다.

## 세션은 contextvar 로 흐른다

`llm.py` 는 자기가 어느 요청에 불렸는지 모른다 — 알면 경계가 아니다. 그래서
요청 진입점이 `session()` 으로 세션을 열면 그 `Session` 객체가 contextvar 에
실리고, `llm.py` 는 `active_session()` 으로 꺼내 쓴다. 세션이 난 `AmplitudeAI`
인스턴스가 곧 content_mode 라, 정책이 호출부를 따라 자동으로 붙는다.

**세션이 없으면 조용히 아무것도 하지 않는다.** 배치 작업·테스트·워밍업이
`llm.py` 를 부르는 경로가 있고, 그때 계측을 강요할 이유가 없다.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from uuid import uuid4

from app.core.config import settings

logger = logging.getLogger(__name__)

#: 지금 열려 있는 세션. `llm.py` 가 읽는 유일한 상태다.
_active: ContextVar[object | None] = ContextVar("amplitude_ai_session", default=None)

#: 계측이 켜졌는가. 키가 없으면 아래 전부가 no-op 이다.
ENABLED: bool = bool((settings.amplitude_ai_api_key or "").strip())

_ai_metadata_only = None
_flush = None

#: 에이전트 핸들. 키가 없으면 None 이고, `session()` 이 그것을 흡수한다.
SAJU_REPORT = None


_amplitude = None

if ENABLED:
    from amplitude import Amplitude
    from amplitude_ai import AIConfig, AmplitudeAI

    _amplitude = Amplitude(settings.amplitude_ai_api_key or "")

    # 본문 없이 토큰·지연·비용만 (위 "본문은 보내지 않는다" 절).
    _ai_metadata_only = AmplitudeAI(
        amplitude=_amplitude,
        config=AIConfig(content_mode="metadata_only"),
    )

    # `env` 는 **운영과 로컬을 가르는 유일한 표식이다.** 백엔드 이벤트에는
    # 브라우저 SDK 가 붙이는 `Page Domain` 이 없어, 이것이 없으면 개발자가
    # 로컬에서 부른 LLM 호출이 실사용자 지표와 한 덩어리가 된다.
    SAJU_REPORT = _ai_metadata_only.agent(
        "saju-report",
        description="사주 리포트를 생성한다 (본문 미수집 — 사주 원국은 생년월일시로 역산된다)",
        env=settings.amplitude_env,
    )

    def _flush_impl() -> None:
        # **동기 함수다.** 실측: `AmplitudeAI.flush()` 는 코루틴이 아니라
        # `list[Future]` 를 돌려준다 (전송은 배경 스레드가 이어서 한다). SDK 문서의
        # `await ai.flush()` 를 그대로 옮겼다가 `TypeError: object list can't be used
        # in 'await' expression` 을 만났고, 그것이 `session()` 의 except 에 먹혀
        # **flush 가 매번 조용히 실패하는** 상태였다.
        #
        # 전송·배치는 기반 `Amplitude` 클라이언트가 한다 — 그쪽을 비운다.
        _amplitude.flush()

    _flush = _flush_impl


#: 신원 없는 호출에 붙일 일회용 식별자의 접두.
#:
#: 대시보드에서 이 접두를 보면 **사람이 아니라 호출 한 건**이라는 뜻이다. 사주는
#: 로그인이 없고 그래서 `user_id` 가 비는데, Amplitude SDK 는 `user_id` 와
#: `device_id` 가 **둘 다 비면 이벤트를 버린다** (`amplitude/plugin.verify_event`).
#: 그게 조용한 폐기라 로그에도 "Invalid event" 한 줄만 남고, 계측이 통째로 안 되는
#: 상태가 한동안 보이지 않았다.
_THROWAWAY_PREFIX = "throwaway:"


def _identity(user_id: str | None) -> dict[str, str | None]:
    """Amplitude 에 보낼 신원 한 벌. **둘 중 하나는 반드시 채운다.**

    이 불변식이 깨지면 SDK 가 이벤트를 조용히 버린다 — 예외도 재시도도 없고 로그에
    "Invalid event" 한 줄만 남는다(`amplitude/plugin.verify_event`). 실제로 사주 LLM
    계측이 그 상태로 한동안 **한 건도 도착하지 않았다.** 판단을 한 줄 인라인으로 두면
    다음 사람이 같은 자리를 다시 비울 수 있어서, 테스트할 수 있는 함수로 꺼냈다.
    """
    if user_id:
        return {"user_id": user_id, "device_id": None}
    return {"user_id": None, "device_id": _throwaway_device_id()}


def _throwaway_device_id() -> str:
    """호출 한 건짜리 식별자. **신원이 아니다.**

    "없는 신원을 지어내지 않는다" 는 원칙은 그대로다 — 이 값은 저장되지도, 다음
    요청에서 다시 쓰이지도 않는다. 쿠키·헤더 어디에서도 오지 않고 여기서 나서
    여기서 끝난다. 사람을 가로질러 이을 수 있는 것이 하나도 없다.

    **대가는 대시보드의 기기 수다.** 리포트 한 건이 곧 기기 하나로 세어지므로
    "사용자 수" 류의 지표는 이 경로에서 뜻이 없다. 그 숫자는 프런트 SDK 가 device
    ID 로 이미 제대로 세고 있고(`shared/analytics`), 여기서 보려는 것은 **토큰·지연
    ·오류**다 — 그쪽은 이 값이 무엇이든 옳게 나온다.
    """
    return f"{_THROWAWAY_PREFIX}{uuid4()}"


def _reset(token) -> None:
    """contextvar 를 되돌린다. **실패해도 요청을 죽이지 않는다.**

    `session()` 은 비동기 제너레이터이고, 그것은 자기 컨텍스트를 갖지 않는다
    (PEP 568 미구현). 그래서 set 과 reset 이 같은 컨텍스트에서 도는 것은 누가
    `__anext__` 를 몰아주느냐에 달려 있다 — 취소된 제너레이터가
    `loop.shutdown_asyncgens()` 나 GC 로 마무리되면 다른 컨텍스트에서 reset 이
    돌아 `ValueError: Token was created in a different Context` 가 난다.
    """
    try:
        _active.reset(token)
    except ValueError:
        # 토큰이 다른 컨텍스트 것이면 되돌릴 것도 없다 — 그 컨텍스트는 이미 사라졌다.
        _active.set(None)


def active_session():
    """지금 열린 세션. 없으면 None — 호출부는 그것을 정상으로 다뤄야 한다."""
    return _active.get()


@asynccontextmanager
async def session(
    agent,
    *,
    user_id: str | None,
    session_id: str,
) -> AsyncIterator[object | None]:
    """세션 하나를 열고 contextvar 에 싣는다.

    **계측 실패가 요청을 죽이지 않는다.** 분석은 부가 기능이고, Amplitude 가
    느리거나 죽었다고 리포트 생성이 실패하면 그건 계측이 아니라 장애다. 그래서 이
    컨텍스트는 예외를 삼키고 로그만 남긴다 — 단, 감싼 본문의 예외는 그대로
    올려보낸다 (그건 진짜 실패다).

    `flush` 를 `finally` 에 두는 것은 선택이 아니다. FastAPI 는 장수명 프로세스라
    세션 컨텍스트가 자동 flush 하지 않는다 — 없으면 이벤트가 메모리에 쌓였다가
    프로세스 재시작과 함께 사라진다. 에러도 로그도 없이 사라지는 종류다.
    """
    if agent is None:
        yield None
        return

    try:
        # `idle_timeout_minutes=-1` 은 만료를 끄는 값이다 (SDK `client.py` 주석).
        # session_id 는 리포트 한 건마다 새 UUID 라 다시 열리지 않으므로 유휴 만료가
        # 필요 없다 — 끄면 SDK 가 리포트를 만드는 도중에 세션을 닫지 않는다.
        # 신원이 비면 `_identity` 가 일회용 식별자를 채운다. 세션 하나에 하나이므로
        # 리포트 한 건의 여러 LLM 호출은 같은 값을 쓴다.
        cm = agent.session(
            **_identity(user_id),
            session_id=session_id,
            idle_timeout_minutes=-1,
        )
        entered = await cm.__aenter__()
    except Exception:
        # `__aenter__` 는 OTEL 태그를 세우다 던질 수 있다. 계측이 요청을 죽이면
        # 그건 계측이 아니라 장애다.
        logger.warning("Amplitude 세션을 열지 못했습니다", exc_info=True)
        yield None
        return

    token = _active.set(entered)
    try:
        yield entered
    finally:
        _reset(token)
        try:
            await cm.__aexit__(None, None, None)
        except Exception:
            logger.warning("Amplitude 세션을 닫지 못했습니다", exc_info=True)
        if _flush is not None:
            try:
                _flush()
            except Exception:
                logger.warning("Amplitude flush 에 실패했습니다", exc_info=True)


async def shutdown() -> None:
    """남은 이벤트를 보낸다. `app/main.py` lifespan 이 종료 때 부른다."""
    if _flush is None:
        return
    try:
        _flush()
    except Exception:
        logger.warning("종료 flush 에 실패했습니다", exc_info=True)


__all__ = [
    "ENABLED",
    "SAJU_REPORT",
    "active_session",
    "session",
    "shutdown",
]
