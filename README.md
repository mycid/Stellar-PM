# Stellar PM

A small, self-hosted project-management board for one project team. It's built around a simple daily workflow:

- **Reminders that are hard to miss.** Your own reminders, once or repeating (daily, weekdays, weekly on chosen days, or monthly, optionally until a date and linked to a card). When one is due, a shooting star crosses your **whole screen** and the reminder card opens where it lands, with Done, Snooze and Open card. A reminder missed while the computer was off opens when it wakes.
- **To-do board.** Today / Tomorrow / Later columns. Drag cards to plan the day and set high, medium or low priority with one click. A month calendar shows scheduled cards, meetings and milestones.
- **Meeting reminders for Outlook and Google.** A window opens on top of everything a few minutes before every meeting, with a **Join** button for Teams, Zoom, Google Meet and Webex links, and a second one at the start time if you snoozed. It includes invitations you haven't answered yet. Meetings come from **Outlook** (classic, on Windows), your **Google Calendar** or other calendar link, invitations in your mail, and cards marked *Meeting*.
- **Constellation.** The whole project as a rotating 3D map. Topics circle the project. Milestones form the outer ring in date order, each with a progress ring. Activities sit between their milestone and topic, with their people above and open tasks below. Your folders float near their topics, with every file as a star. Search, filter by layer or milestone, tap anything for its details, and double-tap a file to open it.
- **Contacts (CRM).** You choose which fields to track. Fill them in by hand, import a CSV, add people found in your mail, or let Claude suggest values that you review before saving.
- **Network.** Shows who works on what, who writes to whom and which topics connect them, with key connectors and people who aren't linked to anything yet.
- **File map.** Scans the project's working folder and tags each file with topics and the people it mentions. If the main folder (e.g. a network drive) can't be reached, it falls back to a mirror copy.
- **Topics and keywords.** One list of topics, each with keywords, tags files, mail and people across the board.
- **Milestones and activities** (optional). Dates, owners, people, dependencies and a timeline. Each activity has a **thread** that gathers the mail conversations, files and tasks that belong to it, matched by keywords, people and topics.
- **Automation that you set up in plain settings** (Setup → 8 · Automation):
  - **Types of work.** Each has a few words that recognise it and a checklist of the steps people forget. New cards get a type by themselves, and a card shows its checklist and the **earlier work like it** that you finished before.
  - **Reference numbers.** Patterns for your order, invoice or contract numbers. They tie tasks, files, mail and your lists together.
  - **Your own lists.** Point it at your trackers and registers (CSV, Excel, JSON) and they become searchable.
  - **New files in the working folder.** After each scan, new and changed files are matched to the mail they came with (same attachment, or an earlier version of it), the person who saved them and the task they belong to. Only files nothing explains are flagged for a look; lab data, images and routine folders are counted, not flagged. Optionally a task is made for each.
  - **Waiting on someone.** Mark a card as waiting on a contact. The board tells you when it's time to chase, and when a reply from that person on the same subject seems to have arrived.
  - **Cards put off again and again.** After a card has moved to a later day a set number of times, the board asks you to decide once: do it first thing, hand it over, or drop it.
  - **Prepare tomorrow.** One button builds a prompt with tomorrow's cards, their checklists and the closest earlier work, for Claude to prepare the first step of each.
- **Search.** One search across tasks (finished ones too), people, files, mail subjects, activities, milestones, your lists and new files.
- **Excel export, backups and change history.** You can go back to any of the last 60 changes.

It uses only Python's standard library: no `pip install`, no database and no build step.

**Starting on a project that already has mail and documents?** Follow [SETUP_WITH_CLAUDE.md](SETUP_WITH_CLAUDE.md). Claude sorts your contacts, topics, document library and activities into a setup file that you import in one go.

## Run it on your own computer

You need Python 3.10 or newer.

```bash
git clone https://github.com/mycid/stellar-pm.git
cd stellar-pm
python stellar_server.py
```

The board opens at <http://127.0.0.1:8765/>. In this local mode there's no sign-in, and only your own computer can reach the board. On the first visit, the Setup page walks you through the project name, working folder, topics, contact fields, email and reminders.

Data is kept in `data/` next to the program (`project.json`, plus the file map, mail index and snapshots). This folder is never committed to Git.

### On Windows: install it like a program (recommended)

Double-click **Install Stellar PM.bat** (no admin rights needed). It:
- installs Python 3.12 for your user if you don't have Python 3.10+,
- copies Stellar PM to `Documents\Stellar PM`; your `data` folder there is never overwritten when you update,
- puts a **Stellar PM** shortcut on the desktop and in the Start menu. It opens the board in its own window, with no console, and stops when you close the window,
- starts the **desktop reminders** now and at every sign-in (see below).

To update, download the new version and run the installer again. **Start Stellar PM.bat** runs it without installing.

### Desktop reminders

`stellar_reminders.pyw` runs quietly in the background and shows every reminder **on top of all windows**, even when the board is closed:
- your own reminders, with the shooting star across the whole screen (a transparent layer that clicks pass through),
- meetings from Outlook (classic) via `outlook_upcoming.ps1`, including unanswered invitations. It only reads Outlook and never starts, sends, accepts or declines anything,
- meetings from your calendar link (Google Calendar: *Settings → Integrate calendar → Secret address in iCal format*; Outlook.com: *Publish a calendar*), mail invitations and Meeting cards.

While it runs, the board in the browser leaves reminders to it, so nothing pops up twice. The Reminders tab shows whether it's running, and **Test on the desktop** sends a test reminder. Optional settings go in `data/desktop_settings.json`: `lead_minutes`, `snooze_minutes`, `user_snooze_minutes`, `missed_grace_hours` (12), `shooting_star`, `star_for_meetings`, `star_seconds`, `skip_subject_regex`, `outlook`, `sound`, `enabled`. The log is `data/reminders.log`. To stop it, delete "Stellar PM reminders" from your Startup folder (Win+R, `shell:startup`). On macOS and Linux it runs with `python stellar_reminders.pyw`; everything works except reading Outlook.

Without the desktop program, the board shows the same reminders inside its browser tab, with the star crossing the board.

## Deploy to Render (auto-deploy from GitHub)

1. **Make a password hash** on your own computer:
   ```bash
   python stellar_server.py --set-password
   ```
   Keep the printed `pbkdf2_sha256$…` value private.
2. In Render, choose **New → Blueprint** and select this repository. Render reads `render.yaml` and creates the web service.
3. When it asks for environment variables, paste the hash into **`STELLAR_PASSWORD_HASH`**. You can leave the optional ones (`STELLAR_USERNAME`, `STELLAR_IMAP_PASSWORD`, `ANTHROPIC_API_KEY`) empty.
4. Open the service URL and sign in with user name `stellar` (or your `STELLAR_USERNAME`) and your password. Each person types their own name, which appears in the change history.

Every push to `main` now redeploys automatically. Without a password hash, the server refuses to start on a public address.

**Storage on Render.** On the free plan, the disk is wiped whenever the service restarts or redeploys, and free services also sleep when idle. Use **Setup → Data → Download backup** regularly and **Load backup…** after a redeploy. For data that persists, use a paid instance, attach a disk (for example at `/var/data`) and set `STELLAR_DATA_DIR=/var/data`. Run one instance only.

**What works where.** A hosted board can only scan folders that exist on that server, and it can't use the Outlook desktop app or open your files. Desktop reminders run on your own PC: point them at a local copy of the board. Hosted, use IMAP or a calendar link. For the file map and Outlook, run Stellar PM on your own PC.

## Email and calendar

| Source | Where it works | Setup |
|---|---|---|
| IMAP | anywhere | Server, port and user name under Setup. Put the password (use an app password) in the `STELLAR_IMAP_PASSWORD` environment variable; it is never stored in the project. |
| Outlook desktop | your own Windows PC | `pip install pywin32`. Reads the Inbox, Sent Items and Calendar, including invitations you haven't answered yet. |
| .eml / .mbox folder | anywhere | Point to a folder of saved messages or `.mbox` archives (e.g. a Google Takeout export). |
| Calendar link (ICS) | anywhere | Outlook: *Settings → Calendar → Shared calendars → Publish a calendar*. Google: *Settings → Integrate calendar → Secret address in iCal format*. |

Only headers are kept: sender, recipients, date, subject and the names of attached files (to match files that later appear in the working folder). Meeting invitations are parsed for reminders. Message bodies and attachment contents are not stored.

Meeting reminders and your own reminders appear while the board is open in a browser tab. Click **Allow desktop notifications** under Setup to get them even when the tab is in the background.

## Automation

Everything is set under **Setup → 8 · Automation**, with no code:

| Setting | What it does |
|---|---|
| Types of work | Name, words that recognise it, and a checklist (one step per line). New cards get a type from their title and notes; you can change or clear it on the card. |
| Reference numbers | A name and a regular expression, e.g. `\bPO[- ]?\d{5,}\b`. **Test** shows what a pattern finds in a sample text. |
| Your lists | A name and a file: `.csv`, `.tsv`, `.xlsx` (first sheet), `.json` or `.jsonl`, by full path or relative to the working folder. Read again at every scan and with **Save and run now**. |
| Routine folders and file types | Words in a folder path (e.g. *raw data*, *results*) and file types (e.g. *png, csv*) whose new files are counted, not flagged. |
| Your names as Office records them | So your own uploads with no mail behind them are flagged too: an upload can be your way of saying "deal with this". |
| Make a task for each file nobody explained | Adds a card to Later for each one, marked as made by Stellar PM. |
| Chase people after | Default working days before a card that waits on someone is due for a reminder (each card can set its own). |
| Ask me to decide after a card is put off | How many moves to a later column or day before the board asks. |

New files are sorted when the working folder is **rescanned**: the first scan only builds the map, and later scans show what arrived. On the **Files** page, give a file one line saying what it is (it's then marked as looked at and becomes searchable), make a task from it, or open it. Stellar PM never moves, renames or deletes anything in the working folder.

## Filling in contacts with Claude

Under **Contacts → Fill in with Claude**, pick contacts and then either:

- **Copy prompt**, paste it into Claude, and paste the JSON answer back. Nothing leaves the server. Or:
- **Ask Claude now**, which is available if `ANTHROPIC_API_KEY` is set on the server. Contact names, emails and recent mail subjects are then sent to the Anthropic API, so only enable this if you're allowed to share that data. The model can be changed with `STELLAR_CLAUDE_MODEL`.

You see every suggestion before anything is saved.

## Configuration

| Variable | Purpose |
|---|---|
| `STELLAR_PASSWORD_HASH` | Sign-in password hash. Required unless the board only listens on 127.0.0.1. |
| `STELLAR_USERNAME` | Shared sign-in user name (default `stellar`). |
| `STELLAR_DATA_DIR` | Data folder (default `./data`). |
| `STELLAR_SECURE_COOKIE` | `1` when served over HTTPS (automatic on Render). |
| `STELLAR_IMAP_PASSWORD` | Mailbox password for IMAP mode. |
| `STELLAR_CALENDAR_URL` | Calendar link, as an alternative to saving it in Setup. |
| `ANTHROPIC_API_KEY`, `STELLAR_CLAUDE_MODEL` | Optional direct Claude assistance. |
| `PORT` | Port to listen on (default 8765). |

## Development

```bash
python -m unittest discover -s tests -v
```

| File | What it does |
|---|---|
| `stellar_server.py` | HTTP server, sign-in and API |
| `store.py` | JSON storage, validation, snapshots and restore |
| `filemap.py` | Folder scan, text from docx/xlsx/pptx/txt, topic and contact tagging |
| `mail.py` | IMAP / Outlook / .eml header reader and address book |
| `calendar_feed.py` | ICS reader with daily and weekly repeats |
| `network.py` | Graph, betweenness centrality and clusters |
| `xlsx_export.py` | Excel export with no dependencies |
| `claude_assist.py` | Prompt building, reply parsing and optional API call |
| `importer.py` | Merges a setup file (topics, contacts, milestones, activities, tasks, reminders) by name |
| `threads.py` | Activity threads: matching mail conversations, files and tasks |
| `automation.py` | Types of work, reference numbers, your lists, search, new-file sorting, follow-ups, put-off cards, earlier work and the prepare-tomorrow prompt |
| `reminders.py` | Reminder schedules, shared by the board and the desktop program |
| `stellar_reminders.pyw`, `outlook_upcoming.ps1` | Desktop reminders: shooting star, own reminders, Outlook / calendar-link / invitation meetings |
| `stellar_pm.pyw`, `stellar_pm.ico` | The desktop app window the shortcut opens |
| `Install Stellar PM.bat`, `Install-StellarPM.ps1` | Windows install and update |
| `web/constellation.*`, `web/theme.css` | The 3D constellation view |
| `web/` | The board: `index.html`, `app.js`, `style.css` |

## Security notes

- Sign-in uses one shared account with a salted PBKDF2 hash, rate limiting, HttpOnly SameSite cookies and a CSRF header. Display names are self-declared.
- Sessions end when the server restarts.
- For sensitive data, put the board behind your organisation's single sign-on or VPN.

## Licence

Stellar PM is free for **noncommercial use** under the [PolyForm Noncommercial License 1.0.0](LICENSE.md). This covers personal use, research, education, charities and public bodies. Commercial use, including offering it as a paid or hosted service, needs written permission from the copyright holder.
