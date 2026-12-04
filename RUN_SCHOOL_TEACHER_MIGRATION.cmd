@echo off
setlocal
cd /d C:\dev\HelpChain-school-parent-communication-mvp
set SCHOOL_PILOT_MODE=true
set SCHOOL_TEACHER_MIGRATION_CONFIRM=school-teachers-only
set DATABASE_URL=
set SQLALCHEMY_DATABASE_URI=
echo SCHOOL-ONLY teacher migration. Requires verified backup first.
echo Expected revision: 20261202_1300; target: 20261203_1100.
echo Enter school Neon password in this LOCAL window only.
C:\dev\HelpChain\.venv\Scripts\python.exe scripts\school_teacher_neon_migrate.py
echo.
echo Result code: %ERRORLEVEL%
pause
