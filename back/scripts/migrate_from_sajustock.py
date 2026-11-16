"""분리 전 SajuStock DB → 새 사주(DragonGemma) DB 로 사주 데이터를 옮긴다.

    uv run python -m scripts.migrate_from_sajustock --source-url <옛 DB> --target-url <새 DB>
    uv run python -m scripts.migrate_from_sajustock --source-url ... --target-url ... --execute

(`-m` 으로 실행해야 프로젝트 루트가 sys.path 에 올라 `app` 패키지를 찾는다.)

## 순서

1. 새 Supabase 프로젝트를 만들고, 그 주소로 `DATABASE_URL=<새 DB> uv run alembic upgrade head`
2. 이 스크립트를 **인자 없이**(모의 실행) 돌려 옮길 건수를 본다
3. `--execute` 로 옮긴다 — 대상 쪽 **한 트랜잭션**이라 중간에 실패하면 아무것도 남지 않는다

## 무엇을 옮기나

- users · accounts · sessions · verification_token — 회원은 두 사이트가 공유했다.
  다시 가입하지 않게 **전부** 복사한다 (옛 DB 에도 남는다).
- admin_audit_log — 회원 권한 변경·삭제 기록. 회원과 함께 간다.
- saju_orders · saju_reports · saju_follow_ups · saju_shares — 구매한 리포트·공유 링크가
  새 사이트에서도 열려야 한다.
- talisman_orders · talisman_assets — 부적 주문과 원본.
- batch_runs (name='saju_purge' 만) — 파기 배치가 "한 번도 안 돌았다" 로 보이지 않게.

**옮기지 않는다**: `visit_days` · `llm_usage_days` — 사이트를 가르는 컬럼이 없어 사주 몫만
떼어낼 수 없다. 새 DB 에서 0 부터 쌓인다. 주식 테이블(listed_companies 등)도 당연히 제외.

## 안전장치

- 기본은 **모의 실행**이다. 건수만 출력하고 아무것도 쓰지 않는다.
- 원본은 **읽기 전용 트랜잭션**으로만 연다. 이 스크립트는 원본에 쓰지 않는다.
- 원본과 대상이 같은 DB 면, 대상이 `0001_baseline` 이 아니면, 대상 테이블에 행이 하나라도
  있으면 거부한다 — 두 번 돌려 중복이 생기는 일을 막는다.
- **한 번만 돈다.** 스냅샷 이후 옛 DB 에 들어온 쓰기(가입·주문·결제)는 옮기지 못하므로,
  돌리기 전에 옛 서비스의 결제를 닫는다 (README "전환 순서").
- 컬럼은 **대상 스키마 기준으로 이름을 명시해** 고른다. 원본에 없는 컬럼이 있으면 거부한다.
- 옮긴 뒤 테이블마다 건수를 다시 세어 원본과 대조하고, 어긋나면 롤백한다.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import MetaData, Table, func, insert, inspect, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db_url import is_postgres, normalize_url

#: 대상 DB 가 있어야 할 리비전. 다른 리비전이면 스키마가 이 스크립트가 아는 모양이 아니다.
EXPECTED_REVISION = "0001_baseline"

#: 한 번에 읽고 쓰는 행 수. 부적 원본(이미지 바이트)이 있어 너무 크게 잡지 않는다.
BATCH_SIZE = 500


@dataclass(frozen=True)
class TableSpec:
    name: str
    #: 원본에서 고를 행. None 이면 전부.
    where: str | None = None


#: **부모가 먼저다.** 외래키(accounts→users, saju_reports→saju_orders …)가 순서를 정한다.
TABLES: tuple[TableSpec, ...] = (
    TableSpec("users"),
    TableSpec("accounts"),
    TableSpec("sessions"),
    TableSpec("verification_token"),
    TableSpec("admin_audit_log"),
    TableSpec("saju_orders"),
    TableSpec("saju_reports"),
    TableSpec("saju_follow_ups"),
    TableSpec("saju_shares"),
    TableSpec("talisman_orders"),
    TableSpec("talisman_assets"),
    TableSpec("batch_runs", where="name = 'saju_purge'"),
)

#: 정수 id 시퀀스를 가진 테이블. 복사 뒤 시퀀스를 max(id) 로 맞춰야 다음 INSERT 가
#: 기존 id 와 부딪히지 않는다.
SERIAL_TABLES: tuple[str, ...] = (
    "admin_audit_log",
    "saju_reports",
    "saju_follow_ups",
    "batch_runs",
)


class MigrationRefused(RuntimeError):
    """옮기면 안 되는 상태. 메시지가 그대로 출력된다."""


def _engine(raw_url: str) -> AsyncEngine:
    url, connect_args = normalize_url(raw_url)
    return create_async_engine(url, poolclass=NullPool, connect_args=connect_args)


def _target_key(raw_url: str) -> tuple[str | None, str | None, int | None, str]:
    """같은 DB 를 가리키는지 비교할 키.

    **사용자명이 들어가야 한다.** Supabase 의 지역 풀러는 같은 리전의 프로젝트들이
    호스트·포트·DB 이름을 공유하고 `postgres.<ref>` 사용자명으로만 갈린다 — 사용자명을
    빼면 서로 다른 두 프로젝트를 같은 DB 로 보고 거부한다. 반대로 같은 DB 를 풀러와
    직접 연결로 따로 적으면 다른 키가 되지만, 그 경우는 대상 리비전 검사가 잡는다
    (원본은 옛 사슬의 리비전을 들고 있다).
    """
    parts = urlsplit(raw_url)
    return (parts.hostname, parts.username, parts.port, parts.path)


def _where(spec: TableSpec):  # noqa: ANN202 - SQLAlchemy TextClause
    return text(spec.where) if spec.where else None


async def _reflect(
    conn: AsyncConnection, names: Sequence[str], *, label: str
) -> dict[str, Table]:
    metadata = MetaData()

    def load(sync_conn) -> None:  # noqa: ANN001 - SQLAlchemy sync Connection
        present = set(inspect(sync_conn).get_table_names())
        missing = [name for name in names if name not in present]
        if missing:
            raise MigrationRefused(
                f"{label} DB 에 테이블이 없습니다: {', '.join(missing)} — "
                "원본은 분리 직전 리비전(d8e3f5a17b42), 대상은 0001_baseline 이어야 합니다."
            )
        metadata.reflect(bind=sync_conn, only=list(names))

    await conn.run_sync(load)
    return {name: metadata.tables[name] for name in names}


async def _count(conn: AsyncConnection, table: Table, spec: TableSpec | None = None) -> int:
    stmt = select(func.count()).select_from(table)
    if spec is not None and spec.where:
        stmt = stmt.where(_where(spec))
    return int((await conn.execute(stmt)).scalar_one())


async def _check_target(conn: AsyncConnection, tables: dict[str, Table]) -> None:
    revision = (await conn.execute(text("select version_num from alembic_version"))).scalar()
    if revision != EXPECTED_REVISION:
        raise MigrationRefused(
            f"대상 DB 리비전이 {revision!r} 입니다. {EXPECTED_REVISION} 이어야 합니다 — "
            "대상 주소로 `alembic upgrade head` 를 먼저 돌리세요."
        )
    filled = [name for name, table in tables.items() if await _count(conn, table)]
    if filled:
        raise MigrationRefused(
            "대상 DB 에 이미 행이 있습니다: "
            + ", ".join(filled)
            + " — 중복을 막기 위해 거부합니다. 빈 DB 에만 옮길 수 있습니다."
        )


def _columns(source: Table, target: Table) -> list[str]:
    missing = [c.name for c in target.columns if c.name not in source.columns]
    if missing:
        raise MigrationRefused(
            f"{target.name}: 원본에 없는 컬럼이 있습니다 ({', '.join(missing)}). "
            "원본 DB 가 분리 직전 리비전(d8e3f5a17b42)까지 올라가 있는지 확인하세요."
        )
    return [c.name for c in target.columns]


async def _copy_table(
    src: AsyncConnection, dst: AsyncConnection, spec: TableSpec, source: Table, target: Table
) -> int:
    names = _columns(source, target)
    stmt = select(*(source.c[name] for name in names))
    if spec.where:
        stmt = stmt.where(_where(spec))
    # 정렬은 재현성을 위해서다. 같은 원본이면 같은 순서로 들어간다.
    stmt = stmt.order_by(*source.primary_key.columns)

    copied = 0
    result = await src.stream(stmt)
    async for chunk in result.mappings().partitions(BATCH_SIZE):
        rows = [dict(row) for row in chunk]
        await dst.execute(insert(target), rows)
        copied += len(rows)
    return copied


async def _fix_sequences(dst: AsyncConnection) -> None:
    for name in SERIAL_TABLES:
        await dst.execute(
            text(
                f"select setval(pg_get_serial_sequence('{name}', 'id'), "
                f"coalesce((select max(id) from {name}), 1), "
                f"(select max(id) from {name}) is not null)"
            )
        )


async def run(source_url: str, target_url: str, *, execute: bool) -> int:
    for label, url in (("원본", source_url), ("대상", target_url)):
        if not is_postgres(url):
            raise MigrationRefused(f"{label} 주소가 Postgres 가 아닙니다.")
    if _target_key(source_url) == _target_key(target_url):
        raise MigrationRefused("원본과 대상이 같은 DB 를 가리킵니다.")

    names = [spec.name for spec in TABLES]
    src_engine, dst_engine = _engine(source_url), _engine(target_url)
    try:
        async with src_engine.connect() as src, dst_engine.connect() as dst:
            # 원본은 한 시점의 스냅샷으로 읽는다 — 옮기는 사이에 들어온 주문이 반쪽만
            # 넘어가지 않게. 읽기 전용이라 원본에는 아무것도 쓸 수 없다.
            await src.execute(text("set transaction isolation level repeatable read read only"))
            sources = await _reflect(src, names, label="원본")
            targets = await _reflect(dst, names, label="대상")
            await _check_target(dst, targets)

            planned = {spec.name: await _count(src, sources[spec.name], spec) for spec in TABLES}
            for spec in TABLES:
                scope = f" (where {spec.where})" if spec.where else ""
                print(f"  {spec.name:<20} {planned[spec.name]:>8}건{scope}")

            if not execute:
                print("\n모의 실행입니다. 옮기려면 --execute 를 붙이세요.")
                await dst.rollback()
                return 0

            for spec in TABLES:
                copied = await _copy_table(src, dst, spec, sources[spec.name], targets[spec.name])
                landed = await _count(dst, targets[spec.name])
                if copied != planned[spec.name] or landed != planned[spec.name]:
                    raise MigrationRefused(
                        f"{spec.name}: 예정 {planned[spec.name]}건 · 복사 {copied}건 · "
                        f"대상 {landed}건이 어긋납니다. 롤백합니다."
                    )
            await _fix_sequences(dst)
            await dst.commit()
            print("\n완료. 대상 DB 에 커밋했습니다.")
            return 0
    finally:
        await src_engine.dispose()
        await dst_engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    # 윈도우 기본 콘솔(cp949)에서 못 찍는 기호로 죽지 않게 한다.
    sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="SajuStock → DragonGemma 사주 데이터 이전")
    parser.add_argument("--source-url", required=True, help="분리 전 SajuStock DB")
    parser.add_argument(
        "--target-url", required=True, help="새 사주 DB (alembic upgrade head 완료)"
    )
    parser.add_argument("--execute", action="store_true", help="실제로 옮긴다 (기본: 모의 실행)")
    args = parser.parse_args(argv)

    try:
        return asyncio.run(run(args.source_url, args.target_url, execute=args.execute))
    except MigrationRefused as refused:
        print(f"거부: {refused}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
