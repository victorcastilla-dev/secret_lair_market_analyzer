@echo off
chcp 65001 >nul
title Secret Lair Analyzer
cd /d "%~dp0"

set "PYTHON_CMD="
call :try_python py -3
if not defined PYTHON_CMD call :try_python python
if not defined PYTHON_CMD (
  for /d %%D in ("%LocalAppData%\Programs\Python\Python3*") do (
    if not defined PYTHON_CMD call :try_python "%%~fD\python.exe"
  )
)
if not defined PYTHON_CMD goto :missing_python

echo.
echo   Abriendo Secret Lair Analyzer...
echo   No cierres esta ventana mientras uses la aplicacion.
echo.
%PYTHON_CMD% tools\app.py %*
if errorlevel 1 (
  echo.
  echo   No se ha podido abrir la aplicacion.
  pause
)
exit /b

:try_python
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set PYTHON_CMD=%*
exit /b 0

:missing_python
echo.
echo   Para usar esta aplicacion necesitas instalar Python, un programa gratuito.
echo.
echo   1. Se abrira la pagina de descarga en tu navegador.
echo   2. Descarga e instala Python.
echo   3. Marca la casilla "Add python.exe to PATH" durante la instalacion.
echo   4. Vuelve a abrir este archivo con doble clic.
echo.
start "" "https://www.python.org/downloads/"
pause
exit /b 1
