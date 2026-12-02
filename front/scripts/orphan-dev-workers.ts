/**
 * 부모가 죽고 남은 `next dev` 워커(Turbopack PostCSS 변환 프로세스)를 가려낸다.
 * 실행부는 `kill-orphan-dev-workers.ts` 다.
 *
 * 워커의 커맨드라인은 `node <front>\.next\dev\build\<hash>.js <port>` 꼴이다.
 * 부모(next dev)가 살아 있는 워커는 지금 쓰이는 것이므로 건드리지 않는다.
 */

export type ProcessInfo = Readonly<{
  pid: number;
  ppid: number;
  commandLine: string | null;
}>;

const normalize = (value: string): string =>
  value.replaceAll("/", "\\").toLowerCase();

/**
 * @param processes 시스템의 **전체** 프로세스 목록 — 부모 생존 여부를 여기서 판단한다.
 * @param frontDir 이 프로젝트의 front 디렉터리 절대 경로
 * @returns 종료해도 되는 고아 워커의 PID
 */
export function findOrphanDevWorkers(
  processes: readonly ProcessInfo[],
  frontDir: string,
): number[] {
  const alive = new Set(processes.map((p) => p.pid));
  const marker = `${normalize(frontDir).replace(/\\+$/, "")}\\.next\\dev\\build\\`;

  return processes
    .filter((p) => p.commandLine !== null)
    .filter((p) => normalize(p.commandLine as string).includes(marker))
    .filter((p) => !alive.has(p.ppid))
    .map((p) => p.pid);
}
