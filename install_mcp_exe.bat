@echo off
setlocal
cd /d "%~dp0"
rem Adds the optional MCP package ("mcp") to the packaged Gleek3Deek, so an AI assistant such as Claude can use "Gleek3Deekc.exe mcp".
rem It installs the package into an "extras" folder next to the .exe, which the program looks in when it starts (the same folder the
rem ray tracer uses). Needs Python from python.org. The Python used here must be the same version as the one inside the .exe
rem (exe_python.txt, written when the .exe was built).
set "WANT="
if exist "exe_python.txt" set /p WANT=<"exe_python.txt"
set "PYC="
if defined WANT py -%WANT% -c "import sys" >nul 2>nul && set "PYC=py -%WANT%"
if not defined PYC if defined WANT call :findorg
if not defined PYC if not defined WANT call :findany
if not defined PYC goto nopy

echo Installing the MCP package into the extras folder ^(a minute or two; a few tens of MB^)...
%PYC% -m pip install --upgrade --target "extras" mcp
if errorlevel 1 goto fail
rem The program already contains numpy: a second copy beside it could clash, so remove it if anything brought one.
for /d %%N in ("extras\numpy" "extras\numpy-*" "extras\numpy.libs") do rmdir /s /q "%%N" 2>nul
rem Check that the package loads inside the program itself (its own start-up finds the extras folder), so a problem shows here and
rem not later inside the assistant. Needs the console program, which the server needs anyway.
if not exist "Gleek3Deekc.exe" goto nocheck
"Gleek3Deekc.exe" mcp --check
if errorlevel 1 goto badload
goto checked
:nocheck
echo Gleek3Deekc.exe was not found beside this script, so the check was skipped. The server needs the console program: build without
echo GLEEK_NO_CONSOLE_EXE=1, or copy Gleek3Deekc.exe here.
:checked
echo.
echo Done. Point your assistant at Gleek3Deekc.exe ^(the console program, not Gleek3Deek.exe^). In the guide, see
echo "AI assistant access" for the settings entry. The folder build ^(the default of build_exe.bat^) starts faster than the single-file exe.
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

:badload
echo The package was installed but does not load inside the program ^(see above^). Check that the program was built from the latest
echo files ^(older builds cannot use all of the package's own parts^) and that the Python version is the one in exe_python.txt.
echo If it still fails, delete the extras folder and run this again.
goto end

:fail
echo Something failed ^(see above^). Nothing else was changed.
:end
pause
