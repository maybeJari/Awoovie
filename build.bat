@echo off
cd /d "%~dp0"
set PY=py -3
where py >nul 2>nul || set PY=python
%PY% -m pip install --quiet -r requirements.txt || goto fail
%PY% src\build.py
if errorlevel 2 goto noinstaller
if errorlevel 1 goto fail
exit /b 0
:noinstaller
echo.
echo Awoovie.exe is ready, but the installer was not made. The reason is above.
pause
exit /b 2
:fail
echo.
echo Build failed.
pause
exit /b 1
