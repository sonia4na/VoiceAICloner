@echo off
rem Double-click to start VoiceAICloner on Windows.
setlocal
cd /d "%~dp0"
title VoiceAICloner
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch.ps1" %*
if errorlevel 1 (
  echo.
  pause
)
