@echo off
setlocal
cd /d "%~dp0"
rem Throwaway ray-tracing test. Uses its own folder (.venv-rt) so the app's environment is not touched.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY ( echo Python 3 not found & pause & exit /b 1 )
if not exist ".venv-rt\Scripts\python.exe" (
    echo Creating the test environment...
    %PY% -m venv .venv-rt || ( echo Failed & pause & exit /b 1 )
    ".venv-rt\Scripts\python.exe" -m pip install --upgrade pip
    ".venv-rt\Scripts\python.exe" -m pip install mitsuba trimesh numpy pillow || ( echo Install failed & pause & exit /b 1 )
)
".venv-rt\Scripts\python.exe" rt_proto.py %*
echo.
echo Finished. Results are in rt_proto_out\results.txt
pause
