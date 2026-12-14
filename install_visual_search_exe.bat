@echo off
setlocal
cd /d "%~dp0"
rem Adds local visual search (find a model by what it looks like: "mossy rock", "red toy bicycle") to the packaged
rem Gleek3Deek: main.py visual-index, and the MCP tools gleek_visual_index_build / gleek_visual_search.
rem It installs torch (CPU only, no graphics card needed) and open-clip-torch into an "extras" folder next to the .exe,
rem which the program looks in when it starts (the same folder the ray tracer and the MCP package use). Needs Python
rem from python.org. The Python used here must be the same version as the one inside the .exe (exe_python.txt, written
rem when the .exe was built). A few hundred MB to download.
set "WANT="
if exist "exe_python.txt" set /p WANT=<"exe_python.txt"
set "PYC="
if defined WANT py -%WANT% -c "import sys" >nul 2>nul && set "PYC=py -%WANT%"
if not defined PYC if defined WANT call :findorg
if not defined PYC if not defined WANT call :findany
if not defined PYC goto nopy

echo Installing torch and open-clip-torch into the extras folder ^(several minutes; a few hundred MB^)...
%PYC% -m pip install --index-url https://download.pytorch.org/whl/cpu --target "extras" torch
if errorlevel 1 goto fail
%PYC% -m pip install --target "extras" open-clip-torch
if errorlevel 1 goto fail
rem The program already contains numpy: a second copy beside it could clash, so remove it.
for /d %%N in ("extras\numpy" "extras\numpy-*" "extras\numpy.libs") do rmdir /s /q "%%N" 2>nul
echo.
echo Done. Restart Gleek3Deek, then run: Gleek3Deekc.exe visual-index YOUR_MODELS_FOLDER
goto end

:findorg
set "WANTN=%WANT:.=%"
if exist "%LOCALAPPDATA%\Programs\Python\Python%WANTN%\python.exe" set PYC="%LOCALAPPDATA%\Programs\Python\Python%WANTN%\python.exe"
goto :eof

:findany
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set PYC="%%D\python.exe"
goto :eof

:nopy
if defined WANT ( echo Python %WANT% from https://www.python.org/downloads/ is needed: it must be the same version as inside Gleek3Deek.exe. ) else ( echo Python from https://www.python.org/downloads/ is needed. )
goto end

:fail
echo Something failed ^(see above^). Nothing else was changed.
:end
pause
