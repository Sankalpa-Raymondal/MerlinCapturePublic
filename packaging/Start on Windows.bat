@echo off
title Merlin Capture
cd /d "%~dp0"
if not exist "windows\python.exe" goto notunzipped
if not exist "app\merlin_capture\__main__.py" goto notunzipped
set "PYTHONPATH="
set "PYTHONHOME="
echo Starting Merlin Capture. The first start can take a minute...
"windows\python.exe" -m merlin_capture %*
if errorlevel 1 goto failed
exit /b 0

:notunzipped
echo.
echo   Some files are missing. This usually means the zip was not unzipped first.
echo   Close this window, right-click the zip file, choose "Extract All...",
echo   then open "Start on Windows" in the new folder.
echo.
pause
exit /b 1

:failed
echo.
echo   Merlin Capture stopped because of a problem. See "Troubleshooting" in SETUP.html.
echo   Details are in %APPDATA%\MerlinCapture\log.txt
echo.
pause
exit /b 1
