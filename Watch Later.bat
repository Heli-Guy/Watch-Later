@echo off
rem Double-click this file on Windows to start Watch Later.
title Watch Later
cd /d "%~dp0"
set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%USERPROFILE%\.deno\bin;%PATH%"

where yt-dlp >nul 2>nul
if errorlevel 1 (
  echo yt-dlp is missing. Install everything once by running this in Terminal:
  echo.
  echo     winget install Python.Python.3.12 yt-dlp.yt-dlp Gyan.FFmpeg DenoLand.Deno
  echo.
  echo Then close Terminal and double-click Watch Later.bat again.
  pause
  exit /b 1
)

where py >nul 2>nul
if not errorlevel 1 (
  py -3 watch_later.py %*
  goto :end
)
where python >nul 2>nul
if not errorlevel 1 (
  python watch_later.py %*
  goto :end
)
echo Python is missing. Install it by running this in Terminal:
echo.
echo     winget install Python.Python.3.12
echo.

:end
pause
