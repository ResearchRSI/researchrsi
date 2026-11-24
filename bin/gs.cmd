@echo off
rem `gs`: the older name of the LabCrew command, kept as an alias of bin\labcrew.cmd.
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
