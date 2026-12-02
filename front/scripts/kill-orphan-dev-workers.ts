/**
 * 부모가 죽은 `next dev` 워커를 정리한다. `npm run dev` 직전에 `predev` 로 돈다.
 *
 * ```
 * node scripts/kill-orphan-dev-workers.ts
 * ```
 *
 * ## 왜 필요한가 — Windows 는 자식을 같이 죽이지 않는다
 *
 * Turbopack 은 Tailwind(PostCSS) 변환을 별도 node 프로세스로 돌린다. dev 서버가
 * 비정상 종료(포트 taskkill, 터미널·에이전트 세션 종료)되면 Windows 에선 이
 * 워커들이 고아로 남아 하나에 70MB 가까운 커밋 메모리를 쥔 채 영원히 산다.
 * 2026-12-02 에 617개가 쌓여 가상 메모리 32GB 를 다 먹었고, 그 뒤로 dev 서버는
 * `Compiling /` 에서 heap OOM 으로 죽고 셸·브라우저까지 같이 쓰러졌다.
 *
 * ## 실패해도 dev 를 막지 않는다
 *
 * 정리는 보조 작업이다. 목록 조회나 종료가 실패하면 경고만 남기고 0 으로 끝낸다.
 */
import { execFileSync } from "node:child_process";
import path from "node:path";
import {
  findOrphanDevWorkers,
  type ProcessInfo,
} from "./orphan-dev-workers.ts";

const FRONT_DIR = path.resolve(import.meta.dirname, "..");

// 전체 프로세스를 받아야 부모 생존 여부를 판단할 수 있다.
const LIST_COMMAND = [
  "[Console]::OutputEncoding=[Text.Encoding]::UTF8;",
  "@(Get-CimInstance Win32_Process |",
  "Select-Object ProcessId,ParentProcessId,CommandLine) | ConvertTo-Json -Compress",
].join(" ");

type RawProcess = {
  ProcessId?: unknown;
  ParentProcessId?: unknown;
  CommandLine?: unknown;
};

function toProcessInfo(raw: RawProcess): ProcessInfo | null {
  if (typeof raw.ProcessId !== "number" || typeof raw.ParentProcessId !== "number") {
    return null;
  }
  return {
    pid: raw.ProcessId,
    ppid: raw.ParentProcessId,
    commandLine: typeof raw.CommandLine === "string" ? raw.CommandLine : null,
  };
}

function listProcesses(): ProcessInfo[] {
  const stdout = execFileSync(
    "powershell.exe",
    ["-NoProfile", "-NonInteractive", "-Command", LIST_COMMAND],
    { encoding: "utf8", maxBuffer: 64 * 1024 * 1024, windowsHide: true },
  );
  const parsed: unknown = JSON.parse(stdout);
  const rows = Array.isArray(parsed) ? parsed : [parsed];
  return rows
    .map((row) => toProcessInfo((row ?? {}) as RawProcess))
    .filter((p): p is ProcessInfo => p !== null);
}

function killAll(pids: readonly number[]): { killed: number; failed: number } {
  const results = pids.map((pid) => {
    try {
      process.kill(pid);
      return true;
    } catch {
      // 그 사이 스스로 끝났거나 권한이 없다 — 어느 쪽이든 dev 는 계속한다.
      return false;
    }
  });
  const killed = results.filter(Boolean).length;
  return { killed, failed: results.length - killed };
}

function main(): void {
  if (process.platform !== "win32") return;

  try {
    const orphans = findOrphanDevWorkers(listProcesses(), FRONT_DIR);
    if (orphans.length === 0) return;
    const { killed, failed } = killAll(orphans);
    console.log(
      `[predev] 고아 dev 워커 ${killed}개 정리` +
        (failed > 0 ? ` (실패 ${failed}개)` : ""),
    );
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    console.warn(`[predev] 고아 dev 워커 정리를 건너뜀: ${reason}`);
  }
}

main();
