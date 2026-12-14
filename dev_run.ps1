# 이 PC 개발 폴더용 실행(챗봇_실행.cmd 가 부름). 8000번을 예전 지도 서버(지도_실행.cmd)가 쓰고 있으면 그 서버만 끄고 챗봇을 켠다.
Set-Location -LiteralPath $PSScriptRoot
$busy = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
foreach ($c in $busy) {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)"
    if ($proc.CommandLine -match 'http\.server\s+8000') {
        Write-Host '예전 지도 서버(지도_실행.cmd)가 8000번을 쓰고 있어 끕니다. 지도는 챗봇 안의 "지도로 보기" 탭에서 보시면 됩니다.'
        Stop-Process -Id $c.OwningProcess -Force
        Start-Sleep 1
    } else {
        Write-Host "[오류] 8000번 포트를 다른 프로그램이 쓰고 있습니다: $($proc.CommandLine)" -ForegroundColor Red
        Write-Host '그 프로그램을 끄고 다시 실행하세요.'
        exit 1
    }
}
Write-Host '레몽 맛집 챗봇을 켭니다. 준비되면 브라우저에 http://localhost:8000 이 열립니다. 이 창을 닫으면 꺼집니다.'
$env:PYTHONIOENCODING = 'utf-8'
Start-Job -ScriptBlock {
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep 2
        try { Invoke-WebRequest http://127.0.0.1:8000/api/status -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process 'http://localhost:8000'; break } catch {}
    }
} | Out-Null
& 'C:\Users\mingy\anaconda3\python.exe' app.py @args
