"""Agent Analytics 계측이 실제로 이벤트를 내는지 확인한다.

**SDK 를 시험하는 것이 아니라 우리 배선을 시험한다.** 모듈 수준 에이전트를
`MockAmplitudeAI` 것으로 바꿔 끼우고, 앱이 실제로 지나는 경로(`amplitude.session`
→ `llm._record`)를 그대로 통과시킨다.

계측의 실패는 **조용하다** — 예외도 로그도 없이 이벤트가 0건이 될 뿐이라, 이
테스트가 없으면 대시보드를 열어 보기 전까지 아무도 모른다.

분리 전(SajuStock) 같은 이름의 파일을 사주 에이전트 기준으로 옮겼다. 주식 전용
검사(자식 에이전트 위임·임베딩)는 주식 저장소에 남았다.
"""

import pytest
from amplitude_ai import (
    PROP_COST_USD,
    PROP_INPUT_TOKENS,
    PROP_LATENCY_MS,
    PROP_MODEL_NAME,
    PROP_OUTPUT_TOKENS,
    PROP_PROVIDER,
    PROP_SESSION_ID,
)
from amplitude_ai.testing import MockAmplitudeAI

from app.integrations import amplitude, llm

# 실제 코드가 쓰는 이름 그대로다. 여기가 어긋나면 테스트는 통과하고 대시보드는 빈다.
SAJU_AGENT = "saju-report"


class _Usage:
    prompt_token_count = 1200
    candidates_token_count = 340
    total_token_count = 1540
    thoughts_token_count = 96


class _Candidate:
    class finish_reason:
        name = "STOP"


class FakeResponse:
    """`google-genai` 응답에서 `_record` 가 읽는 부분만 흉내 낸다."""

    usage_metadata = _Usage()
    candidates = [_Candidate()]
    text = "리포트 본문"


@pytest.fixture
def mock(monkeypatch):
    """모듈 수준 에이전트를 mock 으로 갈아 끼운다.

    `amplitude.py` 는 import 시점에 진짜 에이전트를 만든다(그래야 요청마다 새
    Agent ID 가 생기지 않는다). 테스트는 그 상수를 바꿔 끼워서 같은 코드 경로를
    네트워크 없이 지나게 한다 — 그래서 키가 없어도 돈다.
    """
    m = MockAmplitudeAI()
    monkeypatch.setattr(amplitude, "SAJU_REPORT", m.agent(SAJU_AGENT))
    return m


async def test_session_sets_and_clears_the_active_session(mock):
    """`llm.py` 는 이 contextvar 하나로 세션을 찾는다 — 새면 다음 요청에 붙는다."""
    assert amplitude.active_session() is None

    async with amplitude.session(
        amplitude.SAJU_REPORT, user_id=None, session_id="saju-report:abc"
    ) as s:
        assert s is not None
        assert amplitude.active_session() is s

    assert amplitude.active_session() is None
    mock.assert_session_closed("saju-report:abc")


async def test_llm_record_emits_an_ai_response(mock):
    """`_record` 가 실제로 `[Agent] AI Response` 를 낸다."""
    async with amplitude.session(amplitude.SAJU_REPORT, user_id=None, session_id="s-1"):
        llm._record(
            content="리포트 본문",
            latency_ms=1234.5,
            system_prompt="너는 명리학자다",
            response=FakeResponse(),
        )

    events = mock.get_events("[Agent] AI Response")
    assert len(events) == 1
    assert events[0].event_properties["[Agent] Agent ID"] == SAJU_AGENT


async def test_record_is_silent_without_a_session(mock):
    """배치·검증 스크립트는 세션 없이 `llm.py` 를 부른다 — 거기서 터지면 안 된다."""
    assert amplitude.active_session() is None
    llm._record(content="x", latency_ms=1.0, response=FakeResponse())
    assert mock.get_events("[Agent] AI Response") == []


async def test_failed_call_is_recorded_as_an_error(mock):
    """실패도 남는다. 성공만 남기면 오류율·지연 차트가 실패를 통째로 못 본다."""
    async with amplitude.session(amplitude.SAJU_REPORT, user_id=None, session_id="s-err"):
        llm._record(
            content="",
            latency_ms=45_000.0,
            error=TimeoutError("모델이 응답하지 않았습니다"),
        )

    events = mock.get_events("[Agent] AI Response")
    assert len(events) == 1
    assert events[0].event_properties["[Agent] Is Error"] is True


async def test_ai_response_carries_what_the_dashboards_need(mock):
    """데이터 품질 게이트 — 필드 하나가 비면 차트 하나가 통째로 빈다."""
    async with amplitude.session(
        amplitude.SAJU_REPORT, user_id=None, session_id="s-quality"
    ):
        llm._record(
            content="리포트 본문",
            latency_ms=1234.5,
            system_prompt="너는 명리학자다",
            response=FakeResponse(),
        )

    events = mock.get_events("[Agent] AI Response")
    assert len(events) == 1
    event = events[0]
    props = event.event_properties

    # 사주는 로그인이 없다 — 일회용 device_id 라도 있어야 SDK 가 이벤트를 버리지 않는다.
    assert event.user_id or event.device_id
    assert props.get(PROP_SESSION_ID) == "s-quality"
    assert props.get(PROP_MODEL_NAME)
    assert props.get(PROP_PROVIDER) == "gemini"
    assert props.get(PROP_LATENCY_MS, 0) > 0
    assert props.get(PROP_INPUT_TOKENS, 0) > 0
    assert props.get(PROP_OUTPUT_TOKENS, 0) > 0
    # 비면 모델 이름이 genai-prices 에 없다는 뜻이다.
    assert props.get(PROP_COST_USD) is not None


async def test_session_lets_the_real_exception_through(mock):
    """계측이 **원인을 가리면 안 된다.** 감싼 본문의 예외는 그대로 올라와야 한다."""
    with pytest.raises(ValueError, match="진짜 원인"):
        async with amplitude.session(
            amplitude.SAJU_REPORT, user_id=None, session_id="s-raise"
        ):
            raise ValueError("진짜 원인")

    # 예외가 났어도 contextvar 는 깨끗해야 한다 — 새면 다음 요청에 붙는다.
    assert amplitude.active_session() is None


async def test_session_is_a_no_op_when_instrumentation_is_off():
    """키가 없으면 에이전트가 None 이다.

    호출부(`endpoints/saju.py`)는 분기 없이 같은 코드를 쓴다.
    """
    async with amplitude.session(None, user_id=None, session_id="s-off") as s:
        assert s is None
        assert amplitude.active_session() is None


def test_no_stock_agents_are_left_in_the_saju_service():
    """주식 판단용 `full` 인스턴스가 남아 있으면 본문 수집 경로가 하나 더 열려 있는 셈이다.

    사주 백엔드에는 본문을 보내도 되는 호출이 없다 — 남아 있는 것은 실수로 쓰일 문뿐이다.
    """
    for name in ("STOCK_ADVICE", "STOCK_CHILDREN", "_ai_full", "child", "stream_within"):
        assert not hasattr(amplitude, name), f"주식 전용 계측 `{name}` 이 남아 있습니다"


@pytest.mark.skipif(
    not amplitude.ENABLED,
    reason="AMPLITUDE_AI_API_KEY 가 없어 진짜 인스턴스가 만들어지지 않았습니다",
)
def test_saju_never_sends_prompt_or_response_text():
    """**생년월일시는 나가면 안 된다.**

    사주 에이전트는 metadata_only 인스턴스에서 나야 한다. 이 테스트가 지키는 것은
    설정 한 줄이 아니라 `saju_service.read_chart` 가 이미 내린 판단이다 — 그쪽은
    예외 메시지에서도 그 값을 뺀다. 갈아끼우기 전의 진짜 객체를 본다.
    """
    assert amplitude.SAJU_REPORT is not None
    assert amplitude._ai_metadata_only is not None
    assert str(amplitude._ai_metadata_only.config.content_mode) == "metadata_only"
