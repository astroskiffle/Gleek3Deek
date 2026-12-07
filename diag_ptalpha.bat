@echo off
setlocal
cd /d "%~dp0"
rem Probe for the path-traced sky: how does the ray tracer report what is model and what is sky?
rem Writes diag_ptalpha_out.txt (results) and diag_ptalpha_log.txt (everything the script printed, errors included).
echo started %date% %time% > diag_ptalpha_started.txt
if not exist ".venv\Scripts\python.exe" goto novenv
".venv\Scripts\python.exe" diag_ptalpha.py > diag_ptalpha_log.txt 2>&1
type diag_ptalpha_log.txt
echo.
echo Finished. Results are in diag_ptalpha_out.txt
pause
exit /b 0
:novenv
echo The Gleek3Deek environment folder .venv was not found next to this file. > diag_ptalpha_log.txt
echo The Gleek3Deek environment folder .venv was not found next to this file.
pause
exit /b 1
