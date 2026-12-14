# 레몽 챗봇 → 오라클 클라우드 서버로 올리기(배포.cmd 가 실행). 내 PC 에서 바뀐 코드·화면·DB 를 올리고 챗봇을 다시 켠다.
#   배포.cmd            업데이트(보통 30초 안팎)
#   배포.cmd --setup    처음 한 번: 서버에 설치까지
# 서버의 회원·찜·질문 기록(data\app.sqlite3)과 로그인 키(data\secret.key)는 덮어쓰지 않는다.
param([switch]$setup)
$ErrorActionPreference = 'Stop'
$Here = $PSScriptRoot
$Root = Split-Path $Here -Parent
$cfgPath = Join-Path $Here 'server.json'
if (-not (Test-Path $cfgPath)) {
    Write-Host "[오류] oracle\server.json 이 없습니다. server.example.json 을 복사해 서버 IP 와 키 파일 경로를 넣으세요." -ForegroundColor Red; exit 1
}
$cfg = Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
$target = "$($cfg.user)@$($cfg.host)"
$sshOpt = @('-i', $cfg.key, '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=15')

# 1) 올릴 파일 모으기(모델·패키지 폴더는 빼고)
$appCfg = Get-Content (Join-Path $Root 'config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$stage = Join-Path $env:TEMP 'lemong_deploy'
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force "$stage\chatbot", "$stage\web", "$stage\data" | Out-Null
Copy-Item (Join-Path $Root 'app.py'), (Join-Path $Root 'config.json') $stage
Copy-Item (Join-Path $Here 'requirements_server.txt'), (Join-Path $Here 'setup_server.sh') $stage
Copy-Item (Join-Path $Root 'chatbot\*.py') "$stage\chatbot"
Copy-Item (Join-Path $Root 'web\chat.html'), (Join-Path $Root 'web\dev.html'), (Join-Path $Root 'web\map.html') "$stage\web"
if ($appCfg.map_data) { Copy-Item (Join-Path $Root $appCfg.map_data) "$stage\$($appCfg.map_data)" -Recurse }
if ($appCfg.db) { Copy-Item (Join-Path $Root $appCfg.db) "$stage\$($appCfg.db)" }
$tgz = Join-Path $env:TEMP 'lemong_deploy.tgz'
if (Test-Path $tgz) { Remove-Item $tgz -Force }
tar -czf $tgz -C $stage .
Write-Host ("올릴 파일 묶음: {0:N1} MB" -f ((Get-Item $tgz).Length / 1MB))

# 2) 서버로 보내기
scp @sshOpt $tgz "${target}:/tmp/lemong_deploy.tgz"
if ($LASTEXITCODE -ne 0) { Write-Host '[오류] 서버로 보내지 못했습니다. server.json 의 IP·키 파일, 서버가 켜져 있는지 확인하세요.' -ForegroundColor Red; exit 1 }

# 3) 서버에서 풀고 다시 켜기
$remote = 'set -e; sudo mkdir -p /opt/lemong && sudo chown $USER:$USER /opt/lemong; tar -xzf /tmp/lemong_deploy.tgz -C /opt/lemong; ' +
          'sed -i ''s/\r$//'' /opt/lemong/setup_server.sh; '
if ($setup) {
    $dom = if ($cfg.domain) { $cfg.domain } else { '' }
    $remote += "bash /opt/lemong/setup_server.sh $dom"
} else {
    $remote += '/opt/lemong/.venv/bin/pip install -q -r /opt/lemong/requirements_server.txt; sudo systemctl restart lemong; sleep 2; ' +
               'echo "상태: $(systemctl is-active lemong)"; echo "주소: https://$(cat /opt/lemong/.domain 2>/dev/null)"'
}
ssh @sshOpt $target $remote
if ($LASTEXITCODE -ne 0) { Write-Host '[오류] 서버에서 실행 중 문제가 생겼습니다. 위 메시지를 확인하세요.' -ForegroundColor Red; exit 1 }
Write-Host '배포 완료.' -ForegroundColor Green
