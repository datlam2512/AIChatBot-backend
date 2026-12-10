@echo off
rem Chay backend o che do dev (tu reload khi sua code)
"%~dp0.venv\Scripts\python.exe" -m uvicorn app.main:app --reload --port 8000
