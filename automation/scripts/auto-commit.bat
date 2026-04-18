@echo off
setlocal

cd /d D:\AIGameDeveloper\TheSurvivors_work

git add .

git diff --cached --quiet
if %errorlevel%==0 (
    echo No changes to commit.
    exit /b 0
)

git commit -m "auto: iteration update"

exit /b %errorlevel%