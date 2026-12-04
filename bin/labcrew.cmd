@echo off
rem `labcrew`: an older name of the command, kept as an alias of bin\researchrsi.cmd.
setlocal
set "_gsroot=%~dp0.."
if defined PYTHONPATH goto addpath
set "PYTHONPATH=%_gsroot%"
goto run
:addpath
set "PYTHONPATH=%_gsroot%;%PYTHONPATH%"
:run
where py >nul 2>nul
if errorlevel 1 goto python
py -3 -m gs.cli %*
exit /b %errorlevel%
:python
python -m gs.cli %*
exit /b %errorlevel%
