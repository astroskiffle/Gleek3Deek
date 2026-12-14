@echo off
setlocal
cd /d "%~dp0"
rem Adds local visual search (find a model by what it looks like: "mossy rock", "red toy bicycle") to Gleek3Deek's
rem Python environment: `main.py visual-index`, and the MCP tools gleek_visual_index_build / gleek_visual_search.
rem CPU only, no graphics card needed. A few hundred MB to download.
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first, so the Gleek3Deek environment folder .venv exists.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install --index-url https://download.pytorch.org/whl/cpu torch
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install open-clip-torch
if errorlevel 1 goto fail
echo.
echo Done. Restart Gleek3Deek, then run: python main.py visual-index YOUR_MODELS_FOLDER
goto end
:fail
echo Something failed ^(see above^). Nothing else was changed.
:end
pause
