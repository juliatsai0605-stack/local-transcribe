@echo off
rem Launch the recording-to-transcript tool GUI (local only).
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app.py" %*
