#Requires -Version 5.1
<#
  DragonGemma 사주 백엔드(back/)를 Cloud Run 에 배포한다.

  비밀은 `.env` 에서 읽어 Secret Manager 로 올린다 — 저장소에도, 이미지 레이어에도,
  셸 히스토리에도 남지 않는다. 비밀 아닌 값은 `deploy/env.yaml` 이 갖는다.

  전제:
    1. 프로젝트에 **결제 계정이 연결돼 있다** (없으면 API 활성화부터 막힌다)
    2. `alembic upgrade head` 가 **사주 전용 DB** 에 이미 돌았다 — 앱은 스키마를 만들지 않는다
    3. 주식 백엔드(sajustock-back)와 **같은 GCP 프로젝트**다. 그래서 Secret Manager 의
       이름에 `DRAGONGEMMA_` 접두를 붙인다 — 접두가 없으면 같은 이름의 `DATABASE_URL`
       시크릿에 새 버전을 쌓아 **주식 백엔드가 다음 배포 때 사주 DB 를 보게 된다.**

  사용:
    cd C:\A_DragonGemma\back
    .\deploy\deploy.ps1

  여러 번 돌려도 안전하다 — API 활성화·IAM 바인딩·시크릿 버전 추가·배포가 모두
  멱등이다(시크릿은 같은 값이면 새 버전이 하나 더 쌓일 뿐이다).
#>
param(
  [string]$Project = "project-b6d7001f-3a61-4b53-a5d",
  # DB 와 같은 리전이다. 요청 하나가 DB 를 여러 번 왕복하지만 사용자는 한 번만
  # 왕복하므로, 서울(asia-northeast3)보다 Supabase 옆(ap-northeast-1)이 빠르다.
  [string]$Region  = "asia-northeast1",
  [string]$Service = "dragongemma-back",
  # Secret Manager 이름 접두. 컨테이너 안의 환경변수 이름은 접두 없이 그대로다.
  [string]$SecretPrefix = "DRAGONGEMMA_"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

# --- gcloud 헬퍼 ------------------------------------------------------------
# 함수 정의는 `deploy/gcloud-lib.ps1` 에 있다. setup-cicd.ps1 도 같은 파일을 쓴다.
#
# 여기 복사해 두지 않는 이유: 그 안에는 "stderr 를 실패 신호로 쓰지 않는다" 는
# 비직관적인 회피가 들어 있다(그 파일 머리말에 이유가 적혀 있다). 같은 회피가 두
# 파일에 있으면 한쪽만 고치는 날이 오고, 그때 증상은 "어떤 스크립트에서는 되고
# 어떤 스크립트에서는 안 된다" 가 된다.
. (Join-Path $PSScriptRoot "gcloud-lib.ps1")
$gcloud = Resolve-Gcloud
Write-Host "gcloud: $gcloud" -ForegroundColor DarkGray

# --- 1. .env 파싱 -----------------------------------------------------------
$envPath = Join-Path $root ".env"
if (-not (Test-Path $envPath)) { throw "back/.env 가 없다: $envPath" }

. (Join-Path $PSScriptRoot "env-lib.ps1")
$vals = Read-DotEnv -Path $envPath

# 옛 공용 DB 를 그대로 올리는 실수를 막는다 (env-lib.ps1 의 Assert-NotStockDatabase 주석).
# 2026-11-16 프로젝트 분리 후 주식 .env 는 형제 폴더(C:\AIOT21_Stock\back)에 있고, 분리 전 원본
# (C:\AIOT21\SajuStock\back)에도 같은 공용 DB 주소가 남아 있다. 찾은 것을 전부 대조한다 —
# 하나도 못 찾으면 이 검사가 조용히 꺼지므로 경고를 남긴다.
$driveRoot = Split-Path -Parent (Split-Path -Parent $root)
$stockEnvCandidates = @(
  (Join-Path $driveRoot "AIOT21_Stock\back\.env"),
  (Join-Path $driveRoot "AIOT21\SajuStock\back\.env")
) | Where-Object { Test-Path $_ }
if (-not $stockEnvCandidates) {
  Write-Warning "주식 백엔드 .env 를 찾지 못해 공용 DB 대조를 건너뛴다. DATABASE_URL 이 사주 전용 DB 인지 직접 확인하라."
}
foreach ($stockEnv in $stockEnvCandidates) {
  Assert-NotStockDatabase -SajuUrl $vals["DATABASE_URL"] -StockEnvPath $stockEnv
}

# --- 2. API 활성화 ----------------------------------------------------------
Write-Host "== API 활성화" -ForegroundColor Cyan
Invoke-GcloudOrDie -What "services enable" -GcArgs @("services","enable",
  "run.googleapis.com","artifactregistry.googleapis.com",
  "cloudbuild.googleapis.com","secretmanager.googleapis.com",
  "--project",$Project)

# --- 3. 비밀 등록 -----------------------------------------------------------
# 목록은 `deploy/secret-keys.txt` 가 갖는다 — 워크플로의 배포 스텝도 **같은 파일** 을
# 읽는다. 배열을 여기 두면 새 비밀을 추가할 때 한쪽만 고치게 되고, 그 증상은 배포된
# 컨테이너에서만 나타난다 (그 파일 머리말의 AMPLITUDE 사례).
$secretKeys = Get-SecretKeys -Path (Join-Path $PSScriptRoot "secret-keys.txt")

# 존재 여부를 키마다 `describe` 로 묻지 않는다 — 없을 때 stderr 를 쓰는 호출이라
# 위의 함정을 매번 건드린다. 목록을 한 번 받아 대조하면 stderr 가 아예 없다.
Write-Host "== 시크릿 등록" -ForegroundColor Cyan
$existing = Get-GcloudLines -What "secrets list" -GcArgs @("secrets","list",
  "--project",$Project,"--format=value(name.basename())")

$bound = @()
foreach ($k in $secretKeys) {
  $v = $vals[$k]
  if ([string]::IsNullOrWhiteSpace($v)) {
    Write-Host "   - $k : .env 에 값이 없어 건너뛴다" -ForegroundColor DarkYellow
    continue
  }

  $name = "$SecretPrefix$k"
  if ($existing -notcontains $name) {
    Invoke-GcloudOrDie -What "secrets create $name" -GcArgs @("secrets","create",$name,
      "--replication-policy=automatic","--project",$Project)
  }

  # **파이프가 아니라 임시 파일로 넣는다.** PowerShell 의 `"x" | gcloud --data-file=-`
  # 은 값 끝에 CRLF(인코딩에 따라 BOM 까지)를 붙인다. 그러면 DB 비밀번호나 HMAC 키가
  # 눈에 안 보이는 한 글자 때문에 틀리고, 증상은 "비밀번호가 틀렸다" 로만 나온다.
  $tmp = [System.IO.Path]::GetTempFileName()
  try {
    [System.IO.File]::WriteAllText($tmp, $v, (New-Object System.Text.UTF8Encoding($false)))
    Invoke-GcloudOrDie -What "secrets versions add $name" -GcArgs @("secrets","versions","add",$name,
      "--data-file=$tmp","--project",$Project)
  } finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
  }

  $bound += "$k=${name}:latest"
  Write-Host "   + $k  ($name)" -ForegroundColor Green
}

if ($bound.Count -eq 0) { throw ".env 에서 올릴 비밀을 하나도 못 찾았다 — 파싱을 확인하라." }

# --- 4. Compute 기본 서비스계정 권한 ----------------------------------------
# 이 계정 하나가 **두 가지 역할**을 한다: Cloud Build 가 빌드를 돌리는 신분이자,
# Cloud Run 컨테이너가 실행되는 신분이다. 그래서 필요한 권한도 두 갈래다.
#
#   secretmanager.secretAccessor  — 런타임이 --set-secrets 를 읽는다
#   cloudbuild.builds.builder     — 빌드가 소스 zip(GCS)을 읽고, 이미지를
#                                   Artifact Registry 에 밀고, 빌드 로그를 쓴다
#
# 두 번째가 없으면 `run deploy --source` 가 소스 업로드까지 성공한 뒤 빌드 단계에서
# `storage.objects.get denied` 로 죽는다. 예전 프로젝트는 이 계정이 자동으로
# `roles/editor` 를 받아 문제가 드러나지 않았지만, 신규 프로젝트는 받지 않는다 —
# 그래서 "예제 그대로 했는데 나만 안 되는" 증상이 된다.
$num = Get-GcloudValue -What "projectNumber 조회" -GcArgs @("projects","describe",$Project,
  "--format=value(projectNumber)")
$sa = "$num-compute@developer.gserviceaccount.com"

$roles = @("roles/secretmanager.secretAccessor", "roles/cloudbuild.builds.builder")
foreach ($role in $roles) {
  Write-Host "== $sa 에 $role 부여" -ForegroundColor Cyan
  Invoke-GcloudOrDie -Quiet -What "add-iam-policy-binding ($role)" -GcArgs @(
    "projects","add-iam-policy-binding",$Project,
    "--member=serviceAccount:$sa","--role=$role","--condition=None","--quiet")
}

# IAM 전파는 즉시가 아니다. 방금 준 권한으로 바로 빌드를 걸면 같은 403 을 다시
# 볼 수 있고, 그때는 원인이 "권한이 없음" 이 아니라 "아직 안 보임" 이라 헷갈린다.
Write-Host "   IAM 전파 대기 20초..." -ForegroundColor DarkGray
Start-Sleep -Seconds 20

# --- 5. 이미지 빌드 ---------------------------------------------------------
# **`run deploy --source` 를 쓰지 않는다.** 그쪽은 빌드 스텝을 gcloud 가 자기 마음대로
# 만들고, 그 스텝은 BuildKit 없이 레거시 빌더로 돈다. 우리 Dockerfile 은
# `RUN --mount=type=cache` 를 쓰므로 6번째 스텝에서 즉시 죽는다:
#
#   the --mount option requires BuildKit.
#
# 빌드를 `deploy/cloudbuild.yaml` 로 분리하면 BuildKit·타임아웃·머신타입을 우리가
# 정한다. 어차피 `--source` 는 빌드에 `--no-cache` 를 강제로 붙여서 레이어 캐시
# 이득도 없었다. 선택 근거는 그 파일 머리말에 적어 뒀다.
$repo = "cloud-run-source-deploy"
$repos = Get-GcloudLines -What "repositories list" -GcArgs @("artifacts","repositories","list",
  "--project",$Project,"--location",$Region,"--format=value(name.basename())")
if ($repos -notcontains $repo) {
  Write-Host "== Artifact Registry 저장소 생성: $repo" -ForegroundColor Cyan
  Invoke-GcloudOrDie -What "repositories create" -GcArgs @("artifacts","repositories","create",$repo,
    "--repository-format=docker","--location",$Region,"--project",$Project,"--quiet")
}

# 리비전마다 다른 태그를 준다. 같은 태그를 재사용하면 "지금 도는 것이 어느 빌드인지"
# 를 다이제스트로만 알 수 있고, 롤백할 때 되돌릴 지점을 이름으로 못 가리킨다.
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$image = "$Region-docker.pkg.dev/$Project/$repo/${Service}:$stamp"

# 로그를 GCS 로 명시한다. 기본값(CLOUD_LOGGING_ONLY)에서 빌드 로그가 한 줄도 안 남는
# 경우를 실제로 만났다 — 그때는 실패 원인이 `exit 1` 뿐이라 아무것도 알 수 없었다.
$logDir = "gs://${Project}_cloudbuild/deploy-logs"

Write-Host "== 이미지 빌드 (BuildKit · 첫 빌드 5~8분)" -ForegroundColor Cyan
Write-Host "   $image" -ForegroundColor DarkGray
Invoke-GcloudOrDie -What "builds submit" -GcArgs @("builds","submit",$root,
  "--project",$Project,"--region",$Region,
  "--config",(Join-Path $PSScriptRoot "cloudbuild.yaml"),
  "--substitutions=_IMAGE=$image",
  "--gcs-log-dir=$logDir")

# --- 6. 배포 ---------------------------------------------------------------
Write-Host "== Cloud Run 배포" -ForegroundColor Cyan
Invoke-GcloudOrDie -What "run deploy" -GcArgs @("run","deploy",$Service,
  "--image",$image,
  "--project",$Project,
  "--region",$Region,
  # Dockerfile 의 CMD 가 8000 고정이다. Cloud Run 기본값은 8080 이라 빼면 기동 실패다.
  "--port","8000",
  # 2026-12-14 실측(2 vCPU·2Gi 운영, 리포트 생성 포함 3시간 p99): 메모리 최대 약 8%
  # (≈160MiB), CPU 최대 약 12%(≈0.24 vCPU). 그래서 1 vCPU·512Mi 로 낮췄다 — 메모리 여유
  # 약 3배. 비용은 상시 1대의 vCPU 가 대부분이라 CPU 를 줄이는 것이 핵심이다.
  # 워크플로(dragongemma-back-deploy.yml)의 배포 스텝도 **같은 값**이어야 한다.
  "--memory","512Mi","--cpu","1",
  # 결제 뒤 리포트 생성(`services/saju_job_store`)과 파기 배치는 응답을 보낸 **뒤에**
  # 도는 백그라운드 작업이다 (`app/core/background.py`). Cloud Run 기본값은 요청 중에만
  # CPU 를 주므로 이 둘이 없으면 그 작업들이 응답 직후 얼어붙는다.
  "--no-cpu-throttling","--min-instances","1",
  # 분리 전 값(3)을 유지한다.
  "--max-instances","3",
  "--timeout","300","--concurrency","40",
  "--env-vars-file",(Join-Path $PSScriptRoot "env.yaml"),
  "--set-secrets",($bound -join ","),
  # 프런트 BFF 가 호출한다. 관리자 경로는 ADMIN_API_KEY 가, 유료 경로는 결제 확인과
  # 접근 토큰이 지킨다.
  "--allow-unauthenticated","--quiet")

# --- 7. 확인 ---------------------------------------------------------------
$url = Get-GcloudValue -What "서비스 URL 조회" -GcArgs @("run","services","describe",$Service,
  "--project",$Project,"--region",$Region,"--format=value(status.url)")

Write-Host ""
Write-Host "배포 완료: $url" -ForegroundColor Green
Write-Host "  헬스체크 : $url/health"
Write-Host "  API 문서 : $url/docs"
Write-Host ""
Write-Host "다음: 사주 프런트(Vercel) 의 SAJU_API_BASE_URL 을 $url/api/v1 로 바꾸고 프런트를 다시 배포한다." -ForegroundColor Yellow
Write-Host "      (CORS_ORIGINS 는 손대지 않는다 — 브라우저가 아니라 프런트 BFF 가 부른다. deploy/env.yaml 주석)" -ForegroundColor Yellow
