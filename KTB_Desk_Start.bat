@echo off
set "VALIDATION_XLSX=%~dp0outputs\ktb-master-p0\국채선물 호가창_확장_20261228_현장검증.xlsx"
if exist "%VALIDATION_XLSX%" start "KTB 현장검증 Excel" "%VALIDATION_XLSX%"
call "%~dp0master_rtd_start.bat" /desk
