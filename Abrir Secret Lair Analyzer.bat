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
echo   Abriendo Secret Lair Analyzer... / Opening Secret Lair Analyzer...
echo   No cierres esta ventana mientras uses la aplicacion.
echo   Do not close this window while you use the app.
echo.
%PYTHON_CMD% tools\app.py %*
if errorlevel 1 (
  echo.
  echo   No se ha podido abrir la aplicacion. / The app could not be opened.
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
echo   To use this app you need Python, a free program.
echo   1. The download page will open in your browser.
echo   2. Download and install Python.
echo   3. Tick "Add python.exe to PATH" during the installation.
echo   4. Double-click this file again.
echo.
start "" "https://www.python.org/downloads/"
pause
exit /b 1
