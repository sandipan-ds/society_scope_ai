@echo off
rem Monthly dues reminder runner — invoked by Windows Task Scheduler.
rem Logs every run to data\app_state\monthly_reminders.log
cd /d "C:\Users\sandi\Desktop\ML Working Folder\society_scope_ai"
echo === %DATE% %TIME% === >> "data\app_state\monthly_reminders.log"
"C:\Python314\python.exe" scripts\send_monthly_reminders.py >> "data\app_state\monthly_reminders.log" 2>&1
