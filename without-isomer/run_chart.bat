@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=C:\Users\18124\AppData\Local\Programs\Python\Python312\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

rem Change only these three settings when switching datasets.
set "INPUT_NAME=nubtab03.txt"
set "DATASET_NAME=NUBASE2003"
set "NUBASE_VERSION=auto"

set "INPUT_FILE="
for /r "%USERPROFILE%\Desktop" %%F in (%INPUT_NAME%) do if exist "%%~fF" if not defined INPUT_FILE set "INPUT_FILE=%%~fF"
if not defined INPUT_FILE (
  echo Input file was not found under Desktop: %INPUT_NAME%
  pause
  exit /b 2
)

"%PYTHON_EXE%" draw_nuclide_chart.py ^
  "%INPUT_FILE%" ^
  --dataset-name "%DATASET_NAME%" ^
  --nubase-version "%NUBASE_VERSION%" ^
  --output nubase2003_continuous_chart.svg ^
  --csv cleaned_display_data.csv ^
  --stats chart_stats.json

if errorlevel 1 (
  echo.
  echo Chart generation failed. See README.md for command-line usage.
  pause
  exit /b 1
)

if /i not "%NUCLIDE_CHART_NO_OPEN%"=="1" start "" nubase2003_continuous_chart.svg
endlocal
