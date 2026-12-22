@echo off
rem Double-click on Windows: opens the planner menu. Needs the one-time setup (uv sync).
cd /d "%~dp0.."
where uv >nul 2>nul || (echo This computer is not set up yet. Ask your MFA contact for the one-time setup. & pause & exit /b 1)
uv run python -m mfa.cli planner
pause
