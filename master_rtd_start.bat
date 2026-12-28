@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "MASTER_PYTHON=%~dp0.venv32\Scripts\python.exe"
if exist "%MASTER_PYTHON%" goto launch
set "MASTER_PYTHON="
rem Reuse the existing desk monitor runtime if there is a single sibling install.
for /d %%D in ("..\*") do if exist "%%~fD\ktb_rtd_monitor\.venv32\Scripts\python.exe" (
    if defined MASTER_PYTHON goto ambiguous_python
    set "MASTER_PYTHON=%%~fD\ktb_rtd_monitor\.venv32\Scripts\python.exe"
)
if not defined MASTER_PYTHON goto missing_python
:launch
if /i "%~1"=="/foreign" goto foreign
set "MASTER_EXCEL_MODE="
if /i "%~1"=="/isolated" set "MASTER_EXCEL_MODE=--isolated-excel"
if /i "%~1"=="/desk" set "MASTER_EXCEL_MODE=--isolated-excel --background-excel"
echo Python: "%MASTER_PYTHON%"
"%MASTER_PYTHON%" -m curve_lab.master_dashboard --field-validation --auto-start %MASTER_EXCEL_MODE% --log-dir "data\p0_monitor"
if errorlevel 1 goto fail
exit /b 0
:foreign
set "FLOW_MODE="
if /i "%~2"=="/spread" set "FLOW_MODE=--spread"
"%MASTER_PYTHON%" -m curve_lab.foreign_dashboard %FLOW_MODE% --log-dir "data\p0_monitor"
if errorlevel 1 goto fail
exit /b 0
:ambiguous_python
echo More than one sibling KTB monitor runtime was found. Set up a project-local .venv32.
pause
exit /b 1
:missing_python
echo Python environment not found in this project or in the sibling KTB monitor.
pause
exit /b 1
:fail
echo Failed to start the P0 dashboard. See the error above.
pause
exit /b 1
