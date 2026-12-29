@echo off
rem Makes Anki cards from the words saved on the Kindle. A vocab.db file can also be dropped onto this file.
chcp 65001 >nul
title Kindle to Anki
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY if exist "%USERPROFILE%\anaconda3\python.exe" set "PY="%USERPROFILE%\anaconda3\python.exe""
if not defined PY (
    echo Python was not found. Install it from https://www.python.org/downloads/ and run this again.
    pause
    exit /b 1
)
%PY% "%~dp0kindle_to_anki.py" %*
echo.
pause
