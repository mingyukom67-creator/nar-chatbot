# 레몽 맛집 챗봇 실행. 실행.cmd 가 이 파일을 실행합니다. 옵션은 그대로 app.py 에 넘깁니다(예: --no-llm).
Set-Location -LiteralPath $PSScriptRoot
$vpy = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $vpy)) { Write-Host '먼저 "설치.cmd" 를 실행하세요.' -ForegroundColor Red; exit 1 }
$busy = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($busy) { Write-Host '[오류] 8000번 포트를 다른 프로그램이 쓰고 있습니다(예: 지도_실행.cmd). 그 창을 닫고 다시 실행하세요.' -ForegroundColor Red; exit 1 }
Write-Host '레몽 맛집 챗봇을 켭니다. 준비되면 브라우저에 http://localhost:8000 이 열립니다.'
Write-Host '이 창을 닫으면 챗봇이 꺼집니다.'
$env:HF_HUB_OFFLINE = '1'
$env:PYTHONIOENCODING = 'utf-8'
Start-Job -ScriptBlock {
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep 2
        try { Invoke-WebRequest http://127.0.0.1:8000/api/status -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process 'http://localhost:8000'; break } catch {}
    }
} | Out-Null
& $vpy app.py @args
