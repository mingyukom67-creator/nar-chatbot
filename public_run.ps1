# 외부 공개 실행(외부공개_실행.cmd 가 부름): 챗봇(8000) + Cloudflare 터널 → https://....trycloudflare.com 공개 주소
Set-Location -LiteralPath $PSScriptRoot
$cf = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cf) { $cf = @("${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe", "$env:ProgramFiles\cloudflared\cloudflared.exe",
                        (Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\cloudflared.exe')) | Where-Object { Test-Path $_ } | Select-Object -First 1 }
if (-not $cf) { $cf = 'cloudflared.exe' }
if (-not (Get-Command $cf -ErrorAction SilentlyContinue)) { Write-Host '[오류] cloudflared 가 없습니다. PowerShell 에서: winget install Cloudflare.cloudflared' -ForegroundColor Red; exit 1 }

$cfg = Get-Content config.json -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $cfg.password) { Write-Host '접속 비밀번호 없음: 주소를 아는 사람은 누구나 쓸 수 있습니다(비밀번호는 config.json 의 "password" 로 켤 수 있음).' }

# 1) 챗봇 서버(이미 8000번에 챗봇이 떠 있으면 그대로 쓴다)
$busy = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
$app = $null
if ($busy) {
    $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$($busy[0].OwningProcess)").CommandLine
    if ($cmd -match 'http\.server\s+8000') { Stop-Process -Id $busy[0].OwningProcess -Force; Start-Sleep 1; $busy = $null }
    elseif ($cmd -notmatch 'app\.py') { Write-Host "[오류] 8000번을 다른 프로그램이 씁니다: $cmd" -ForegroundColor Red; exit 1 }
    else { Write-Host '이미 켜진 챗봇을 그대로 씁니다(비밀번호 설정을 바꿨다면 그 창을 닫고 다시 실행하세요).' }
}
if (-not $busy) {
    Write-Host '챗봇을 켜는 중(약 30초)...'
    $app = Start-Process 'C:\Users\mingy\anaconda3\python.exe' -ArgumentList 'app.py' -WorkingDirectory $PSScriptRoot -PassThru -WindowStyle Minimized
    for ($i = 0; $i -lt 90; $i++) {
        Start-Sleep 2
        try { Invoke-WebRequest http://127.0.0.1:8000/api/status -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop | Out-Null; break }
        catch { if ($_.Exception.Response) { break } }
    }
}

# 2) 터널을 이 창에서 직접 돌린다(창을 닫으면 터널도 같이 꺼져 공개가 끝난다). 출력에서 공개 주소를 찾아 크게 보여 준다
Write-Host '터널을 여는 중... (이 창을 닫으면 외부 공개가 끝납니다)'
$shown = $false
try {
    & $cf tunnel --no-autoupdate --url http://127.0.0.1:8000 2>&1 | ForEach-Object {
        $line = "$_"
        if (-not $shown -and $line -match '(https://[a-z0-9-]+\.trycloudflare\.com)') {
            $url = $Matches[1]; $shown = $true
            Set-Clipboard -Value $url -ErrorAction SilentlyContinue
            Write-Host ''
            Write-Host '==================================================' -ForegroundColor Green
            Write-Host " 공개 주소: $url" -ForegroundColor Green
            Write-Host ' (클립보드에 복사됨. 이 주소를 다른 사람에게 보내면 됩니다)' -ForegroundColor Green
            Write-Host '==================================================' -ForegroundColor Green
            Write-Host '지도가 회색이면: developers.kakao.com → 내 애플리케이션 → 앱 설정 → 플랫폼 → Web'
            Write-Host "→ 사이트 도메인에 $url 을 추가하고 저장하세요(주소는 실행할 때마다 바뀝니다)."
            Write-Host '끝내려면 이 창을 닫으세요.'
            Write-Host ''
        } elseif ($line -match 'ERR|error') { Write-Host $line -ForegroundColor DarkGray }
    }
} finally {
    if ($app) { Stop-Process -Id $app.Id -Force -ErrorAction SilentlyContinue }
}
