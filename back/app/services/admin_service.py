"""관리자 서비스 — 회원 관리와 운영 현황.

## 이 파일이 지키는 것은 화면이 아니라 **되돌릴 수 없는 일의 안전장치**다

관리자가 할 수 있는 일은 둘 다 되돌릴 수 없다: 권한 변경과 계정 삭제. 그래서 규칙을
화면이 아니라 여기에 둔다 — 화면의 버튼을 감추는 것은 보안이 아니고, API 는 화면 없이도
불릴 수 있다.

    ① 마지막 관리자는 강등되지 않는다     아무도 못 들어가는 상태를 만들 수 없다
    ② 자기 자신은 강등하지 않는다         ①을 우회하는 가장 흔한 실수다
    ③ 모든 행위가 같은 트랜잭션에 기록된다 "권한은 바뀌었는데 기록이 없다" 가 불가능하다
    ④ 실패도 기록한다                     거절된 시도가 안 보이면 공격을 못 본다

## 부트스트랩(첫 관리자)은 여기 없다

`ADMIN_EMAILS` 로 씨앗을 두는 것은 **프런트**다(`front/src/lib/auth/admin.ts`).
세션을 보는 쪽이 거기이고, 그 목록은 DB 와 무관하게 항상 관리자로 인정되는
복구용 마스터키다 — 실수로 자기 권한을 지워도 잠기지 않는 이유가 그것이다.

여기서는 그 사실을 **알 필요가 없다.** 이 서비스는 "요청이 관리자에게서 왔다" 를
전제로 동작하고, 그 전제를 세우는 것은 프런트의 `requireAdmin()` 과 `X-Admin-Key`
두 겹이다 (`api/auth.require_admin_key` 주석).
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.admin import AdminRepository, AdminUserRow
from app.repositories.batch_run import BatchRunRepository
from app.repositories.llm_usage import LlmUsageRepository, LlmUsageSummary

logger = logging.getLogger(__name__)

#: 허용 권한. 열거를 DB 타입이 아니라 여기 두는 이유는 마이그레이션에 적었다.
ROLES = ("user", "viewer", "admin")

ADMIN_ROLE = "admin"

#: 감사 로그의 `action` 값. 문자열을 흩어 쓰면 오타가 조용히 다른 행위가 된다.
ACTION_ROLE_GRANT = "role.grant"
ACTION_ROLE_REVOKE = "role.revoke"
ACTION_USER_DELETE = "user.delete"


class AdminError(RuntimeError):
    """관리자 요청을 거절한 이유. 메시지가 그대로 화면에 나간다."""


class UsersUnavailable(AdminError):
    """`users` 를 읽을 수 없다 — 판단 근거가 없으므로 아무것도 하지 않는다."""


@dataclass
class Actor:
    """행위를 한 관리자. 감사 로그에 그대로 박힌다."""

    user_id: str
    email: str | None


@dataclass
class UserPage:
    rows: list[AdminUserRow]
    total: int
    admin_count: int


@dataclass
class DeleteReport:
    """무엇이 함께 사라졌는지. 테이블별 삭제 행 수."""

    deleted: dict[str, int]

    @property
    def owned_rows(self) -> int:
        return sum(count for table, count in self.deleted.items() if table != "users")


async def _require_users(repo: AdminRepository) -> None:
    """`users` 를 읽을 수 없으면 503 으로 끊는다. **회원을 만지는 모든 경로가 지난다.**

    예전에는 목록 조회에만 있었다. 그래서 상세·권한변경·삭제 세 경로는 `users` 가
    아예 없는 DB 에서도 프로브를 건너뛰고 곧바로 500 을 냈다 — 같은 원인에 화면이
    "백엔드에 닿지 못했습니다"(500) 와 "마이그레이션을 확인하세요"(503) 두 가지로
    답하는 상태였고, 사용자가 보는 쪽이 대개 틀린 쪽이었다.

    헬퍼로 올려 둔 이유는 그것뿐이다: **한 곳을 고치면 네 경로가 함께 고쳐진다.**
    """
    if await repo.users_are_readable():
        return

    raise UsersUnavailable(
        "users 테이블을 읽을 수 없습니다. 백엔드가 프런트와 같은 Supabase 를 "
        "보고 있는지, `alembic upgrade head` 가 적용됐는지 확인하세요 — 테이블과 "
        "role 컬럼은 baseline 리비전(0001_baseline)이 만듭니다."
    )


async def get_user(repo: AdminRepository, user_id: str) -> AdminUserRow | None:
    """회원 한 명. 없으면 None (404 는 라우터가 만든다).

    라우터가 `repo.find_user` 를 직접 부르지 않게 한 겹을 둔 것은 프로브 때문이다 —
    스키마가 없을 때 이 경로만 500 을 내면 화면이 틀린 원인을 안내한다.
    """
    await _require_users(repo)
    return await repo.find_user(user_id)


async def list_users(
    repo: AdminRepository, *, keyword: str = "", limit: int = 50, offset: int = 0
) -> UserPage:
    """회원 한 페이지 + 전체 건수 + 관리자 수.

    `admin_count` 를 함께 내는 것은 화면이 **마지막 관리자의 강등 버튼을 미리
    비활성화**할 수 있게 하기 위해서다. 서버가 어차피 막지만, 누를 수 있는 버튼을
    두고 눌렀을 때 거절하는 것은 나쁜 화면이다.
    """
    await _require_users(repo)

    return UserPage(
        rows=await repo.list_users(keyword=keyword, limit=limit, offset=offset),
        total=await repo.count_users(keyword),
        admin_count=await repo.count_admins(),
    )


async def set_role(
    session: AsyncSession, repo: AdminRepository, *, actor: Actor, user_id: str, role: str
) -> AdminUserRow:
    """권한을 바꾼다. 거절 사유는 예외 메시지로 나간다.

    거절도 **기록한다** — 누가 마지막 관리자를 계속 강등하려 하는지는 봐야 할 신호다.
    """
    if role not in ROLES:
        raise AdminError(f"알 수 없는 권한입니다: {role!r}")

    await _require_users(repo)

    target = await repo.find_user(user_id)
    if target is None:
        raise AdminError("그 회원을 찾을 수 없습니다.")

    if target.role == role:
        # 바뀌는 것이 없으면 기록도 남기지 않는다. 같은 값을 다시 눌러 로그가
        # 부풀면, 진짜 변경이 그 사이에 묻힌다.
        return target

    granting = role == ADMIN_ROLE
    action = ACTION_ROLE_GRANT if granting else ACTION_ROLE_REVOKE

    reason = await _refuse_revocation(repo, actor=actor, target=target, granting=granting)
    if reason:
        await repo.record(
            actor_user_id=actor.user_id,
            actor_email=actor.email,
            action=action,
            target_user_id=target.id,
            target_email=target.email,
            detail=f"거절: {reason}",
            ok=False,
        )
        await session.commit()
        raise AdminError(reason)

    await repo.set_role(user_id, role)
    await repo.record(
        actor_user_id=actor.user_id,
        actor_email=actor.email,
        action=action,
        target_user_id=target.id,
        target_email=target.email,
        detail=f"{target.role} → {role}",
    )
    # 권한 변경과 기록이 **한 트랜잭션**이다. 나눠 커밋하면 그 사이에 프로세스가
    # 죽었을 때 "권한은 바뀌었는데 기록이 없는" 행이 남는다.
    await session.commit()

    logger.warning(
        "권한 변경: %s → %s (대상 %s, 실행 %s)",
        target.role,
        role,
        target.email or target.id,
        actor.email or actor.user_id,
    )
    return await repo.find_user(user_id) or target


async def _refuse_revocation(
    repo: AdminRepository, *, actor: Actor, target: AdminUserRow, granting: bool
) -> str | None:
    """강등을 거절할 이유. 없으면 None.

    **부여(grant)는 막지 않는다.** 관리자가 늘어나는 것으로 잠기는 일은 없다.
    막아야 하는 것은 줄어드는 방향뿐이다.
    """
    if granting:
        return None

    if target.id == actor.user_id:
        # ①의 우회를 막는 것이기도 하다. 관리자가 둘일 때 서로를 강등하는 것은
        # 막을 수 없지만(그건 권한 있는 사람의 판단이다), 자기 자신을 지우는 것은
        # 거의 항상 실수다 — 되돌리려면 방금 잃은 권한이 필요하다.
        return "자기 자신의 관리자 권한은 회수할 수 없습니다. 다른 관리자에게 요청하세요."

    if await repo.count_admins() <= 1:
        return "마지막 관리자입니다. 먼저 다른 관리자를 지정하세요."

    return None


async def delete_user(
    session: AsyncSession, repo: AdminRepository, *, actor: Actor, user_id: str
) -> DeleteReport:
    """회원과 그 사람의 데이터를 지운다.

    ## 고아를 남기지 않는다

    회원 소유 데이터가 소유자를 **외래키가 아니라 문자열**(`owner_key`)로 들면
    `users` 행만 지워서는 그 사람의 데이터가 남는다. 그런 테이블은
    `repositories/admin._OWNED_TABLES` 에 적고, 여기서 **이 사람의 행만** 같은
    트랜잭션에서 함께 지운다. (사주 DB 에는 지금 그런 테이블이 없다.)
    """
    await _require_users(repo)

    target = await repo.find_user(user_id)
    if target is None:
        raise AdminError("그 회원을 찾을 수 없습니다.")

    if target.id == actor.user_id:
        return await _refuse_delete(
            session, repo, actor=actor, target=target,
            reason="자기 계정은 관리자 화면에서 삭제할 수 없습니다.",
        )

    if target.role == ADMIN_ROLE and await repo.count_admins() <= 1:
        return await _refuse_delete(
            session, repo, actor=actor, target=target,
            reason="마지막 관리자입니다. 먼저 다른 관리자를 지정하세요.",
        )

    counts = await repo.delete_user(user_id)
    report = DeleteReport(deleted=counts)

    await repo.record(
        actor_user_id=actor.user_id,
        actor_email=actor.email,
        action=ACTION_USER_DELETE,
        target_user_id=target.id,
        target_email=target.email,
        detail=(
            f"함께 삭제된 소유 데이터 {report.owned_rows}건"
        ),
    )
    await session.commit()

    logger.warning(
        "회원 삭제: %s (소유 데이터 %d건, 실행 %s)",
        target.email or target.id,
        report.owned_rows,
        actor.email or actor.user_id,
    )
    return report


async def _refuse_delete(
    session: AsyncSession,
    repo: AdminRepository,
    *,
    actor: Actor,
    target: AdminUserRow,
    reason: str,
) -> DeleteReport:
    """거절을 기록하고 올린다. 성공만 남기면 그 시도는 없던 일이 된다."""
    await repo.record(
        actor_user_id=actor.user_id,
        actor_email=actor.email,
        action=ACTION_USER_DELETE,
        target_user_id=target.id,
        target_email=target.email,
        detail=f"거절: {reason}",
        ok=False,
    )
    await session.commit()
    raise AdminError(reason)


# ── 운영 현황 ──────────────────────────────────────────────────────────────


@dataclass
class BatchStatus:
    """배치 하나의 최근 상태."""

    name: str
    last_run_at: str | None
    last_run_ok: bool | None
    attempted: int
    answered: int
    applied: int
    detail: str | None
    last_failure_at: str | None
    last_failure_detail: str | None


@dataclass
class OpsSnapshot:
    """관리자 첫 화면이 보여줄 숫자들.

    **여기 있는 것은 전부 지금까지 DB 를 직접 쳐야만 보이던 값들이다.** 17회차 내내
    스크립트로 확인하던 것이고, 그 사실 자체가 이 화면이 필요한 이유다.
    """

    #: 배치 실행 기록 (`batch_runs`). 조용히 틀리는 경로의 **경보가 도착하는 곳**이다
    batches: list[BatchStatus]
    #: AI 토큰 사용량 (`llm_usage_days`). 사주 리포트·추가 질문이 쓴 누적값이다
    token_usage: LlmUsageSummary
    generated_at: str


#: 실행 기록을 남기는 배치. 지금은 만료 주문 파기(`saju_purge_service`) 하나다.
#:
#: 목록으로 두는 것은 배치가 늘 때 이 상수 한 줄만 늘리면 되게 하기 위함이고,
#: 화면도 목록을 그리므로 함께 나타난다.
_RECORDED_BATCHES: tuple[str, ...] = ("saju_purge",)


async def _batch_statuses(runs: BatchRunRepository) -> list[BatchStatus]:
    """배치마다 '마지막 실행' 과 '마지막 실패' 를 함께 읽는다.

    둘을 함께 주는 이유는 스키마 주석에 있다 — 하나만으로는 "계속 성공" 과 "어제
    실패했고 오늘 성공", 그리고 "실패가 없다" 와 "아예 돌지 않았다" 를 구분할 수 없다.
    """
    statuses: list[BatchStatus] = []
    for name in _RECORDED_BATCHES:
        last = await runs.last_run(name)
        failure = await runs.last_failure(name)
        statuses.append(
            BatchStatus(
                name=name,
                last_run_at=last.finished_at.isoformat() if last else None,
                last_run_ok=last.ok if last else None,
                attempted=last.attempted if last else 0,
                answered=last.answered if last else 0,
                applied=last.applied if last else 0,
                detail=last.detail if last else None,
                last_failure_at=failure.finished_at.isoformat() if failure else None,
                last_failure_detail=failure.detail if failure else None,
            )
        )
    return statuses


async def _token_usage_or_empty(usage: LlmUsageRepository) -> LlmUsageSummary:
    """토큰 사용량. **못 읽어도 화면 전체를 막지 않는다.**

    이 조회 하나가 500 이 되면 운영 현황의 **모든 것**이 사라진다 — 특히 파기
    배치가 실패하고 있다는 경보다. 그것을 부가 정보 하나 때문에 잃을 수는 없다.

    구체적으로는 백엔드가 `alembic upgrade head` 보다 먼저 배포된 순간이다.
    `llm_usage_days` 가 아직 없어 `UndefinedTable` 이 나고, 등록된 핸들러가 없으니
    그대로 500 이 된다. 그때 화면은 "아직 기록이 없습니다" 를 보여야 맞다 —
    사실이 그렇고, 0 은 이미 그 화면이 그릴 줄 아는 모양이다.
    """
    try:
        return await usage.summary()
    except SQLAlchemyError:
        logger.warning(
            "AI 토큰 사용량을 읽지 못했습니다 — 나머지 운영 현황은 그대로 보여 줍니다",
            exc_info=True,
        )
        return LlmUsageSummary.empty()


async def get_ops_snapshot(
    runs: BatchRunRepository,
    usage: LlmUsageRepository,
) -> OpsSnapshot:
    """운영 현황 한 벌. 배치를 **돌리지 않고** 기록을 읽기만 한다."""
    return OpsSnapshot(
        batches=await _batch_statuses(runs),
        token_usage=await _token_usage_or_empty(usage),
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
