@echo off
setlocal
set "ROOT=%~dp0"
set "PY=C:\Users\Dhruv Gautam\.gemini\antigravity\scratch\freefall\.venv\Scripts\pythonw.exe"
if not exist "%PY%" set "PY=pythonw"
set "PYTHONPATH=%ROOT%"
start "" "%PY%" -m cursorflow.cli ui
