@echo off
rem Builds the Windows app and the zip to send:  packaging\release\MJ Publications Scraper.zip
rem Needs the project's .venv with requirements.txt and pyinstaller installed.
setlocal
cd /d "%~dp0.."
set "PY=.venv\Scripts\python.exe"
set "NAME=MJ Publications Scraper"
set "DIST=packaging\dist\%NAME%"

"%PY%" packaging\make_icon.py packaging\app.ico || exit /b 1
"%PY%" -m PyInstaller --noconfirm --clean --distpath packaging\dist --workpath packaging\build "packaging\%NAME%.spec" || exit /b 1

if exist "packaging\client_guide\How to use %NAME%.pdf" copy /y "packaging\client_guide\How to use %NAME%.pdf" "%DIST%\" >nul

"%PY%" packaging\make_zip.py "%DIST%" "packaging\release\%NAME%.zip" || exit /b 1
