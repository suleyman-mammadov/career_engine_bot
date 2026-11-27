@echo off
setlocal enabledelayedexpansion

echo ============================================================
echo   Starting Google Chrome with Remote Debugging (CDP :9222)
echo   Profile Directory: C:\ChromeDebugProfile
echo ============================================================

set "CHROME_EXE="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
    set "CHROME_EXE=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
) else if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" (
    set "CHROME_EXE=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
) else if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" (
    set "CHROME_EXE=%LocalAppData%\Google\Chrome\Application\chrome.exe"
)

if "%CHROME_EXE%"=="" (
    echo [ERROR] Could not locate chrome.exe automatically.
    echo Please edit this script with your chrome.exe path.
    pause
    exit /b 1
)

if not exist "C:\ChromeDebugProfile" (
    mkdir "C:\ChromeDebugProfile"
)

echo Launching: "%CHROME_EXE%"
start "" "%CHROME_EXE%" --remote-debugging-port=9222 --user-data-dir="C:\ChromeDebugProfile" --no-first-run --no-default-browser-check https://www.linkedin.com/feed/

echo.
echo Chrome started! Log into LinkedIn in this window if not already signed in,
echo then run: python outreach_worker.py
endlocal
