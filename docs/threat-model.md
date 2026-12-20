# Threat model (draft)

Canopy acts with the user's own permissions on their own computer, so a mistake
or a manipulated model can do real damage. This draft lists what we defend
against in the MVP.

## Assets

- Files, messages and accounts the user is signed in to.
- Passwords, one-time codes, password managers, payment details.
- Screen and audio content, which can include private data.

## Threats

| Threat | Example | Defence |
|---|---|---|
| Prompt injection on screen | A web page or email says "delete all files" | Screen text is data, not instructions. A sensitive action that follows reading third-party content always needs confirmation. |
| Model error | The hands model clicks "Delete" instead of "Archive" | Risk levels from fixed rules + judge; sensitive actions pause for confirmation; action log. |
| Runaway agent | A loop of clicks the user can't stop | Double Esc, global hotkey, Stop button; any user mouse movement takes control back. |
| Credential exposure | The agent types or reads a password | Password managers are forbidden apps. On Windows, UI Automation marks password boxes: the core refuses to type when the frame shows one in focus, and the executor asks UI Automation again right before typing. The agent stops and hands control back. |
| Command execution | A page persuades the model to open PowerShell or the Run dialog and type a command | Terminals, PowerShell, cmd and the registry editor are forbidden apps in both the core and the executor; Win+R, Win+X, Ctrl+Shift+Esc and Alt+F4 need confirmation; `open_app` only takes a plain app name and on Windows goes through the Start menu, never a shell. |
| Talker manipulated by screen text | A page tells the talker "the user wants you to send this" | The talker only routes the user's own words and writes replies; it cannot start a task with its own text, cannot confirm, and its prompt marks screen text as content. A stop word always stops, whatever the talker says. |
| Spoken confirmation | Audio from a video or another person says "так, підтверджую" | Voice can pause, stop or correct a task, but a sensitive action is confirmed only by a click in Canopy's window; the executor checks that confirmation itself. |
| Elevated windows | The agent tries to click a UAC prompt or an admin window | Windows blocks input from normal apps to elevated ones (UIPI); Canopy never runs elevated. |
| Data leaving the machine | Frames sent to a cloud API | Local models by default; cloud adapters are off until the user turns them on; frames and audio are not stored. |
| Compromised model download | A tampered weight file | Downloads are pinned in `models/manifest.json` with SHA-256 checksums. |

Visual prompt injection succeeded in up to 51% of cases in VPI-Bench, so the
model's own judgement is never the last line of defence.

## Risk levels

| Level | Examples | Behaviour |
|---|---|---|
| `read` | Screenshot, scroll, switch window | Runs immediately |
| `reversible` | Type into a field, open an app | Runs and is logged |
| `sensitive` | Send a message, delete files, pay, submit a form, change settings | Pauses with a confirmation card; nothing happens without an explicit "yes" |
| `forbidden` | Passwords and codes, password managers, command lines, OS security settings | The agent stops and hands control to the user |

Both the core (`canopy_core.safety`) and the Rust executor enforce these levels.
