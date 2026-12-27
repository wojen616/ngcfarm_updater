@echo off
rem Windows launcher: finds Python 3.9+ or offers to install it, then runs the updater.
setlocal
title NgcFarm - aktualizacja addonow
call :find
if defined PY goto run

echo Do dzialania potrzebny jest Python 3 (darmowy, z python.org).
where winget >nul 2>nul
if errorlevel 1 goto manual
set "ANSWER="
set /p "ANSWER=Zainstalowac go teraz przez winget? [t/N]: "
if /i not "%ANSWER%"=="t" goto manual
winget install --id Python.Python.3.13 --exact --scope user
call :find
if defined PY goto run

:manual
echo Zainstaluj Python 3 z https://www.python.org/downloads/ i uruchom ten plik ponownie.
pause
exit /b 1

:run
rem One line on purpose: the updater may replace this file while it runs.
%PY% "%~dp0ngcfarm_update.py" --pause %* & exit /b

:find
rem Each candidate is really started: the "python" stub of Microsoft Store fails here.
set "PY="
call :try py -3
call :try python
call :try python3
for %%V in (315 314 313 312 311 310 39) do call :try "%LocalAppData%\Programs\Python\Python%%V\python.exe"
exit /b 0

:try
if defined PY exit /b 0
%* -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul
if not errorlevel 1 set PY=%*
exit /b 0
