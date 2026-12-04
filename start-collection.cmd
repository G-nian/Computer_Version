@echo off
cd /d "%~dp0"
python -m vision.training.v2.serve
if errorlevel 1 pause
