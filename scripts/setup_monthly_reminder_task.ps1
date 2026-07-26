# Registers a Windows Task Scheduler job that runs the monthly dues reminder.
# Run once per machine:  powershell -File scripts/setup_monthly_reminder_task.ps1
#
# Schedule: 25th of every month at 10:00 (a few days before month-end).
# The script checks the Payments sheet at run time, so members who have
# already paid that month are never emailed.

$TaskName = "SocietyDuesReminder"
$BatFile  = "C:\Users\sandi\Desktop\ML Working Folder\society_scope_ai\scripts\run_monthly_reminders.bat"

schtasks /Create /TN $TaskName /TR "`"$BatFile`"" /SC MONTHLY /D 25 /ST 10:00 /F
if ($LASTEXITCODE -ne 0) { throw "schtasks /Create failed ($LASTEXITCODE)" }

Write-Host "`nRegistered task '$TaskName':"
schtasks /Query /TN $TaskName /FO LIST | Select-String -Pattern "TaskName|Next Run Time|Status"
