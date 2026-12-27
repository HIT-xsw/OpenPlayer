@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
echo.
echo   OpenPlayer  0.1.0
echo.
echo   1  Minecraft Java - local server and moving guide
echo   2  StereoTanks - four bots
echo   3  Training room - Python only
echo   4  Three-player cards
echo   5  Replay Minecraft - Python only
echo   6  Replay StereoTanks - Python only
echo   7  Exit
echo.
echo   Options 1 and 2 install missing game dependencies.
echo   Use Ctrl+C in this window to stop the local session.
choice /C 1234567 /N /M "Select [1-7] "
set "opt=%errorlevel%"
if "%opt%"=="7" exit /b 0
if "%opt%"=="1" python play.py minecraft --install --patrol --open --port 0
if "%opt%"=="2" python play.py tanks --install --open --stay --port 0
if "%opt%"=="3" python play.py demo --open --port 0
if "%opt%"=="4" python play.py cards --open --stay --port 0
if "%opt%"=="5" python -m openplayer replay examples/replays/minecraft --open --port 0
if "%opt%"=="6" python -m openplayer replay examples/replays/tanks --open --port 0
if errorlevel 1 pause
