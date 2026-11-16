import { adminHeaders, type AdminActor } from "@/lib/auth/admin";
import { apiGet, apiSend } from "@/lib/api";
import {
  toAdminUser,
  toDeleted,
  toOpsSnapshot,
  type WireDeleteResult,
} from "../model/mappers";
import type {
  AdminUser,
  AdminUserPage,
  AuditEntry,
  OpsSnapshot,
  Role,
  VisitStats,
  WireAdminUser,
  WireAuditEntry,
  WireOpsSnapshot,
  WireVisitStats,
} from "../model/types";

/**
 * 관리자 API 호출. **서버에서만 실행된다.**
 *
 * 모든 함수가 `AdminActor` 를 첫 인자로 받는다. 이건 편의가 아니라 **강제**다 —
 * `AdminActor` 는 `requireAdmin()` 만이 만들 수 있으므로, 인가를 통과하지 않고는
 * 이 함수들을 부를 수 없다. 호출부가 실수로 가드를 빠뜨리면 타입 에러가 난다.
 *
 * 캐시하지 않는다(`apiGet` = axios). 관리자 화면은 지금 이 순간의 상태를 봐야 하고,
 * 권한을 바꾼 직후 예전 목록이 뜨면 방금 한 일을 의심하게 된다.
 */

export async function fetchOps(actor: AdminActor): Promise<OpsSnapshot> {
  const raw = await apiGet<WireOpsSnapshot>("/admin/ops", {
    headers: adminHeaders(actor),
  });

  return toOpsSnapshot(raw);
}

export async function fetchVisits(
  actor: AdminActor,
  options: { limit?: number; offset?: number } = {},
): Promise<VisitStats> {
  const raw = await apiGet<WireVisitStats>("/admin/visits", {
    query: { limit: options.limit ?? 50, offset: options.offset ?? 0 },
    headers: adminHeaders(actor),
  });

  return {
    totalVisitors: raw.total_visitors,
    totalVisitDays: raw.total_visit_days,
    anonVisitors: raw.anon_visitors,
    memberVisitors: raw.member_visitors,
    todayVisitors: raw.today_visitors,
    today: raw.today,
    // 서버가 빈 날까지 채워 보낸다 — 여기서 축을 다시 세우지 않는다.
    // 세우면 두 곳이 날짜를 판단하고, 그 둘이 어긋나는 순간 그래프가 하루 밀린다.
    daily: (raw.daily ?? []).map((point) => ({
      day: point.day,
      visitors: point.visitors,
    })),
    members: (raw.members ?? []).map((row) => ({
      userId: row.user_id,
      email: row.email,
      name: row.name,
      visitCount: row.visit_count,
      lastSeenAt: row.last_seen_at,
      firstSeenAt: row.first_seen_at,
    })),
    memberTotal: raw.member_total,
    generatedAt: raw.generated_at,
  };
}

export async function fetchUsers(
  actor: AdminActor,
  options: { q?: string; limit?: number; offset?: number } = {},
): Promise<AdminUserPage> {
  const raw = await apiGet<{
    rows: WireAdminUser[];
    total: number;
    admin_count: number;
  }>("/admin/users", {
    query: { q: options.q, limit: options.limit ?? 50, offset: options.offset ?? 0 },
    headers: adminHeaders(actor),
  });

  return {
    rows: raw.rows.map(toAdminUser),
    total: raw.total,
    adminCount: raw.admin_count,
  };
}

export async function fetchUser(actor: AdminActor, userId: string): Promise<AdminUser> {
  return toAdminUser(
    await apiGet<WireAdminUser>(`/admin/users/${encodeURIComponent(userId)}`, {
      headers: adminHeaders(actor),
    }),
  );
}

export async function fetchAudit(
  actor: AdminActor,
  limit = 50,
): Promise<AuditEntry[]> {
  const raw = await apiGet<{ rows: WireAuditEntry[] }>("/admin/audit", {
    query: { limit },
    headers: adminHeaders(actor),
  });

  return raw.rows.map((row) => ({
    id: row.id,
    createdAt: row.created_at,
    actorEmail: row.actor_email,
    action: row.action,
    targetEmail: row.target_email,
    detail: row.detail,
    ok: row.ok,
  }));
}

export async function updateRole(
  actor: AdminActor,
  userId: string,
  role: Role,
): Promise<AdminUser> {
  return toAdminUser(
    await apiSend<WireAdminUser>(
      "patch",
      `/admin/users/${encodeURIComponent(userId)}/role`,
      { role },
      { headers: adminHeaders(actor) },
    ),
  );
}

/** 회원 삭제. 돌려주는 값은 `{ 테이블: 삭제 행 수 }` 다 (`model/mappers.toDeleted`). */
export async function deleteUser(
  actor: AdminActor,
  userId: string,
): Promise<Record<string, number>> {
  const raw = await apiSend<WireDeleteResult>(
    "delete",
    `/admin/users/${encodeURIComponent(userId)}`,
    undefined,
    { headers: adminHeaders(actor) },
  );

  return toDeleted(raw);
}
