@echo off
setlocal
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -B "%~dp0projects\estudo-de-mercado\panel\launch.py" --open
  exit /b
)
where python >nul 2>nul
if not errorlevel 1 (
  python -B "%~dp0projects\estudo-de-mercado\panel\launch.py" --open
  exit /b
)
echo Instale Python 3.10 ou superior para abrir o painel.
pause
