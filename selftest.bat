@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
    echo Usage: selftest.bat model_or_folder [more models or folders] [--regenerate]
    echo Example: selftest.bat "D:\Documents\Blender\Church_ClaudeAI.glb"
    echo It runs Generate UVs and Bake on the models, takes screenshots and writes selftest_out\selftest_report_*.txt
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first so the environment is set up.
    pause
    exit /b 1
)
call ".venv\Scripts\activate.bat"
python main.py selftest %* --out selftest_out
echo.
echo Report: %~dp0selftest_out\selftest_report_*.txt
pause
