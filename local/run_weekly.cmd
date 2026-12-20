@echo off
rem Weekly Playright clip batch, started by Windows Task Scheduler (task "Playright weekly clips").
rem ffmpeg lives in the WinGet links folder, which is not on the system PATH on this PC.
set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%PATH%"
set PYTHONUTF8=1
cd /d "%~dp0.."
echo ===== %DATE% %TIME% ===== >> "%LOCALAPPDATA%\playright_fetch.log"
rem get the latest channel list first: the weekly trend scout on GitHub adds newly trending official channels
rem --rebase, not --ff-only: unpushed local commits made --ff-only fail and the PC kept an old list (Dec 2026)
git pull -q --rebase --autostash >> "%LOCALAPPDATA%\playright_fetch.log" 2>&1
rem 28 = 7 days at 4 a day: a week with the PC off still posts (owner 2026-12-21; runs daily, hidden)
python -u local\fetch_clips.py --top-up 28 >> "%LOCALAPPDATA%\playright_fetch.log" 2>&1
echo exit code %ERRORLEVEL% >> "%LOCALAPPDATA%\playright_fetch.log"
