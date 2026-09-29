@echo off
setlocal
cd /d "%~dp0"
if /i "%~1"=="new" (
  "C:\anaconda\python.exe" build.py %*
  goto :eof
)
"C:\anaconda\python.exe" build.py || goto :fail
call npx --yes wrangler deploy || goto :fail
echo.
echo Published.
pause
goto :eof
:fail
echo.
echo FAILED - see the messages above.
pause
