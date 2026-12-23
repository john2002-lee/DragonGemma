"""환경 변수 기반 애플리케이션 설정 (Pydantic v2 BaseSettings)."""

from datetime import date
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.db_url import is_postgres
from app.domain.llm_retry import worst_case_seconds

EffortLevel = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- 앱 ---
    app_name: str = "DragonGemma Saju API"
    api_v1_prefix: str = "/api/v1"
    debug: bool = False
    log_level: str = "INFO"
    # 리스트/딕트 타입은 pydantic-settings가 JSON으로 파싱한다 → .env에 JSON 배열로 기입
    cors_origins: list[str] = ["http://localhost:3000"]

    @field_validator("cors_origins")
    @classmethod
    def _cors_origins_must_not_wildcard(cls, value: list[str]) -> list[str]:
        """`main.py` 가 `allow_credentials=True` 로 이 목록을 그대로 쓴다.

        `"*"` 가 섞이면 브라우저는 와일드카드+자격증명 조합을 거부하지만, 그건
        "안전하게 막힌다" 가 아니라 "CORS 가 조용히 다 깨진다" 는 뜻이다 — 배포 중
        오타 하나가 그 상태로 넘어가지 않게 여기서 미리 막는다.
        """
        if "*" in value:
            raise ValueError(
                "CORS_ORIGINS 에 '*' 를 넣을 수 없습니다 — allow_credentials=True 와 "
                "함께 쓰면 브라우저가 요청을 전부 거부합니다. 정확한 오리진을 나열하세요."
            )
        return value

    # --- DB ---
    # **Postgres 전용이다.** 예전 기본값은 로컬 SQLite 였는데, 그러면 개발·테스트와
    # 운영이 서로 다른 방언 위에서 돌아 **차이가 운영에서만 드러난다.** 실제로 그렇게
    # 새어 나간 버그가 있었다: `ORDER BY market_cap DESC` 의 NULL 위치가 SQLite 는
    # 마지막, Postgres 는 처음이라 등락률 랭킹 모집단이 시총 미수집 종목으로 채워졌다
    # (분리 전 SajuStock `back/repositories/listed_company.top_by_market_cap`).
    #
    # 기본값은 로컬 Postgres 다. 실제 값은 `.env` 의 DATABASE_URL(Supabase)이 준다.
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/postgres"
    db_echo: bool = False
    #: 기동 때 `Base.metadata.create_all()` 로 테이블을 만들지.
    #:
    #: **기본값이 False 다. 예전에는 True 였고 그것이 두 사고의 뿌리였다.**
    #:
    #: ① 환경변수를 빠뜨린 배포가 **위험한 쪽으로** 떨어졌다. 새 DB 에서 create_all 이
    #:    테이블을 선점하면 이후 `alembic upgrade head` 가 `relation already exists` 로
    #:    멈추거나, autogenerate 가 "차이 없음" 을 보고 빈 마이그레이션을 낸다.
    #: ② 그 기본값이 **마이그레이션 사슬의 구멍을 가리고 있었다.** `listed_companies` 를
    #:    만드는 리비전이 아예 없었는데도 아무도 몰랐다 — 기동할 때마다 create_all 이
    #:    대신 만들어 줬기 때문이다(`b0d3a1c7e594` 가 그 구멍을 메웠다). 편의 기능이
    #:    스키마의 실제 출처가 되면 그 출처가 틀렸다는 사실도 함께 숨는다.
    #:
    #: 개발자는 `.env` 에서 켤 수 있다. 대신 켠 채로 뜨면 기동 로그가 경고하고,
    #: 이미 alembic 이 관리하는 DB(=`alembic_version` 이 있는 DB)에서는 **기동을
    #: 거부한다** — 그 조합이 위 ①을 만드는 정확한 조건이다 (`core/database.create_all`).
    db_create_all_on_startup: bool = False

    # --- 외부 HTTP --- 포트원 결제 조회의 상한(`integrations/payment/portone`)
    http_timeout_seconds: float = Field(default=20.0, gt=0)

    # --- 관리자 ---
    # 관리자 엔드포인트를 여는 공유 비밀키. 프런트 BFF 만 알고 브라우저에는 나가지
    # 않는다 (`api/auth.require_admin_key` 주석).
    #
    # **비어 있으면 관리자 API 가 닫힌다.** 설정을 빠뜨린 서버가 권한 부여 API 를
    # 공개하는 일이 없도록, 미설정은 "열림" 이 아니라 "기능 없음" 으로 떨어진다.
    admin_api_key: str | None = None

    # --- 사주 유료 리포트 ---
    #: 리포트 가격(원). **환경변수가 아니라 코드가 정한다** — 가격은 화면·결제 요청·
    #: 승인 검증 세 곳이 반드시 같은 값을 봐야 하고, 배포마다 달라지면 그 셋이
    #: 어긋나는 순간이 생긴다. 바꿀 때는 이 한 줄을 고친다.
    saju_report_price: int = 1000

    # --- 결제 (포트원 V2) ---
    #: `portone` — 포트원 결제창 + 서버 조회로 결제를 확인한다.
    #: `stub`    — 결제창 없이 확인 팝업이 곧 결제 완료다(PG 계약 전 운영·개발용).
    #:
    #: **기본값이 `portone` 인 이유:** 설정을 빠뜨린 서버가 공짜로 파는 일이 없게 한다.
    #: 포트원 키가 없으면 `saju_payment_enabled` 가 거짓이 되어 판매가 꺼진다.
    #: 스텁은 명시해야만 켜진다.
    payment_provider: Literal["portone", "stub"] = "portone"
    #: 상점 아이디·채널 키는 **비밀이 아니다** — 브라우저가 결제창을 열 때 쓴다
    #: (주문 생성 응답의 `checkout`). 채널 키는 승인 검증에도 쓴다: 결제가 이 채널을
    #: 거쳤는지 대조해, 테스트 채널로 결제하고 실 상품을 받는 경로를 막는다.
    portone_store_id: str | None = None
    portone_channel_key: str | None = None
    #: 결제 조회용 V2 API Secret. **서버에만** 둔다.
    portone_api_secret: str | None = None
    #: 웹훅 서명 검증 비밀(`whsec_…`). 없으면 웹훅 엔드포인트가 닫힌다(503).
    portone_webhook_secret: str | None = None

    #: 리포트 접근 토큰(HMAC)의 비밀키. 이것이 바뀌면 **이미 발급된 모든 링크가
    #: 열리지 않는다** — 토큰이 주문 id 에서 파생되기 때문이다. 배포 간에 고정해야 한다.
    saju_access_token_secret: str | None = None

    #: 유료 주문의 보관 기간(일). 이 기간이 지나면 정리 대상이다.
    #: 화면의 개인정보 문구가 같은 숫자를 말해야 한다.
    #: 구매한 리포트를 다시 볼 수 있는 기간. 화면과 개인정보처리방침이 이 값을
    #: 그대로 말하므로(`front/src/lib/config/public.ts` 의 `RETENTION_DAYS`)
    #: 여기만 바꾸면 안 되고 프런트 환경변수도 함께 맞춰야 한다.
    #:
    #: 이 값을 읽어 실제로 지우는 것은 `services/saju_purge_service` 다.
    #: `GET /saju/payment/config` 가 불릴 때 하루 한 번 얹혀 돌고 결과를
    #: `batch_runs` 에 남긴다 — 파기는 조용히 안 도는 것이 가장 위험하다.
    saju_order_retention_days: int = Field(default=7, ge=1)

    #: 보관 기간을 줄이기 **전에** 팔린 주문에 적용할 기간.
    #:
    #: **지금은 새 기간과 같아 이 분기가 돌지 않는다(의도된 상태).** 2026-09-21 에
    #: 30일에서 7일로 줄였고, 그 시점 DB 의 주문 70건은 전부 베타 테스트 데이터라
    #: 실제 구매자가 없었다. 지켜야 할 옛 약속이 없으므로 유예를 두지 않는다.
    #:
    #: 장치는 남겨 둔다 — **판매가 시작된 뒤** 기간을 또 줄이면 그때는 구매 시점의
    #: 약속이 걸린다. 그 경우 이 값만 옛 기간으로 올리면 유예가 살아나고,
    #: `retention_cutoffs` 는 둘이 같을 때 분기를 스스로 없앤다.
    saju_order_retention_days_legacy: int = Field(default=7, ge=1)

    #: 보관 기간이 바뀐 날(KST). 이 앞뒤로 적용할 약속이 갈린다.
    saju_retention_changed_on: date = date(2026, 9, 21)

    #: 사주 주문 거래 장부(`saju_order_records`)의 보관 기간(년).
    #:
    #: 전자상거래법 시행령 제6조와 KICC 이지페이 계약 제4조 ②가 5년을 요구한다 —
    #: **줄이면 법과 계약을 어긴다.** 개인정보처리방침도 이 숫자를 말한다.
    #: 만료 삭제는 `saju_purge_service` 가 주문 파기와 같은 배치에서 한다.
    transaction_record_retention_years: int = Field(default=5, ge=5)

    #: 결과 공유 링크의 보관 기간(일).
    #:
    #: 위 `saju_order_retention_days` 와 **값이 같지만 묶여 있지 않다.** 그쪽은 돈을
    #: 받고 한 약속이라 판매가 시작되면 구매 시점의 약관에 붙들리고, 이쪽은 공유
    #: 버튼을 누른 사람의 여덟 글자를 잠깐 들고 있는 것이다. 설정을 둘로 나눠 둔
    #: 이유가 그것이다 — 한쪽이 움직일 때 다른 쪽이 따라가면 안 된다.
    #:
    #: 만료는 **조회 쿼리가 강제한다**(`SajuShareRepository.get`). `saju_purge_service`
    #: 가 만료된 주문을 실제로 지우지만 그것은 크론이 아니라 요청 경로에 얹혀 도는
    #: 기회주의적 정리다 — 트래픽이 없으면 돌지 않는다. 공유 링크에서 "만료됐는데
    #: 아직 열리는" 상태는 7일이라는 말을 거짓으로 만들므로, 삭제에 의존하지 않는다.
    saju_share_retention_days: int = Field(default=7, ge=1)

    # --- 디지털 부적 ---
    #: 부적 한 장의 가격(원). `saju_report_price` 와 같은 이유로 **코드가 정한다** —
    #: 화면·결제 요청·승인 검증이 같은 값을 봐야 한다. 프런트의 표시용 가격
    #: (`front/src/shared/legal/talisman.ts` 의 `TALISMAN_PRICE`)도 함께 고친다.
    talisman_price: int = 3000

    #: 결제 승인 뒤 원본을 받을 수 있는 기간(일). **이 안에 한 번만** 받는다(일회
    #: 다운로드 — `TalismanOrderRow.downloaded_at`). 화면과 약관이 같은 숫자를
    #: 말한다(`TALISMAN_DOWNLOAD_DAYS`). 주문 행에는 개인정보가 없어 지우지 않고,
    #: 기간은 **다운로드 경로가 강제한다**(`talisman_order_service.download`).
    talisman_download_days: int = Field(default=7, ge=1)

    @property
    def saju_payment_enabled(self) -> bool:
        """주문(유료 상품)을 받을 수 있는 상태인가. 사주·부적이 함께 쓴다.

        1. 토큰 비밀키 — 없으면 산 것을 열 토큰을 낼 수 없다.
        2. 결제 수단 — `stub` 이면 그것으로 충분하고, `portone` 이면 결제창을 열 값
           (상점·채널)과 결제를 확인할 값(API Secret)이 모두 있어야 한다. 하나라도
           없으면 결제창이 안 열리거나, 열려도 승인을 확인할 수 없어 돈만 받는다.
        """
        if not _filled(self.saju_access_token_secret):
            return False
        if self.payment_provider == "stub":
            return True
        return self.portone_configured

    @property
    def portone_configured(self) -> bool:
        return all(
            _filled(value)
            for value in (self.portone_store_id, self.portone_channel_key, self.portone_api_secret)
        )

    # --- LLM (Google Gemini) ---
    # 미설정 시 SDK가 GOOGLE_API_KEY / GEMINI_API_KEY 환경 변수를 읽는다.
    gemini_api_key: str | None = None
    # 구조화 출력(responseSchema)과 thinking 을 함께 받는 계열이어야 한다.
    # `gemini-flash-latest` 같은 별칭은 thinkingConfig 에서 400 이 날 수 있어 피한다.
    gemini_model: str = "gemini-3.5-flash-lite"
    # 생각 토큰도 이 상한을 함께 먹는다 — 너무 낮으면 본문이 빈 채로 MAX_TOKENS 로 끝난다.
    llm_max_tokens: int = Field(default=16000, ge=1024)
    llm_effort: EffortLevel = "medium"
    # **호출 하나**의 상한이다. 사주 리포트는 정책 위반이면 한 번 다시 시키므로
    # (`saju_service._MAX_REGENERATIONS`) 리포트 한 건은 이 값의 최대 두 배까지 걸린다 —
    # 리포트는 배경 작업이라 요청을 붙잡지 않는다 (`deploy/env.yaml` 의 GEMINI_MODEL
    # 주석).
    llm_timeout_seconds: float = Field(default=45.0, gt=0)
    # **0 이다.** SDK 의 `attempts` 는 최초 요청을 포함한 총 시도 횟수이고
    # (google-genai `HttpRetryOptions`), 타임아웃은 시도마다 따로 걸린다.
    # 300/2 조합의 최악값은 300×3 = 900초였다.
    #
    # 아예 껐다. 타임아웃은 이미 상한을 다 쓴 실패라 같은 호출을 다시 부르면
    # 사용자 대기만 배로 늘어난다. 빨리 실패한 호출은 아래 `llm_transient_retries` 가 맡는다.
    llm_max_retries: int = Field(default=0, ge=0)

    #: **일시적** 실패만 다시 시도하는 횟수. 위 `llm_max_retries` 와 다르다.
    #:
    #: 그쪽은 SDK 가 모든 실패에 거는 재시도라, 1 로 올리면 타임아웃도 두 번
    #: 나서 아래 불변식이 기동을 막는다(45초 × 2 = 90초 > 54초). 그런데 운영에서
    #: 실제로 본 실패는 성질이 갈렸다 — 504 는 44초를 쓰고 죽고, 503 은 1.7초
    #: 만에 죽는다(2026-09-21 실측). 뒤쪽은 한 번 더 물으면 대개 답이 오고
    #: 예산도 거의 쓰지 않는다.
    #:
    #: 어느 것이 일시적인지는 `domain/llm_retry` 가 정한다.
    llm_transient_retries: int = Field(default=1, ge=0, le=3)

    #: 일시 실패 뒤 기다리는 시간(초). 시도마다 배수로 늘어난다.
    llm_transient_backoff_seconds: float = Field(default=0.5, ge=0)

    #: LLM 호출 **하나**가 재시도까지 포함해 쓸 수 있는 최악 시간(초).
    #:
    #: 분리 전에는 AI 판단 예산(90초 × 0.6 = 54초)이 이 상한을 대신 정했고, 사주
    #: 리포트도 그 덕에 같은 상한 아래 있었다. 54 를 그대로 옮겼다 — 기본 설정
    #: (45초 · SDK 재시도 0 · 일시 재시도 1)이 통과하고, `LLM_MAX_RETRIES=1`
    #: (45×2=90초)처럼 사용자를 1분 넘게 붙잡는 설정은 기동이 거부한다.
    llm_call_budget_seconds: float = Field(default=54.0, gt=0)

    # --- 분석 (Amplitude Agent Analytics) ---
    #
    # 비워 두면 계측이 통째로 꺼진다. 실패가 아니라 설계다 — 로컬 개발과 테스트가
    # 네트워크 없이 돌아야 하고, 분석이 안 붙었다고 사주 리포트가 멈추면 안 된다.
    # 켜졌는지 여부는 기동 로그가 말한다 (`app/main.py` lifespan).
    #
    # **`gemini_api_key` 와 달리 SDK 가 환경 변수를 스스로 읽지 않는다.** 여기로
    # 들어와야 `integrations/amplitude` 가 클라이언트를 만든다.
    amplitude_ai_api_key: str | None = None

    #: 이 프로세스가 어느 환경인가. Amplitude 이벤트에 그대로 실린다.
    #:
    #: **구분할 표식이 이것 하나뿐이다.** 백엔드 이벤트는 브라우저에서 나지 않아
    #: `Page Domain` 같은 속성이 없고, 그래서 대시보드에서 운영과 로컬을 가를 수가
    #: 없었다 — 개발자가 로컬에서 사주를 한 번 볼 때마다 실사용자 지표에 섞였다.
    #:
    #: 기본값이 `local` 인 것이 중요하다. 설정을 빠뜨렸을 때 로컬이 운영으로
    #: 잘못 적히는 쪽이 반대보다 훨씬 나쁘다 — 그쪽은 지표를 오염시키고도
    #: 아무 흔적을 남기지 않는다. 운영은 `deploy/env.yaml` 이 채운다.
    amplitude_env: str = "local"

    @field_validator("database_url")
    @classmethod
    def _must_be_postgres(cls, value: str) -> str:
        """SQLite 주소를 **기동 시점에** 막는다.

        조용히 받아 주면 앱은 뜨고 방언 차이만 런타임에 흩어져 나타난다 — 어느 쿼리가
        왜 다르게 도는지 추적하는 비용이 훨씬 크다. 여기서 한 번에 실패하는 편이 낫다.
        """
        if not is_postgres(value):
            scheme = value.split("://", 1)[0] if "://" in value else value
            raise ValueError(
                "DATABASE_URL 은 Postgres 여야 합니다. Supabase 대시보드의 풀러 URI 를 "
                f"그대로 붙여넣으면 됩니다. 받은 스킴: {scheme or '(빈 값)'}"
            )
        return value

    @model_validator(mode="after")
    def _llm_must_fit_the_call_budget(self) -> "Settings":
        """LLM 호출 하나의 최악 소요가 상한을 넘으면 **기동을 거부한다.**

        호출 하나의 실제 상한은 타임아웃이 아니라 `타임아웃 × 시도 횟수 + 일시 재시도`
        다 (`domain/llm_retry.worst_case_seconds`). 분리 전 저장소에서 이 불변식을
        주석으로만 적었다가 두 번 틀렸고, 그래서 사람이 아니라 기동이 지킨다.
        """
        worst = worst_case_seconds(
            timeout_seconds=self.llm_timeout_seconds,
            max_retries=self.llm_max_retries,
            transient_retries=self.llm_transient_retries,
            backoff_seconds=self.llm_transient_backoff_seconds,
        )
        if worst > self.llm_call_budget_seconds:
            raise ValueError(
                "LLM 호출 하나의 최악 소요가 상한을 넘습니다 "
                f"({self.llm_timeout_seconds:g}초 × 시도 {self.llm_max_retries + 1}회 "
                f"= {worst:g}초 > {self.llm_call_budget_seconds:g}초). "
                "LLM_TIMEOUT_SECONDS · LLM_MAX_RETRIES · LLM_TRANSIENT_RETRIES 를 "
                "낮추거나 LLM_CALL_BUDGET_SECONDS 를 올리세요."
            )
        return self

    @property
    def admin_enabled(self) -> bool:
        """관리자 엔드포인트가 열려 있는가. 기동 로그가 이 값을 알린다 (main.py).

        True 가 "쓸 수 있다" 다 — 키가 없으면 잠기는 것이 아니라 기능 자체가 없다.
        """
        return bool((self.admin_api_key or "").strip())


def _filled(value: str | None) -> bool:
    return bool((value or "").strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
