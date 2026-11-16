"""저장소 경로 — 스크립트·테스트가 프런트와 저장소 루트를 찾는 한 곳.

이 백엔드는 한때 `SajuStock/A_DragonGemma/back/` 에 있었다(지금은 `A_DragonGemma/back/`).
그 전에는 `SajuStock/back/` 이라
`parents[2]` 가 곧 저장소 루트였고 그 옆에 `front/` 가 있었는데, 한 단계 깊어지면서
그 가정이 조용히 틀렸다 — 특히 "원본은 공개 저장소 밖에 둔다" 검사가 `A_DragonGemma/`
만 보게 되어 `SajuStock/` 아래 다른 폴더를 통과시킬 수 있었다.

그래서 루트는 **`.git` 을 찾아 올라가서** 정하고, 프런트는 후보를 순서대로 본다.
"""

from pathlib import Path

#: 이 백엔드 프로젝트 루트 (`.../A_DragonGemma/back`)
BACK_ROOT = Path(__file__).resolve().parents[1]


def repo_root() -> Path:
    """git 저장소 루트.

    못 찾으면(컨테이너 이미지처럼 `.git` 이 없는 곳) 백엔드 루트를 돌려준다. 그곳에서는
    "저장소 안인가" 검사가 백엔드 폴더 기준이 되어 **더 넓게** 거부하는 쪽으로 떨어진다.
    """
    for candidate in (BACK_ROOT, *BACK_ROOT.parents):
        if (candidate / ".git").exists():
            return candidate
    return BACK_ROOT


def saju_front_dir() -> Path:
    """사주 프런트(Next) 프로젝트 루트.

    후보 순서: ① `A_DragonGemma/front` (사주 프런트도 이리로 옮겨 오면) ②
    저장소 루트의 `front` (2026-11-16 현재 위치). 둘 다 없으면 ② 를 돌려주어,
    호출부가 "파일 없음" 으로 분명하게 실패하게 한다.
    """
    sibling = BACK_ROOT.parent / "front"
    if (sibling / "package.json").exists():
        return sibling
    return repo_root() / "front"
