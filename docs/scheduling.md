# Scheduling a daily run

JobInTheBag does nothing by itself: a run starts when something asks Claude to run `/jobinthebag:scout`. To start one by hand, use **Run scout** in [the dashboard app](dashboard-app.md#run-the-scout). This page shows three ways to do it on a timer. They all send the same prompt, so use whichever fits your machine.

## How often

Run it **once a day**. Job alerts arrive through the day, and one run handles everything since the last one. Running more often costs more model calls and finds almost nothing new. Pick a time when your computer is on and you are likely to read the report, for example 07:30.

## A missed day is caught up

You do not need to worry about a laptop that was asleep or off. Collection looks back from the last run that read all your sources (with one day of overlap), and never more than 7 days. If you skip a day, the next run picks up what it missed. After 7 days away, postings older than that are not collected; the alert emails of those days stay in your mail if you want to save them by hand into `inbox/`.

The first run ever looks back 3 days.

## Cost control for unattended runs

Add a cap to `profile.toml` so a scheduled run cannot grow without warning:

```toml
[costs]
max_per_run = 3.00    # estimated US dollars; 0 means no limit
```

When the next model action would pass the cap, the run stops starting new work, writes its report with a line like `Budget reached: 4 jobs left for the next run`, and those jobs wait for tomorrow. The report always ends with the run's estimated cost.

## Reading mail without a model

For an unattended run, set `[sources.email_alerts] mode = "imap"` so the engine reads your alert emails itself, read-only, and no model handles your mail (see "Mail mode: IMAP" in [architecture.md](architecture.md)). The scheduler must see the environment variable named by `imap_password_env`: cron, launchd and Task Scheduler start with their own environment, so set the variable where the job runs. `jobinthebag doctor` run the same way tells you whether it is visible.

A scheduled run and a run from the dashboard app do not mix: while the app's run goes, the scheduled one stops at once and says why.

A run left open for more than `[run] stale_hours` (12 by default) is closed as stale by the next one, so a session that was interrupted does not carry over stale work.

## Option 1: the Claude desktop app

The desktop app can run a scheduled task for you.

1. Open the app's scheduled tasks and create a new task.
2. Set the prompt to `/jobinthebag:scout`.
3. Set the frequency to daily, at a time your computer is on.
4. Make sure the folder or project the task runs in is one where the JobInTheBag plugin is installed, and that `JOBINTHEBAG_HOME` (or the default `~/.jobinthebag`) holds your profile.

The app needs to be running at that time, and the computer awake.

## Option 2: `claude -p` from the system scheduler

`claude -p "<prompt>"` runs Claude once without a chat window and exits when it is done. Because nobody is there to approve prompts, try the command by hand first and make sure the tools the run needs (the `jobinthebag` commands, your mail tool) are already allowed in your Claude settings.

The command is the same everywhere:

```
claude -p "/jobinthebag:scout"
```

Send its output to a log file so you can see what happened. Use the full path of `claude` in the scheduler (run `which claude`, or `where claude` on Windows), because schedulers start with a short PATH.

### cron (Linux, and macOS if you prefer cron)

Edit your crontab with `crontab -e` and add one line (07:30 every day):

```
30 7 * * * cd "$HOME" && /usr/local/bin/claude -p "/jobinthebag:scout" >> "$HOME/.jobinthebag/scout.log" 2>&1
```

cron does not run jobs missed while the machine was off. That is fine: the next day's run catches up.

### launchd (macOS)

Save this as `~/Library/LaunchAgents/com.example.jobinthebag.plist`, changing the `claude` path to yours:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.example.jobinthebag</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/sh</string>
    <string>-c</string>
    <string>/usr/local/bin/claude -p "/jobinthebag:scout" >> "$HOME/.jobinthebag/scout.log" 2>&1</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>7</integer>
    <key>Minute</key>
    <integer>30</integer>
  </dict>
</dict>
</plist>
```

Then load it once:

```
launchctl load ~/Library/LaunchAgents/com.example.jobinthebag.plist
```

launchd runs a job it missed during sleep when the Mac wakes up.

### Windows Task Scheduler

In PowerShell, this creates a daily task at 07:30 that also runs as soon as possible after a missed start:

```powershell
$action   = New-ScheduledTaskAction -Execute "cmd.exe" `
            -Argument '/c claude -p "/jobinthebag:scout" >> "%USERPROFILE%\.jobinthebag\scout.log" 2>&1'
$trigger  = New-ScheduledTaskTrigger -Daily -At 7:30am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable
Register-ScheduledTask -TaskName "jobinthebag" -Action $action -Trigger $trigger -Settings $settings
```

Or create the same task by hand in the Task Scheduler app: trigger daily, action "Start a program" with `cmd.exe` and the argument line above.

## Checking that it worked

- `jobinthebag report` prints the last run report, including the estimated cost.
- `jobinthebag status` lists jobs and their statuses.
- The log file from the command above shows errors from the run itself.

JobInTheBag never applies to a job or sends a message, so a scheduled run only collects, scores, tailors and writes a report. You still decide what to apply to, and you record it with `jobinthebag mark KEY applied`.
