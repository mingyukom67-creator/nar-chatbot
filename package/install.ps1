# 레몽 맛집 챗봇 설치 (처음 한 번만, 인터넷 필요). 설치.cmd 가 이 파일을 실행합니다.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
Write-Host '============================================'
Write-Host ' 레몽 맛집 챗봇 설치 (처음 한 번만, 인터넷 필요)'
Write-Host '============================================'

function Fail($msg) { Write-Host "[오류] $msg" -ForegroundColor Red; exit 1 }

# 1) 파이썬 3.10~3.13 찾기
$py = $null
foreach ($v in '3.12', '3.11', '3.10', '3.13') {
    try { & py "-$v" -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @('py', "-$v"); break } } catch {}
}
if (-not $py) {
    try { & python -c "import sys; assert (3,10) <= sys.version_info[:2] <= (3,13)" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @('python') } } catch {}
}
if (-not $py) { Fail '파이썬 3.10~3.13 이 없습니다. https://www.python.org/downloads/ 에서 3.12 를 설치하세요("Add python.exe to PATH" 체크).' }
Write-Host "사용할 파이썬: $($py -join ' ')"

# 2) 이 폴더 안에 가상환경(.venv) - 다른 파이썬 설치에 영향 없음
$vpy = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $vpy)) {
    $exe = $py[0]; $rest = @($py | Select-Object -Skip 1)
    & $exe @rest -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail '가상환경을 만들지 못했습니다.' }
}
& $vpy -m pip install --upgrade pip --quiet

# 3) torch: NVIDIA GPU 가 있으면 CUDA 판, 없으면 CPU 판
$gpu = $false
try { & nvidia-smi *> $null; $gpu = ($LASTEXITCODE -eq 0) } catch {}
if ($gpu) {
    Write-Host 'NVIDIA GPU 확인 - GPU 판 torch 를 설치합니다(약 2.5GB, 몇 분 걸립니다).'
    & $vpy -m pip install torch==2.9.0 torchvision==0.24.0 --index-url https://download.pytorch.org/whl/cu126
} else {
    Write-Host 'GPU 가 없어 CPU 판 torch 를 설치합니다. 답변이 느리고(30초~1분), 피자 사진 분석은 쓸 수 없습니다.'
    & $vpy -m pip install torch==2.9.0 torchvision==0.24.0 --index-url https://download.pytorch.org/whl/cpu
}
if ($LASTEXITCODE -ne 0) { Fail 'torch 설치에 실패했습니다. 인터넷 연결을 확인하세요.' }

# 4) 나머지 패키지
& $vpy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Fail '패키지 설치에 실패했습니다.' }

Write-Host ''
Write-Host '설치가 끝났습니다. 이제 "실행.cmd" 를 더블클릭하세요.' -ForegroundColor Green
