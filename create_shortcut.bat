@echo off
setlocal
cd /d "%~dp0"
title Universal Converter - Create Desktop Shortcut

echo ============================================================
echo   Creating Desktop and Start Menu Shortcuts
echo ============================================================
echo.

(
echo Set fso = CreateObject^("Scripting.FileSystemObject"^)
echo Set wsh = CreateObject^("WScript.Shell"^)
echo root = fso.GetParentFolderName^(WScript.ScriptFullName^)
echo wsh.CurrentDirectory = root
echo If fso.FileExists^(root ^& "\dist\UniversalConverter\UniversalConverter.exe"^) Then
echo     wsh.Run Chr^(34^) ^& root ^& "\dist\UniversalConverter\UniversalConverter.exe" ^& Chr^(34^), 1, False
echo ElseIf fso.FileExists^(root ^& "\.venv\Scripts\pythonw.exe"^) Then
echo     wsh.Environment^("Process"^)^("PYTHONPATH"^) = root ^& "\src"
echo     wsh.Run Chr^(34^) ^& root ^& "\.venv\Scripts\pythonw.exe" ^& Chr^(34^) ^& " " ^& Chr^(34^) ^& root ^& "\main.py" ^& Chr^(34^), 0, False
echo Else
echo     wsh.Run Chr^(34^) ^& root ^& "\start.bat" ^& Chr^(34^), 1, False
echo End If
) > "%~dp0launch_silent.vbs"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$root=(Get-Location).Path; $ico=Join-Path $root 'build\assets\app_icon.ico'; $vbs=Join-Path $root 'launch_silent.vbs'; $wsh=New-Object -ComObject WScript.Shell; $desktop=[Environment]::GetFolderPath('Desktop'); $programs=[Environment]::GetFolderPath('Programs'); foreach($p in @((Join-Path $desktop 'Universal Converter.lnk'),(Join-Path $programs 'Universal Converter.lnk'))){ $sc=$wsh.CreateShortcut($p); $sc.TargetPath='wscript.exe'; $sc.Arguments='"'+$vbs+'"'; $sc.WorkingDirectory=$root; $sc.Description='Universal Converter'; if(Test-Path $ico){$sc.IconLocation=$ico}; $sc.Save() }"

if errorlevel 1 (
    echo.
    echo [ERROR] Failed to create shortcuts. Try right-click -^> Run as administrator.
    pause
    exit /b 1
)

echo.
echo [DONE] Shortcuts created successfully:
echo   1. Desktop: Universal Converter
echo   2. Start Menu: Universal Converter
echo.
echo Tip: Double-click start.bat once first to finish environment setup,
echo      then use the Desktop icon for instant silent launch!
echo.
pause
endlocal
