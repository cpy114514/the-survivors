@echo off
setlocal

set UNITY_EXE=D:\unityeditor\6000.3.13f1\Editor\Unity.exe
set PROJECT_PATH=D:\AIGameDeveloper\TheSurvivors
set REPORT_DIR=%PROJECT_PATH%\reports

if not exist "%REPORT_DIR%" mkdir "%REPORT_DIR%"

start "" /WAIT "%UNITY_EXE%" ^
  -batchmode ^
  -accept-apiupdate ^
  -stackTraceLogType Full ^
  -projectPath "%PROJECT_PATH%" ^
  -runTests ^
  -testPlatform EditMode ^
  -testResults "%REPORT_DIR%\editmode-results.xml" ^
  -logFile "%REPORT_DIR%\editmode.log"

set EDIT_EXIT=%ERRORLEVEL%

echo EditMode exit: %EDIT_EXIT% > "%REPORT_DIR%\latest-test-summary.txt"

exit /b %EDIT_EXIT%
