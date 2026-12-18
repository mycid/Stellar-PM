# Setting up a project with Claude

This guide is for when you're starting Stellar PM on a project that already has history: mail, documents and people. Claude (or a similar assistant) does the sorting, and Stellar PM keeps the result up to date. Allow about an hour for the first pass.

**How it works:** Claude writes a **setup file**, a JSON file in the format of [`web/setup-template.json`](web/setup-template.json). You load it under **Setup → Data → Import setup file**. Importing *adds and merges*: items are matched by name, nothing is deleted, and importing the same file twice changes nothing. Names it can't link (for example a person who isn't in the contact list) are listed afterwards, so you can fix them and import again.

> **Privacy:** only paste mail or documents into an assistant if your organisation allows it. You can also do steps 1 and 3 inside Stellar PM alone and give Claude only the Excel export.

---

## 1. Get your mail history in

Pick the route that fits your mailbox (**Setup → 5 · Email**), then press **Save and read mail**. A look-back of 365 days is a good start.

| Mailbox | Route |
|---|---|
| Outlook desktop on Windows | *Outlook* mode (`pip install pywin32`). Reads the Inbox, Sent Items and Calendar directly. |
| Gmail / Google Workspace | *IMAP* with an app password, **or** export from [Google Takeout](https://takeout.google.com) → Mail (`.mbox`) and point *Folder of .eml / .mbox files* to it. |
| Outlook.com, university or other mail | *IMAP*, if your provider allows it. |
| Anything else | Save messages as `.eml` (in new Outlook: drag them to a folder) and use the folder mode. |

Only senders, recipients, dates and subjects are kept. The board then knows who you work with, how often, and on what.

**With a Claude mail connector instead:** if Claude is connected to your Gmail or Outlook, it can read the history itself in step 2. You can skip exporting.

## 2. Contacts and keywords

1. **Contacts → From mail** lists everyone in your mail, most frequent first. Tick the people who matter to the project.
2. **Setup → 4 · Contact fields:** choose what you want to track (organisation, role, country, relationship…).
3. **Setup → Data → Download Excel** and give the file to Claude with this prompt:

```text
This is my project "<name>": the sheets "Contacts" and "People in mail" (who I email, how often, on what). The project is about <one or two sentences>.
1. Propose 6–12 topics, each with 3–8 keywords that appear in our mail subjects and file names.
2. For each contact, fill in organisation, role and relationship where you can tell from the email
   domain and subjects. Leave a field empty if you're not sure. Never invent personal details.
3. Tag each contact with the topics they mostly write about.
Answer with only a JSON file in this format: <paste web/setup-template.json>, using only "topics" and "contacts".
```

4. Import the file. The **Network** view now shows clusters, key connectors and people who aren't linked to anything yet. You can fill in remaining blanks at any time with **Contacts → Fill in with Claude**, which shows each suggestion for you to approve.

## 3. Map it onto the document library

1. **Setup → 2 · Working folder:** set the main folder (e.g. the shared drive). If it's a network drive, add a **mirror** (a synced local copy) for when the drive can't be reached.
2. Press **Save and scan**. Every file is tagged with topics and with the contacts it mentions (Word, Excel, PowerPoint and text files are read). File contents are never stored.
3. On **Files**, the *No topic* filter shows what your keywords miss. Download Excel again and ask Claude:

```text
Here is my project's file map (sheet "File map") and topics (sheet "Topics").
Suggest extra keywords so that the untagged files get a sensible topic, and new topics only if a group
of files clearly doesn't fit any existing one. Answer with only a JSON file with a "topics" list.
```

4. Import, then **Rescan** and **Read mail** again so the new keywords apply everywhere. Two rounds are usually enough.

## 4. Build activity threads

An **activity** is a stream of work, such as a survey, a report or a workshop. Each activity has dates, people, topics, dependencies and **thread keywords**. Its **Thread** button gathers every mail conversation, file and task that belongs to it.

Give Claude your workplan, proposal or Gantt chart, plus the Excel export:

```text
From this workplan, list the project's milestones and activities. For each activity give start and end
dates, the milestone it leads to, the people involved (use the names exactly as in the Contacts sheet),
topics, 3–6 thread keywords that appear in mail subjects or file names about it, and which other
activities must finish first ("depends_on"). Also add a few open tasks you can see in recent mail.
Answer with only a JSON file in the setup-template format: "milestones", "activities", "tasks".
```

Import it, then open **Activities → (an activity) → Thread**. If a thread misses things, add keywords. If it picks up unrelated mail, make a keyword more specific (e.g. `baseline survey` instead of `survey`).

## 5. Reminders and the daily routine

- **Reminders:** add your own, once or repeating daily, on weekdays, weekly or monthly, at a set time, optionally until a date and linked to a card. On Windows, run **Install Stellar PM.bat** so the desktop reminders run from sign-in. The shooting star then crosses your whole screen, and meetings from Outlook, your Google or other calendar link and mail invitations get a reminder window with a Join button. Without it, keep the board open in a tab.
- **Constellation:** open **✦ Constellation** on the board to check the set-up as a whole. People with no links, folders under the wrong topic or activities without a milestone stand out at once.
- **Each day:** plan on the **To-do** board (drag cards; the order is the order you work in), and move Tomorrow into Today when the board asks.
- **Each week:** press **Read mail** and **Rescan**, add new people from **Contacts → From mail**, and check the threads of the active activities.

The setup file can also include reminders, for example a weekly timesheet. See the template.

## Types of work, reference numbers and your lists

Once topics and activities are in, ask Claude for the automation settings too:

```text
Here is my project's task list and file map (sheets "Tasks" and "File map").
1. Propose 5-10 types of work that cover most tasks (e.g. Payments, Contracts, Travel), each with 3-8 words
   that recognise it and a short checklist of the steps people tend to forget, one per line.
2. List the kinds of reference numbers you see (order, invoice, contract numbers) with a regular expression for each.
3. Name the files in the map that are lists or trackers (registers, order lists, indicator trackers) worth searching.
Answer with only a JSON file with "work_types", "ref_patterns" and "lists", in the format of web/setup-template.json.
```

Import it, check the result under **Setup → 8 · Automation**, and press **Save and run now**.
