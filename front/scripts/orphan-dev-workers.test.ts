import { strict as assert } from "node:assert";
import { describe, it } from "node:test";
import { findOrphanDevWorkers } from "./orphan-dev-workers.ts";

const FRONT = "C:\\A_DragonGemma\\front";
const WORKER = `"node" c:\\A_DragonGemma\\front\\.next\\dev\\build\\56416d4ae4ce586f.js 57498`;

describe("findOrphanDevWorkers", () => {
  it("부모가 죽은 이 프로젝트의 dev 워커만 고른다", () => {
    const processes = [
      { pid: 10, ppid: 999, commandLine: WORKER }, // 부모 999 없음 → 고아
      { pid: 11, ppid: 50, commandLine: WORKER }, // 부모 50 살아 있음 → 유지
      { pid: 50, ppid: 1, commandLine: "node next dev" },
    ];
    assert.deepEqual(findOrphanDevWorkers(processes, FRONT), [10]);
  });

  it("경로 대소문자·구분자 차이를 무시한다", () => {
    const processes = [
      { pid: 10, ppid: 999, commandLine: `node C:/a_dragongemma/FRONT/.next/dev/build/x.js 1` },
    ];
    assert.deepEqual(findOrphanDevWorkers(processes, FRONT), [10]);
  });

  it("다른 프로젝트의 워커와 무관한 node 는 건드리지 않는다", () => {
    const processes = [
      { pid: 10, ppid: 999, commandLine: `node C:\\other\\front\\.next\\dev\\build\\x.js 1` },
      { pid: 11, ppid: 999, commandLine: `"C:\\Program Files\\Adobe\\node.exe" main.js` },
      { pid: 12, ppid: 999, commandLine: null },
    ];
    assert.deepEqual(findOrphanDevWorkers(processes, FRONT), []);
  });
});
