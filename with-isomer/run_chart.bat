@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=C:\Users\18124\AppData\Local\Programs\Python\Python312\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

rem Change only these three settings when switching datasets.
set "INPUT_FILE=nubtab03.txt"
set "DATASET_NAME=NUBASE2003"
set "NUBASE_VERSION=auto"

"%PYTHON_EXE%" draw_nuclide_chart.py ^
  "%INPUT_FILE%" ^
  --dataset-name "%DATASET_NAME%" ^
  --nubase-version "%NUBASE_VERSION%" ^
  --output nubase2003_isomer_prototype.svg ^
  --csv cleaned_display_data_isomer_prototype.csv ^
  --stats chart_stats_isomer_prototype.json

if errorlevel 1 (
  echo.
  echo Chart generation failed. See README.md for command-line usage.
  pause
  exit /b 1
)

if /i not "%NUCLIDE_CHART_NO_OPEN%"=="1" start "" nubase2003_isomer_prototype.svg
endlocal
