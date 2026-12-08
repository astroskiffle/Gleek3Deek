@echo off
setlocal
cd /d "%~dp0"
rem Adds the optional ray tracer (Look > Path-traced view, NVIDIA RTX) to the packaged Gleek3Deek.exe.
rem It installs Mitsuba into an "extras" folder next to the .exe, which the program looks in when it starts. Needs Python from python.org.
rem The Python used here must be the same version as the one inside the .exe (exe_python.txt, written when the .exe was built).
set "WANT="
if exist "exe_python.txt" set /p WANT=<"exe_python.txt"
set "PYC="
if defined WANT py -%WANT% -c "import sys" >nul 2>nul && set "PYC=py -%WANT%"
if not defined PYC if defined WANT call :findorg
if not defined PYC if not defined WANT call :findany
if not defined PYC goto nopy

echo Installing Mitsuba into the extras folder ^(a few minutes; about 150 MB^)...
%PYC% -m pip install --upgrade --target "extras" mitsuba
if errorlevel 1 goto fail
rem The program already contains numpy: a second copy beside it could clash, so remove it.
for /d %%N in ("extras\numpy" "extras\numpy-*" "extras\numpy.libs") do rmdir /s /q "%%N" 2>nul
echo.
echo Done. Restart Gleek3Deek, then use Look ^> Path-traced view ^(F9^).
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
