@echo off
setlocal
cd /d "%~dp0"
rem Adds the optional USD and CAD readers to the packaged Gleek3Deek, which the .exe does not contain:
rem   usd   usd-core (imported as pxr): USD, USDA, USDC and USDZ files (about 50 MB)
rem   cad   cadquery (OpenCASCADE): STEP, IGES and BREP files (large: several hundred MB with the packages it needs)
rem Run it with no argument for both, or  install_formats_exe.bat usd  /  install_formats_exe.bat cad  for one. Each part is installed
rem and tested on its own, so one failing does not stop the other.
rem They go into an "extras" folder next to the .exe, which the program looks in when it starts (the same folder the ray tracer and
rem the MCP package use). Needs Python from python.org. The Python used here must be the same version as the one inside the .exe
rem (exe_python.txt, written when the .exe was built).
set "DO_USD=1"
set "DO_CAD=1"
if /i "%~1"=="usd" set "DO_CAD="
if /i "%~1"=="cad" set "DO_USD="
set "WANT="
if exist "exe_python.txt" set /p WANT=<"exe_python.txt"
set "PYC="
if defined WANT py -%WANT% -c "import sys" >nul 2>nul && set "PYC=py -%WANT%"
if not defined PYC if defined WANT call :findorg
if not defined PYC if not defined WANT call :findany
if not defined PYC goto nopy

set "FAILED="
if defined DO_USD call :usd
if defined DO_CAD call :cad
echo.
if defined FAILED goto somefailed
echo Done. Restart Gleek3Deek. If a part was already open, close and reopen the model.
goto end

:usd
echo Installing USD support ^(usd-core, about 50 MB^)...
%PYC% -m pip install --upgrade --target "extras" usd-core
if errorlevel 1 echo USD: the install failed ^(see above^). Nothing else was changed.
if errorlevel 1 set "FAILED=1"
if errorlevel 1 goto :eof
call :dropnumpy
call :check usd
goto :eof

:cad
echo Installing CAD support ^(cadquery and the packages it needs: several hundred MB, a few minutes^)...
%PYC% -m pip install --upgrade --target "extras" cadquery
if errorlevel 1 echo CAD: the install failed ^(see above^). Nothing else was changed.
if errorlevel 1 set "FAILED=1"
if errorlevel 1 goto :eof
call :dropnumpy
call :check cad
goto :eof

:dropnumpy
rem The program already contains numpy: a second copy beside it could clash, so remove it if anything brought one.
for /d %%N in ("extras\numpy" "extras\numpy-*" "extras\numpy.libs") do rmdir /s /q "%%N" 2>nul
goto :eof

:check
rem Check that the package loads inside the program itself (its own start-up finds the extras folder), so a problem shows here and
rem not later when a file will not open. Needs the console program.
if not exist "Gleek3Deekc.exe" echo Gleek3Deekc.exe was not found beside this script, so the check was skipped.
if not exist "Gleek3Deekc.exe" goto :eof
"Gleek3Deekc.exe" formats-check %1
if errorlevel 1 set "FAILED=1"
goto :eof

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

:somefailed
echo At least one part did not install or does not load inside the program ^(see above^). The parts that did work are kept.
echo If it keeps failing, delete the extras folder and run this again.
:end
pause
