# DragonGemma — 사주 (dragongemma.com)

2026-11-16 `SajuStock` 모노레포에서 사주 서비스만 떼어 낸 프로젝트다. 주식은 `C:\AIOT21_Stock` 으로 갔다.

| 폴더 | 내용 | 출처 |
|---|---|---|
| `front/` | Next.js 사주 프런트 + 로또 (Vercel `saju-stock`) | `SajuStock/front` |
| `back/` | FastAPI 사주 백엔드 (Cloud Run `dragongemma-back`, 사주 전용 DB) | `SajuStock/A_DragonGemma/back` |

실행·검증 방법은 각 폴더의 README / AGENTS.md 를 본다. 운영 전환 순서는 `back/README.md` "전환 순서".

## 아직 원본 저장소에 묶여 있는 것

- **배포는 아직 `SajuStock` 저장소에서 나간다.** 이 폴더는 복사본이다.
- 사주 백엔드 운영 전환(새 Supabase, 데이터 이전, 첫 배포, Vercel `SAJU_API_BASE_URL`·
  `AUTH_DATABASE_URL` 교체)은 아직 안 했다.
- GitHub Actions 의 WIF 는 `repo:john2002-lee/sajuStock` 에 묶여 있다.
  새 GitHub 저장소로 옮기면 WIF 조건을 다시 잡아야 한다(`back/deploy/setup-cicd.ps1`). 두 프로젝트가
  같은 GCP 프로젝트의 프로바이더를 쓰므로, 한쪽 저장소만 허용하도록 덮어쓰면 다른 쪽 배포가 막힌다.
- `lotto-weekly.yml` 은 `front/` 의 데이터 파일을 커밋·푸시한다 — 새 저장소가 Vercel 에
  연결된 뒤에만 의미가 있다.
- Vercel 프로젝트를 이 저장소에 다시 연결할 때 Root Directory 는 `front`.
