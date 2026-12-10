@echo off
setlocal
rem This file lives in the tools folder; go up to the project folder, where .venv and the modules are.
cd /d "%~dp0.."
rem Probe for the path-traced sky: how does the ray tracer report what is model and what is sky?
rem Writes diag_ptalpha_out.txt (results) and diag_ptalpha_log.txt (everything the script printed, errors included), both in the tools folder.
echo started %date% %time% > tools\diag_ptalpha_started.txt
if not exist ".venv\Scripts\python.exe" goto novenv
".venv\Scripts\python.exe" tools\diag_ptalpha.py > tools\diag_ptalpha_log.txt 2>&1
type tools\diag_ptalpha_log.txt
echo.
echo Finished. Results are in diag_ptalpha_out.txt
pause
exit /b 0
:novenv
echo The Gleek3Deek environment folder .venv was not found in the Gleek3Deek folder (the one above tools). > tools\diag_ptalpha_log.txt
echo The Gleek3Deek environment folder .venv was not found in the Gleek3Deek folder (the one above tools).
pause
exit /b 1
