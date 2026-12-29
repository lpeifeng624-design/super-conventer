@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title Universal Converter Launcher

echo ============================================================
echo   Universal Converter - Quick Launcher
echo ============================================================
echo.

if exist "dist\UniversalConverter\UniversalConverter.exe" (
    echo [OK] Launching standalone EXE...
    start "" "dist\UniversalConverter\UniversalConverter.exe"
    exit /b 0
)

if exist ".venv\Scripts\python.exe" (
    set "VENV_PY=.venv\Scripts\python.exe"
    goto :VERIFY_DEPS
)

echo [Step 1/3] Searching for Python 3 on this PC...
set "SYS_PY="

for %%C in (python python3) do (
    if not defined SYS_PY (
        %%C --version 2>nul | findstr /R "Python 3\." >nul
        if not errorlevel 1 set "SYS_PY=%%C"
    )
)

if not defined SYS_PY (
    py -3 --version 2>nul | findstr /R "Python 3\." >nul
    if not errorlevel 1 set "SYS_PY=py -3"
)

if not defined SYS_PY (
    for %%P in (
        "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
        "C:\Python313\python.exe"
        "C:\Python312\python.exe"
        "C:\Python311\python.exe"
    ) do (
        if not defined SYS_PY (
            if exist %%P set "SYS_PY=%%~P"
        )
    )
)

if not defined SYS_PY (
    echo.
    echo [ERROR] Python 3.11+ was NOT found on your Windows PC.
    echo Please install Python 3.11 or 3.12 from https://www.python.org/downloads/
    echo IMPORTANT: Check "Add python.exe to PATH" during installation.
    echo.
    pause
    exit /b 1
)

echo [OK] Found Python: !SYS_PY!
echo [Step 2/3] Creating local virtual environment (.venv)...
!SYS_PY! -m venv .venv
if errorlevel 1 (
    echo [ERROR] Failed to create .venv.
    pause
    exit /b 1
)

set "VENV_PY=.venv\Scripts\python.exe"

:VERIFY_DEPS
set "PYTHONPATH=%~dp0src"
"%VENV_PY%" -c "import PySide6, PIL, cryptography, fitz, docx, openpyxl, pptx, pyarrow, trimesh, ebooklib, fontTools" >nul 2>&1
if errorlevel 1 (
    echo [Step 3/3] Installing required packages (first run only, please wait)...
    "%VENV_PY%" -m pip install --upgrade pip --prefer-binary
    "%VENV_PY%" -m pip install --prefer-binary -r requirements.txt
    if errorlevel 1 (
        echo [INFO] Default PyPI failed or timed out, retrying via Tsinghua mirror...
        "%VENV_PY%" -m pip install --prefer-binary -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
    )
)

echo [CHECK] Running quick startup self-check...
"%VENV_PY%" "%~dp0main.py" --self-check >nul
if errorlevel 1 (
    echo.
    echo [ERROR] Startup check failed! See error details above or in startup_error.log.
    echo.
    pause
    exit /b 1
)

echo [OK] Starting Universal Converter...
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "%~dp0main.py"
) else (
    "%VENV_PY%" "%~dp0main.py"
    if errorlevel 1 pause
)
endlocal
exit /b 0
