@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy_cf.ps1" %*
pause
