@echo off
title PSX Portfolio
cd /d "%~dp0"
set PY="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist %PY% set PY=python
%PY% -c "import pypdf" 2>nul || %PY% -m pip install -r requirements.txt
%PY% app.py
pause
