@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" tools\test_copilot_key.py %*
pause
