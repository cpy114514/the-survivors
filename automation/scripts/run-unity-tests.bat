@echo off
setlocal

set UNITY_EXE=D:\unityeditor\6000.3.13f1\Editor\Unity.exe
set PROJECT_PATH=D:\AIGameDeveloper\TheSurvivors_work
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

REM === 判断测试结果 ===
set TEST_RESULT=FAILED

findstr /C:"result=\"Passed\"" "%REPORT_DIR%\editmode-results.xml" >nul
if %errorlevel%==0 (
    set TEST_RESULT=PASSED
    set EDIT_EXIT=0
)

echo EditMode exit: %EDIT_EXIT% > "%REPORT_DIR%\latest-test-summary.txt"
echo Test result: %TEST_RESULT% >> "%REPORT_DIR%\latest-test-summary.txt"

exit /b %EDIT_EXIT%
