@echo off
setlocal
cd /d "%~dp0"

for %%F in (main.py extras_path.py mitsuba_probe.py mitsuba_worker.py install_raytracing_exe.bat install_mcp_exe.bat install_formats_exe.bat install_visual_search_exe.bat formats_check.py mcp_server.py scene_nodes.py mcp_core.py mcp_insight.py mcp_notes.py mcp_tidy.py mcp_assets.py mcp_batch.py mcp_library_write.py part_select.py asset_checks.py ground_material.py cad_materials.py panels_animation.py formats.py analysis.py analysis_model.py analysis_audit.py analysis_uv.py analysis_maps.py analysis_tasks.py cli.py render_cli.py gpucheck.py memcheck.py turntable.py media_export.py comfy_client.py comfy_actions.py uvgen.py trellis_tex.py texture_ai.py ai_panel.py matcap.py gallery.py filetypes.py preview.py gallery_details.py fileinfo.py thumb_env.py procedural_pano.py library.py fileops.py folderops.py main_widgets.py main_panes.py main_docks.py main_files.py main_folders.py main_library.py main_nav.py main_viewer.py compare.py viewer.py app_info.py viewer_helpers.py viewer_widgets.py viewer_hud.py viewer_shading.py viewer_compare.py viewer_split.py viewer_camera.py viewer_environment.py viewer_ao.py viewer_scene.py viewer_uv.py viewer_uvgen.py viewer_measure.py viewer_analysis.py viewer_maps.py viewer_capture.py viewer_bloom.py viewer_aa.py viewer_perf.py viewer_explode.py viewer_sharp.py turn.py partinfo.py vrml_parser.py usd_reader.py gpu_pref.py bloom.py environment.py panels.py panels_scene.py panels_dialogs.py panels_materials.py visual_index.py visual_index_cli.py mcp_visual.py release_zip.py requirements.txt requirements-build.txt gleek3deek.spec) do (
    if not exist "%%F" (
        echo.
        echo Missing file: %%F
        echo Keep build_exe.bat in the SAME folder as: main.py, formats.py, analysis.py, analysis_model.py, analysis_audit.py, analysis_uv.py, analysis_maps.py, analysis_tasks.py, cli.py, render_cli.py, gpucheck.py, memcheck.py, turntable.py, media_export.py, comfy_client.py, comfy_actions.py, uvgen.py, trellis_tex.py, texture_ai.py, ai_panel.py, matcap.py, gallery.py, filetypes.py, preview.py, gallery_details.py, fileinfo.py, thumb_env.py, procedural_pano.py, library.py, fileops.py, folderops.py, main_widgets.py, main_panes.py, main_docks.py, main_files.py, main_folders.py, main_library.py, main_nav.py, main_viewer.py, compare.py, viewer.py, app_info.py, viewer_helpers.py, viewer_widgets.py, viewer_hud.py, viewer_shading.py, viewer_compare.py, viewer_split.py, viewer_camera.py, viewer_environment.py, viewer_ao.py, viewer_scene.py, viewer_uv.py, viewer_uvgen.py, viewer_measure.py, viewer_analysis.py, viewer_maps.py, viewer_capture.py, viewer_bloom.py, viewer_aa.py, viewer_perf.py, viewer_explode.py, viewer_sharp.py, turn.py, partinfo.py, vrml_parser.py, usd_reader.py, gpu_pref.py, bloom.py, environment.py, panels.py, panels_scene.py, panels_dialogs.py, panels_materials.py, visual_index.py, visual_index_cli.py, mcp_visual.py, release_zip.py, requirements.txt, requirements-build.txt, gleek3deek.spec
        echo ^(download or clone the whole project, not just this script^)
        pause
        exit /b 1
    )
)

rem Windows will not let a build replace a program that is running. Claude Desktop keeps dist\Gleek3Deekc.exe running as the MCP server,
rem so stop here with a clear message, not with "Access is denied" at the end of a long build. Only copies inside dist\ count.
where powershell >nul 2>nul || goto :lockcheck_done
powershell -NoProfile -Command "$d = Resolve-Path 'dist' -ErrorAction SilentlyContinue; if (-not $d) { exit 0 }; $p = @(Get-Process -Name Gleek3Deek,Gleek3Deekc -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($d.Path, [StringComparison]::OrdinalIgnoreCase) }); if ($p.Count -eq 0) { exit 0 }; $p | ForEach-Object { Write-Host ('  running: ' + $_.Path + ' - process ' + $_.Id) }; exit 3"
if %errorlevel%==3 goto :lockcheck_running
goto :lockcheck_done
:lockcheck_running
echo.
echo The program in the dist folder is running, so Windows will not let the build replace it.
echo Close it first. If Claude Desktop uses it as an MCP server, quit Claude completely, also from the system tray,
echo and end any Gleek3Deek or Gleek3Deekc process left in Task Manager. Then run this again.
pause
exit /b 1
:lockcheck_done

rem Usage:  build_exe.bat          -> dist\Gleek3Deek\     (a folder: starts at once; the default)
rem         build_exe.bat onefile  -> dist\Gleek3Deek.exe  (one file: unpacks itself on every start, about 3 seconds)
set "GLEEK_ONEDIR=1"
if /i "%1"=="onefile" set "GLEEK_ONEDIR="

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
    echo Python 3.10-3.13 was not found. Install it from https://www.python.org/downloads/
    pause
    exit /b 1
)

rem A build environment made from a Python that has since been uninstalled (the Microsoft Store one, say) cannot start: remake it.
if exist ".venv-build\Scripts\python.exe" (
    ".venv-build\Scripts\python.exe" -c "import sys" >nul 2>nul
    if errorlevel 1 (
        echo The build environment points to a Python that is no longer installed: making it again...
        rmdir /s /q ".venv-build"
    )
)
rem Never build on the Microsoft Store copy of Python (it ignores the graphics-card setting): use python.org's when it is installed.
set "PORG="
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PORG=%%D\python.exe"
if defined PORG set PY="%PORG%"

if not exist ".venv-build\Scripts\python.exe" (
    echo Creating build environment...
    %PY% -m venv .venv-build || goto :fail
)
call ".venv-build\Scripts\activate.bat"

python -m pip install --upgrade pip || goto :fail
python -m pip install -r requirements.txt -r requirements-build.txt || goto :fail
echo Installing optional FBX/DAE/LWO support ^(safe to fail^)...
python -m pip install assimp-py
echo Installing optional Draco / Meshopt GLB support ^(safe to fail^)...
python -m pip install DracoPy
python -m pip install meshoptimizer
echo Installing optional automatic UV generation ^(xatlas, safe to fail^)...
python -m pip install xatlas
python -c "import importlib.util as u; print('Bundled in the exe:', [n for n in ('assimp_py','DracoPy','meshoptimizer','xatlas') if u.find_spec(n)])"

rem Keep what the program saved next to a previously built exe: the library (tags, ratings), its backups, the visual-search index and
rem the notes of models in read-only folders. It is copied aside here and put back below. If it cannot be copied, nothing is deleted.
call :keep_data "dist" ".dist_keep"
if errorlevel 1 goto :keepfail
call :keep_data "dist\Gleek3Deek" ".dist_keep_onedir"
if errorlevel 1 goto :keepfail
rem Keep the ray tracer add-on (the extras folder made by install_raytracing_exe.bat) across rebuilds: it is moved aside here and back below.
if exist "dist\extras" if exist ".extras_keep" rmdir /s /q ".extras_keep"
if exist "dist\extras" move "dist\extras" ".extras_keep" >nul
if exist ".extras_keep" if exist "dist\exe_python.txt" copy /y "dist\exe_python.txt" ".extras_keep\.python" >nul
if exist "dist\Gleek3Deek\extras" if exist ".extras_keep_onedir" rmdir /s /q ".extras_keep_onedir"
if exist "dist\Gleek3Deek\extras" move "dist\Gleek3Deek\extras" ".extras_keep_onedir" >nul
if exist ".extras_keep_onedir" if exist "dist\Gleek3Deek\exe_python.txt" copy /y "dist\Gleek3Deek\exe_python.txt" ".extras_keep_onedir\.python" >nul
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

python -m PyInstaller --noconfirm --clean gleek3deek.spec || goto :fail
rem The ray tracer and the MCP package are optional add-ons for the .exe: ship their installers and the Python version they must match.
set "OUTD=dist"
if defined GLEEK_ONEDIR set "OUTD=dist\Gleek3Deek"
if exist "%OUTD%" (
    copy /y install_raytracing_exe.bat "%OUTD%\install_raytracing_exe.bat" >nul
    copy /y install_mcp_exe.bat "%OUTD%\install_mcp_exe.bat" >nul
    copy /y install_formats_exe.bat "%OUTD%\install_formats_exe.bat" >nul
    copy /y install_visual_search_exe.bat "%OUTD%\install_visual_search_exe.bat" >nul
    python -c "import sys;print('%%d.%%d' %% sys.version_info[:2])" > "%OUTD%\exe_python.txt"
)
rem Write down what this build consists of, before your own data goes back beside it: the release zip below holds these files and no others.
set "ZIPLIST="
if not defined GLEEK_ONEDIR goto :list_done
python release_zip.py list "dist\Gleek3Deek" "build\release_files.txt"
if not errorlevel 1 set "ZIPLIST=1"
:list_done

set "DATAFAIL="
call :restore_data ".dist_keep" "dist"
if errorlevel 1 set "DATAFAIL=1"
call :restore_data ".dist_keep_onedir" "dist\Gleek3Deek"
if errorlevel 1 set "DATAFAIL=1"

set "KEEPD=.extras_keep"
if defined GLEEK_ONEDIR set "KEEPD=.extras_keep_onedir"
if not exist "%KEEPD%" goto :extras_done
set "OLDPY="
if exist "%KEEPD%\.python" set /p OLDPY=<"%KEEPD%\.python"
set "NEWPY="
if exist "%OUTD%\exe_python.txt" set /p NEWPY=<"%OUTD%\exe_python.txt"
if defined OLDPY if not "%OLDPY%"=="%NEWPY%" goto :extras_changed
if exist "%KEEPD%\.python" del "%KEEPD%\.python"
move "%KEEPD%" "%OUTD%\extras" >nul
echo Kept the add-ons ^(extras folder: ray tracer, MCP, USD, CAD^).
goto :extras_done
:extras_changed
echo The build Python changed ^(%OLDPY% to %NEWPY%^), so the old add-ons do not fit: run install_raytracing_exe.bat, install_mcp_exe.bat, install_formats_exe.bat and install_visual_search_exe.bat again.
rmdir /s /q "%KEEPD%"
:extras_done
if defined DATAFAIL goto :restorefail
if not defined GLEEK_ONEDIR goto :zip_done
if not defined ZIPLIST goto :zip_failed
echo Making the release zip ^(the program only, without your library, index, notes and add-ons^)...
python release_zip.py zip "dist\Gleek3Deek" "build\release_files.txt" "dist\Gleek3Deek.zip"
if not errorlevel 1 goto :zip_done
:zip_failed
echo The release zip could not be made. The program itself is fine. Do not zip dist\Gleek3Deek by hand: it holds your library.
:zip_done
echo.
if defined GLEEK_ONEDIR ( echo Done: dist\Gleek3Deek\Gleek3Deek.exe ) else ( echo Done: dist\Gleek3Deek.exe )
if "%GLEEK_NO_CONSOLE_EXE%"=="1" goto :noconsole
echo For the command line use Gleek3Deekc.exe ^(same folder^): it waits in the terminal and can be redirected.
:noconsole
pause
exit /b 0

:fail
echo.
echo Build failed. Scroll up for the first error message.
if exist ".dist_keep_onedir" echo Your library, index and notes are safe in .dist_keep_onedir: the next successful build puts them back.
if exist ".dist_keep" echo Your library, index and notes are safe in .dist_keep: the next successful build puts them back.
pause
exit /b 1

:keepfail
echo.
echo Your library, visual-search index or notes in the dist folder could not be copied aside, so the build stopped before deleting anything.
echo Close every program that may be using them, check there is free disk space, then run this again.
pause
exit /b 1

:restorefail
echo.
echo The program was built, but your library, visual-search index or notes could not all be put back into dist.
echo They are safe in .dist_keep or .dist_keep_onedir, in the folder this script is in. Copy the contents of .dist_keep into dist, and the
echo contents of .dist_keep_onedir into dist\Gleek3Deek, before you use the program.
pause
exit /b 1

rem :keep_data FROM TO    copies the program's own data (never the program) out of a dist folder. xcopy: 1 = nothing to copy, 2 and above = failed.
:keep_data
set "HAVE="
if exist "%~1\gleek3deek-library.json*" set "HAVE=1"
for %%D in (notes library-backups) do if exist "%~1\%%D\" set "HAVE=1"
if not defined HAVE exit /b 0
if not exist "%~2" mkdir "%~2"
if not exist "%~2\." exit /b 1
if not exist "%~1\gleek3deek-library.json*" goto :keep_folders
xcopy "%~1\gleek3deek-library.json*" "%~2" /H /K /R /Y /I /Q >nul
if errorlevel 1 exit /b 1
:keep_folders
if exist "%~1\notes\" xcopy "%~1\notes" "%~2\notes" /E /H /K /R /Y /I /Q >nul
if exist "%~1\notes\" if errorlevel 2 exit /b 1
if exist "%~1\library-backups\" xcopy "%~1\library-backups" "%~2\library-backups" /E /H /K /R /Y /I /Q >nul
if exist "%~1\library-backups\" if errorlevel 2 exit /b 1
exit /b 0

rem :restore_data FROM TO    puts it back. The copy is never deleted: once everything is back it becomes FROM_last, until the next build replaces it.
rem Without a TO folder (the other kind of build) the copy waits for the next build.
:restore_data
if not exist "%~1\" exit /b 0
if not exist "%~2\" exit /b 0
xcopy "%~1" "%~2" /E /H /K /R /Y /I /Q >nul
if errorlevel 1 exit /b 1
for %%D in (notes library-backups) do if exist "%~1\%%D\" if not exist "%~2\%%D\" exit /b 1
for %%F in ("%~1\*") do if not exist "%~2\%%~nxF" exit /b 1
if exist "%~1_last" rmdir /s /q "%~1_last"
move "%~1" "%~1_last" >nul
exit /b 0
