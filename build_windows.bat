@echo off
setlocal

REM Build standalone Windows executable for local testing.
pyinstaller --onefile ^
            --name fileintel ^
            --clean ^
            --hidden-import send2trash ^
            --hidden-import rich ^
            --hidden-import fileintel.tui ^
            --paths src ^
            src\fileintel\cli.py

if errorlevel 1 (
  echo Build failed.
  exit /b 1
)

echo Build complete: dist\fileintel.exe
endlocal
