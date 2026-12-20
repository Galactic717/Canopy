# Installing Canopy on Windows

Canopy is in alpha. These steps are for testers on Windows 10 or 11.

## 1. A model server

Canopy runs its chat models in a local server that speaks the OpenAI API.
The default is [Ollama](https://ollama.com) at `http://localhost:11434/v1`.
Install it, then pull the models for your profile (the app's **Моделі** window
shows which profile your PC gets and which names it expects):

| Profile | When | Hands | Talker | Judge |
|---|---|---|---|---|
| small | under 12 GB of GPU memory | `hf.co/prithivMLmods/Holo-3.1-4B-GGUF` | `qwen3.5:4b` | `qwen3.5:2b` |
| standard | 12 GB of GPU memory and 16 GB RAM | `hf.co/prithivMLmods/Holo-3.1-9B-GGUF` | `qwen3.5:9b` | `qwen3.5:2b` |
| max | 24 GB of GPU memory | `hf.co/Hcompany/Holo4-35B-A3B-GGUF` | `qwen3.8:27b` | `qwen3.5:4b` |

Pull each with `ollama pull <name>`. The Holo-3.1 4B and 9B files are a
community conversion of H Company's weights (H Company publishes its own GGUF
only for the 35B models); the max profile's Holo4 file is H Company's own.
If you use other names, pick them in the **Моделі** window. Ollama keeps only
the models that fit in memory loaded, so on the max profile the talker may be
swapped in and out; a smaller talker such as `qwen3.5:9b` avoids that.

## 2. The installer

Download `Canopy_<version>_x64-setup.exe` from the release page and run it.
It installs for your user only, so it needs no administrator rights. If the
build is not signed yet, Windows SmartScreen warns on first run; check the
file's SHA-256 against `SHA256SUMS.txt` on the release page before you choose
**More info → Run anyway**.

## 3. First start

The first start takes a few minutes and needs the internet once: Canopy
prepares its own Python 3.12 and the packages listed in its lockfile, in
`%APPDATA%\Canopy`. Later starts take seconds and work offline.

Then open **Моделі**:

- check that the model server answers and each role shows **Готова**;
- download the speech models (about 0.7 GB for recognition and 40 MB for the
  Ukrainian voice) for voice control. Each file is checked against the hash
  the Hugging Face Hub lists for it.

## Using it

Type a task or hold **Ctrl+Alt+Space** and speak. A green frame around the
screen means the agent is working. Press **Esc twice** to stop it at once.
Anything that sends, deletes, pays or publishes waits for you to press
**Дозволити**.

The agent cannot control windows that run as administrator; Windows blocks
that on purpose.

## Where things are kept

`%APPDATA%\Canopy` holds the settings, the speech models, the Python
environment and `audit.jsonl`, a log of every action. Uninstalling Canopy
leaves this folder; delete it by hand to remove everything.
