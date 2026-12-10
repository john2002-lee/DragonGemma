import assert from "node:assert/strict";
import { test } from "node:test";

import { findTalisman, TALISMAN_ITEMS } from "./catalog.ts";

test("세 부적이 진열 순서대로 있다", () => {
  assert.deepEqual(
    TALISMAN_ITEMS.map((t) => [t.id, t.name]),
    [
      ["jinheung", "진흥부적"],
      ["heukgeum", "흑금수호인장"],
      ["silver", "실버수호창"],
    ],
  );
});

test("설명은 사용자가 정한 문장이다", () => {
  assert.equal(findTalisman("jinheung")?.description, "만사형통(萬事亨通)의 글귀를 담아 그린 소장용 부적 이미지");
  assert.equal(findTalisman("heukgeum")?.description, "벽사수호(辟邪守護)의 글귀를 흑금 색조로 그린 소장용 인장 이미지");
  assert.equal(findTalisman("silver")?.description, "무병강녕(無病康寧)의 글귀를 은빛으로 담은 소장용 부적 이미지");
});

// 공개 저장소의 `public/` 에는 견본만 있다. 원본 경로를 가리키면 그 자체로 유출이다.
test("미리보기는 견본 파일만 가리킨다", () => {
  for (const t of TALISMAN_ITEMS) {
    assert.equal(t.previewSrc, `/talismans/${t.id}-preview.webp`);
  }
});

// 효과를 약속하거나 암시하면(물리친다·지켜 준다·풀린다) 표시광고법상 과장 광고가 되고,
// 약관의 "효과 보장 없음" 과도 어긋난다. PG 심사도 효능 표현을 본다(2026-12-02).
// 설명은 **무엇을 그린 이미지인가**만 말하고, 언제나 "소장용 … 이미지" 로 끝난다.
test("설명은 효과를 말하지 않고 그림을 설명한다", () => {
  for (const t of TALISMAN_ITEMS) {
    assert.match(t.description, /소장용 (부적|인장) 이미지$/, t.id);
    assert.doesNotMatch(t.description, /물리|막아|막힘|지켜|풀리|비는|액운|기운|건강|효험|효과/, t.id);
  }
});

test("모르는 id 는 없다고 답한다", () => {
  assert.equal(findTalisman("gold"), undefined);
});
