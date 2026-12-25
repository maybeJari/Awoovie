@echo off
cd /d "%~dp0"
set PY=py -3
where py >nul 2>nul || set PY=python
%PY% -m pip install --quiet -r requirements.txt || goto fail
%PY% src\build.py || goto fail
pause
exit /b
:fail
echo.
echo Build failed.
pause
