@echo off
setlocal
cd /d "%~dp0"

for %%F in (main.py formats.py analysis.py cli.py render_cli.py gpucheck.py memcheck.py turntable.py media_export.py comfy_client.py comfy_actions.py uvgen.py trellis_tex.py texture_ai.py ai_panel.py matcap.py gallery.py thumb_env.py procedural_pano.py library.py fileops.py compare.py viewer.py app_info.py viewer_helpers.py viewer_widgets.py viewer_hud.py viewer_shading.py viewer_compare.py viewer_split.py viewer_camera.py viewer_environment.py viewer_ao.py viewer_scene.py viewer_uv.py viewer_uvgen.py viewer_measure.py viewer_analysis.py viewer_maps.py viewer_capture.py environment.py panels.py requirements.txt) do (
    if not exist "%%F" (
        echo.
        echo Missing file: %%F
        echo Keep run.bat in the SAME folder as: main.py, formats.py, analysis.py, cli.py, render_cli.py, gpucheck.py, memcheck.py, turntable.py, media_export.py, comfy_client.py, comfy_actions.py, uvgen.py, trellis_tex.py, texture_ai.py, ai_panel.py, matcap.py, gallery.py, thumb_env.py, procedural_pano.py, library.py, fileops.py, compare.py, viewer.py, app_info.py, viewer_helpers.py, viewer_widgets.py, viewer_hud.py, viewer_shading.py, viewer_compare.py, viewer_split.py, viewer_camera.py, viewer_environment.py, viewer_ao.py, viewer_scene.py, viewer_uv.py, viewer_uvgen.py, viewer_measure.py, viewer_analysis.py, viewer_maps.py, viewer_capture.py, environment.py, panels.py, requirements.txt
        echo ^(download or clone the whole project, not just this script^)
        pause
        exit /b 1
    )
)

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
    echo Python 3.9+ was not found. Install it from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    %PY% -m venv .venv || ( echo Failed to create virtual environment. & pause & exit /b 1 )
)

call ".venv\Scripts\activate.bat"

if not exist ".venv\.gleek_installed" (
    echo Installing required packages ^(first run only, this can take a few minutes^)...
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt || ( echo Install failed. & pause & exit /b 1 )
    echo Installing optional FBX/DAE/LWO support ^(safe to fail^)...
    python -m pip install assimp-py
    echo ok> ".venv\.gleek_installed"
)

if not exist ".venv\.gleek_xatlas" (
    echo Installing optional automatic UV generation ^(xatlas, safe to fail^)...
    python -m pip install xatlas && echo ok> ".venv\.gleek_xatlas"
)

python main.py %*
if errorlevel 1 pause
