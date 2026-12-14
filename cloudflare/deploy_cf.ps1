# 피슐랭 → Cloudflare Pages 올리기(배포_클라우드플레어.cmd 가 실행). 데이터·화면을 다시 묶고(build_cf.py) 비밀 키 검사 뒤 올린다.
#   처음 한 번: -Setup  (Pages 프로젝트 만들기, D1 표 만들기, 세션 비밀 키 넣기)
param([switch]$Setup)
$ErrorActionPreference = 'Continue'   # wrangler 가 경고를 stderr 로 내보내므로 Stop 이면 멈춰 버린다
Set-Location -LiteralPath $PSScriptRoot
$py = 'C:\Users\mingy\anaconda3\python.exe'
& $py build_cf.py
if ($LASTEXITCODE -ne 0) { Write-Host '[중지] 묶음 만들기 실패(비밀 키가 섞였을 수 있음)' -ForegroundColor Red; exit 1 }
if ($Setup) {
    npx --yes wrangler@latest pages project create pishulaeng --production-branch main
    npx --yes wrangler@latest d1 execute pishulaeng --remote --file schema.sql
    $bytes = New-Object byte[] 48; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [Convert]::ToBase64String($bytes) | npx --yes wrangler@latest pages secret put SESSION_SECRET --project-name pishulaeng
}
npx --yes wrangler@latest pages deploy --project-name pishulaeng --branch main --commit-dirty=true
if ($LASTEXITCODE -ne 0) { Write-Host '[오류] 올리지 못했습니다. npx wrangler login 으로 다시 로그인해 보세요.' -ForegroundColor Red; exit 1 }
Write-Host '완료: https://pishulaeng.pages.dev' -ForegroundColor Green
