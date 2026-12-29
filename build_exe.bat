@echo off
setlocal
cd /d "%~dp0"
title Universal Converter - Build Windows EXE Installer

echo ============================================================
echo   Building Windows Standalone EXE and Setup Installer
echo ============================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build\build_windows.ps1"
if errorlevel 1 (
    echo.
    echo [ERROR] Build failed. Make sure Python 3.11+ is in PATH.
    echo For Setup.exe installer, install Inno Setup 6 from https://jrsoftware.org/isdl.php
    echo.
    pause
    exit /b 1
)

echo.
echo [DONE] Output files are in dist\ and release\ folders.
echo.
pause
endlocal
