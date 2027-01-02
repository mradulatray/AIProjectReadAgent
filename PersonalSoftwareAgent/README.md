# Personal iOS + Android + Web + M Site Code Agent

A local web app that answers questions about an existing iOS repository. Each question is answered by Claude through the Claude Code CLI, with read-only access to the repo. Answers are written explanations with file and line references. This project is kept separate from the repo.

**Personal use only.** The agent runs under the Claude Code login of whoever starts the backend. Don't share it with teammates or expose it beyond your Mac: Anthropic's terms don't allow other people's questions to run on your Pro/Team/Max subscription. To share it with a team, switch to a company Anthropic API key (see "Sharing with a team").

## How a question is answered

1. The question is cleaned (control characters removed, max 2000 characters).
2. The backend runs `claude -p` with the iOS repo as its working directory. The question is passed on stdin.
3. Claude explores the code itself, using only these tools:
   - **Read**: open a file
   - **Grep**: search file contents
   - **Glob**: find files by name
4. Claude writes a plain-language answer in Markdown and ends with a separate list of code references (`path/File.swift:LINE`). The backend removes that list from the answer text. Paths appear in the answer itself only when you ask for files or locations.
5. The backend checks each cited path. Only paths to real files in the repo (not secrets or excluded folders) are shown, under the collapsed "Sources" section.

Follow-up questions continue the same Claude session. "New conversation" starts a fresh one.

## Why it can't change your code

The CLI is started with:

| Flag | Effect |
|---|---|
| `--tools Read,Grep,Glob` | No other tools exist in the session. There is no Edit, Write, Bash, WebFetch or WebSearch. |
| `--allowedTools Read,Grep,Glob` | These tools run without a permission prompt. |
| `--permission-mode dontAsk` | Anything that would need a prompt is denied. This includes reading files outside the repo. |
| `--strict-mcp-config` | No MCP servers, such as Jira or Figma, are loaded. |
| `--settings` deny rules | Secret-named files (`.env*`, `*.p12`, `*.pem`, `*secret*`, `GoogleService-Info.plist`, …) can't be read. |

The question is never passed as a command-line argument, so it can't be interpreted as a flag.

## Layout

```
PersonalSoftwareAgent/
├── .env.example            copy to .env, set IOS_PROJECT_PATH
├── backend/
│   ├── app/
│   │   ├── config.py       settings, excluded dirs, secret file patterns
│   │   ├── repo.py         repo validation and path guards
│   │   ├── claude_agent.py runs the Claude Code CLI read-only, checks citations
│   │   └── main.py         FastAPI routes
│   ├── tests/              pytest suite (Claude is faked) and a SampleApp fixture
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/               React + TypeScript (Vite)
├── scripts/start.sh        start backend and frontend in the background
├── scripts/stop.sh         stop what start.sh started
└── runtime/                logs and pid files (git-ignored)
```

## iOS, Android, Web and M Site

Set `IOS_PROJECT_PATH`, `ANDROID_PROJECT_PATH`, `WEB_PROJECT_PATH` and/or `MSITE_PROJECT_PATH` in `.env`. The chat page has **iOS / Android / Web / M Site** buttons:
- Select one or more. Only the selected repos are read; select several to ask comparison questions. At least one stays selected. Citations are tagged `ios/`, `android/`, `web/` or `msite/`.
- Changing the selection starts a new conversation.
- Android secrets are blocked like iOS ones: `*.keystore`, `*.jks`, `keystore/`, `keystore.properties`, `local.properties`, `google-services.json`, `*.apks`, `*.aab`.
- Web secrets are blocked too: `.env*`, `.npmrc`, `.yarnrc.yml`. Build output (`dist`, `.next`, `.nuxt`, `.angular`, `coverage`, …) and `node_modules` are never cited.
- A Web or M Site repo must have `package.json`, `angular.json`, `tsconfig.json`, `index.html` or a bundler config at the top level (or `package.json` one level down).
- Android, Web and M Site paths are optional, and each must be a separate folder. The agent works with whichever platforms are set.

## Requirements

- macOS with Node.js 18+ and npm
- Python 3.9+
- Claude Code CLI, installed and logged in. Run `claude` once in a terminal and complete the login.

## Install (any Mac)

```bash
cd /path/to/PersonalSoftwareAgent
scripts/setup.sh
```

`setup.sh` checks Python, Node and the Claude Code CLI, installs the backend and frontend packages, then asks for each repo folder. Drag the folder in from Finder or type its path, and press Enter to skip a platform. Each path is checked before it is saved to `.env`. Re-run it any time to change paths (Enter keeps the current value, `-` clears it).

Manual alternative: `python3 -m venv backend/.venv`, `backend/.venv/bin/pip install -r backend/requirements-dev.txt`, `(cd frontend && npm install)`, `cp .env.example .env` and edit the `*_PROJECT_PATH` lines.

## Sharing the code

```bash
scripts/package.sh            # writes ~/Desktop/PersonalSoftwareAgent.zip
```

The zip leaves out your `.env` (your repo paths), `backend/.venv`, `node_modules`, logs and build output, because those only work on your Mac. The receiver unzips it and runs `scripts/setup.sh`. Questions then run under the receiver's own Claude Code login.

Rules the backend enforces on `IOS_PROJECT_PATH`:
- It must be an absolute path to an existing directory, not `/` or your home folder.
- It must contain an `.xcodeproj`, `.xcworkspace`, `Package.swift`, `Podfile` or Swift files in the top two levels.
- The agent folder and the repo must not contain each other.

## Run

Double-click `start.command` in Finder. It starts the backend and frontend and opens the dashboard in your browser (on a new Mac it runs setup first). Keep its window open while you work: closing it or pressing Ctrl+C stops the agent. You can also double-click `stop.command` to stop it.

Or, to run in the background from a terminal:

```bash
scripts/start.sh     # backend http://127.0.0.1:8000, frontend http://localhost:5173
scripts/stop.sh
```

Logs: `runtime/backend.log` and `runtime/frontend.log`. Each answer logs the number of Claude turns and the cost in USD, but not the question text.

Health check: `curl http://127.0.0.1:8000/api/health`.

## Use

Open http://localhost:5173 and ask, for example:
- "Where is the login API called and what happens on failure?"
- "Explain how the job search results screen loads its data."
- "Which APIs does the homepage call on launch?"

A simple question takes 10–30 seconds. A broad "explain the whole flow" question can take a few minutes. The request times out after `CLAUDE_TIMEOUT_SECONDS`.

The project's `CLAUDE.md` is loaded, so Claude also follows the repo's own architecture notes.

The start page has question templates (`[brackets]` mark the part to fill in; you can save your own) and tools.

### Tools

Each tool is a short form that runs a prepared, read-only task on the selected platforms (`backend/app/tasks.py`):
- **UBA tracking audit**, **Platform gap report**, **Change impact check**, **Requirement to plan**, **Bug investigator** (paste a Jira ticket or crash log), **Test case generator**.
- **Merge request review** takes a branch (compared with the default branch, or the one you enter) or a GitLab merge request link, and reports risks, affected screens and missing tests. A branch needs no setup, but fetch it first. A link needs `GITLAB_URL` and `GITLAB_TOKEN`.
- **Flow diagram** draws a flow from the code, one column per platform, followed by a table of steps. Tap the diagram to open it in full screen: scroll or drag sideways to compare platforms, and zoom with the − / + buttons or keys, a trackpad pinch, or Cmd + scroll. The diagram can be downloaded as SVG.
- **Release check** compares two branches or tags of one platform. The backend runs read-only `git log` and `git diff`, leaves out secret and generated files, and gives Claude the result. Very large releases are cut short, and the report says so.

**Jira**: in Requirement to plan, Bug investigator and Test case generator, enter just a ticket ID (`APP-123`) or its link. The backend fetches the ticket, its acceptance criteria and its latest 10 comments, and passes them to Claude. This needs `JIRA_URL`, `JIRA_TOKEN` and, for Jira Cloud, `JIRA_EMAIL`. Without them, paste the text.

**Weekly reports**: the UBA tracking audit and the Platform gap report can be scheduled from their form. Each run is compared with the last one, and **What changed** shows only the differences. Reports run while the agent is running, one after the other; a missed one runs at the next start. They use Detailed mode and your Claude usage. They are saved in `runtime/schedules.json` and can be seen only on this Mac.

**Run again and compare** under a tool's answer repeats it and lists what changed since that report.

### Answers

- **Fast / Detailed**: Fast uses `CLAUDE_FAST_MODEL`. The mode, time and approximate usage are shown under each answer.
- Answers appear while Claude writes them. Most of the waiting time is Claude reading the code, and Claude sometimes sends its text in large pieces.
- **Screenshot**: attach up to 3 images to a question with the button, by pasting or by dropping them. They are kept in a temporary folder only while the question runs; the history keeps small previews.
- **Stop** ends the question and the Claude process at once.
- **Copy table** pastes as a real table into Excel, Google Sheets and Jira; **Download for Excel** saves a CSV.
- Click a file reference to open it at that line (Xcode for iOS; otherwise Android Studio, VS Code, Cursor or a JetBrains editor, whichever is installed). Option-click copies the path.

### Access

By default only this Mac can open the dashboard, without a login. The backend refuses requests from other websites.

To let other devices on the same network in, set `NETWORK_PASSWORD` in `.env` (at least 10 characters) and restart. They open `http://<this Mac's name>.local:8000` or `http://<IP>:8000` and log in with that password. The `.local` name stays the same when the IP changes. Clear the setting and restart to close it again.
- Only the built dashboard is served on the network; the Vite dev server (5173) stays on this Mac.
- Five wrong passwords lock a device out for 15 minutes. A login lasts 12 hours, or until the agent restarts.
- Files can be opened in an editor only from this Mac.
- Traffic is plain HTTP, so use it only on a trusted network. Every question uses the Claude login of this Mac: see "Personal use only" at the top.

### History

The **History** panel lists past conversations (up to 100). Click one to reopen it with its platforms selected and continue it. Search looks through questions and answers, and ★ pins a conversation to the top. History is saved in the browser's local storage, so each browser has its own history. Claude Code deletes its own old sessions (after 30 days by default); such a conversation can still be read, but not continued.

## Configuration reference

| Variable | Default | Purpose |
|---|---|---|
| `IOS_PROJECT_PATH` | (required) | Absolute path to the iOS repo |
| `IOS_PROJECT_NAME` | (unset) | Optional name the repo must match |
| `EXTRA_EXCLUDED_DIRS` | (unset) | Extra folder names that are never cited, comma separated |
| `CLAUDE_BIN` | `claude` | Claude Code CLI binary |
| `CLAUDE_MODEL` | (CLI default) | Model alias or ID, for example `sonnet` to make answers cheaper and faster |
| `CLAUDE_FAST_MODEL` | sonnet | Model for the Fast switch |
| `CLAUDE_TIMEOUT_SECONDS` | 300 | Max time per answer |
| `TASK_TIMEOUT_SECONDS` | 900 | Max time per tool run |
| `JIRA_URL`, `JIRA_EMAIL`, `JIRA_TOKEN` | (unset) | Read Jira tickets by ID. Email for Jira Cloud only |
| `GITLAB_URL`, `GITLAB_TOKEN` | (unset) | Read merge request links. Scope `read_api` |
| `CORS_ORIGINS` | localhost:5173 | Allowed frontend origins |
| `LOG_LEVEL` | INFO | Backend log level |

## Voice conversation

Click **Voice** next to Send, allow the microphone, and talk. The question is sent when you pause, the reply is read aloud, and then it listens again. **Interrupt** cuts a reply short, **End voice** turns it off. Everything also appears in the chat.

- **Voice and speed**: choose them in the voice bar; a sample plays when you are not in the middle of a question. The app starts with the English voice set in System Settings > Accessibility > Spoken Content (Read & Speak on newer macOS), including Siri voices such as Aman. More voices can be downloaded there under Manage Voices.
- **Language**: choose English or Hindi / Hinglish in the voice bar. Hindi replies use the Hindi voice of macOS; technical words stay in English.
- The reply is read sentence by sentence while it is being written.
- Voice uses Fast mode and asks for short spoken answers. Claude still reads the code first, so a reply takes a while.
- It works in Chrome and Safari on this Mac (`http://localhost:5173`), not in Brave. Browsers block the microphone on the plain `http://` network address.
- Your speech is recognised on the device when the browser has its speech model installed (Chrome is asked to download it in the background). Otherwise the app asks before using the browser maker's online speech service. Replies are read by this Mac with the macOS `say` command, not by an online service.

## API

- `GET /api/health`: repo state, Claude CLI version.
- `POST /api/chat` with `{"question": "...", "platforms": ["ios", "android"], "session_id": "<optional, from the previous answer>"}`. It returns `answer` (Markdown), `citations`, `verified` (true when at least one citation was checked) and `session_id`.
- `POST /api/chat/stream`: same body, answered as one JSON object per line (`progress` and `delta`, the next part of the answer; `reset` when the text so far was not the answer; then `done` or `error`). Both also accept `mode` (`fast` or `detailed`), `spoken` (true for a short answer to read aloud), and `task` with `inputs` instead of `question`.
- `images` (up to 3 PNG or JPEG files, base64) can be sent with a question.
- `GET /api/schedules`, `POST /api/schedules`, `POST /api/schedules/{id}/run`, `POST /api/schedules/{id}/delete` (this Mac only).
- `GET /api/voices`, `POST /api/speak` with `{"text": "...", "voice": "Aman", "speed": 1}` (returns WAV audio).
- `GET /api/tasks`, `GET /api/refs?platform=ios`, `POST /api/open`.

Errors use `{"error": {"code": "...", "message": "..."}}`. Codes:
- `repo_unavailable` (503)
- `claude_unavailable`, `claude_timeout`, `claude_failed`, `session_expired` (502)
- `speech_failed` (502)
- validation errors (422)
- `internal_error` (500)

## Tests

```bash
cd backend && .venv/bin/python -m pytest -q
cd frontend && npm run typecheck && npm run build
```

The tests replace the CLI with a fake, so they never call Claude or use your quota. They check:
- the exact read-only flags and the secret deny rules
- that the question goes through stdin
- citation checking
- session resume
- error mapping
- that the repo stays byte-identical

## Sharing with a team

Don't share this version. To let teammates use one shared agent:
1. Create an API key in the Claude Console under a company account.
2. Set `ANTHROPIC_API_KEY` in `.env`. The CLI then bills that key per token instead of using your login.
3. Review the CORS and host settings before exposing the backend beyond localhost.

## Limitations

- Answers depend on Claude finding the right code. Open "Sources" to check the references.
- Conversation history lives in the browser tab and the CLI session. Reloading the page starts over.
- Citation checking only accepts paths without spaces.
