@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto usepython
py -3 -m creditloom serve --open
goto done
:usepython
python -m creditloom serve --open
:done
if errorlevel 1 pause
