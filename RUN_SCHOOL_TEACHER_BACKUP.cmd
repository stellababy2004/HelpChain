@echo off
setlocal
cd /d C:\dev\HelpChain-school-parent-communication-mvp
set SCHOOL_PILOT_MODE=true
set DATABASE_URL=
set SQLALCHEMY_DATABASE_URI=
echo SCHOOL-ONLY Neon backup. No migrations, no database writes.
echo Enter school Neon password in this LOCAL window only.
C:\dev\HelpChain\.venv\Scripts\python.exe scripts\school_teacher_neon_backup.py
echo.
echo Result code: %ERRORLEVEL%
pause
