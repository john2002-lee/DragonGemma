#Requires -Version 5.1
# deploy.ps1 이 dot-source 하는 `.env` 헬퍼. gcloud 를 부르지 않으므로 따로 시험할 수 있다.

# `.env` 를 키→값 해시로 읽는다. 없으면 빈 해시.
function Read-DotEnv {
  param([Parameter(Mandatory)][string]$Path)
  $vals = @{}
  if (-not (Test-Path $Path)) { return $vals }
  foreach ($line in Get-Content $Path -Encoding UTF8) {
    $t = $line.Trim()
    if ($t -eq "" -or $t.StartsWith("#")) { continue }
    $i = $t.IndexOf("=")
    if ($i -lt 1) { continue }
    # 값에 '=' 가 들어가는 경우가 있다 (base64 패딩) — 첫 '=' 에서만 쪼갠다.
    $vals[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim()
  }
  return $vals
}

# **사주 DB 가 주식 DB 와 같으면 배포를 멈춘다.**
#
# 가장 쉬운 실수는 옆 폴더의 `SajuStock/back/.env` 를 통째로 복사해 오는 것이다. 그러면
# 옛 공용 DB 주소가 `DRAGONGEMMA_DATABASE_URL` 로 올라가고, 옛 DB 에도 사주 테이블이 전부
# 있으므로 서비스는 **멀쩡히 돈다** — DB 분리만 조용히 안 된 상태가 된다. CI 워크플로는
# 마이그레이션 잡이 모르는 리비전에서 죽어 이것을 잡지만, 이 스크립트에는 그 단계가 없다.
function Assert-NotStockDatabase {
  param(
    [Parameter(Mandatory)][string]$SajuUrl,
    [string]$StockEnvPath
  )
  if ([string]::IsNullOrWhiteSpace($SajuUrl)) {
    throw ".env 에 DATABASE_URL 이 없다 — 사주 전용 DB 주소를 넣어라."
  }
  if (-not $StockEnvPath -or -not (Test-Path $StockEnvPath)) { return }
  $stock = (Read-DotEnv -Path $StockEnvPath)["DATABASE_URL"]
  if ($stock -and ($stock.Trim() -eq $SajuUrl.Trim())) {
    throw ("DATABASE_URL 이 주식 백엔드($StockEnvPath)와 같다. 사주는 전용 DB 를 쓴다 — " +
      "새 Supabase 프로젝트 주소를 넣고 `alembic upgrade head` 를 먼저 돌려라.")
  }
}
