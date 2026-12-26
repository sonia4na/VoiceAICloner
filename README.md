# VoiceAICloner

Record your voice (or upload a clip), then type anything and hear it spoken in that voice.
Runs entirely on your own computer, powered by [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS). No account, no
cloud, no subscription.

- **Clone a voice in under a minute.** Record 10–20 seconds or drop in an audio or video file. The app trims it,
  checks the quality and writes down what was said for you.
- **Type and listen.** Speech starts playing while it's still being made (on NVIDIA graphics cards).
- **Long texts welcome.** Stories, articles and scripts are split into parts. If one part sounds off, click it and
  redo just that part. You can keep several takes and pick the best one.
- **Pauses where you want them.** Leave an empty line between paragraphs, or write `[pause 2s]` anywhere.
- **10 languages:** English, Chinese, Japanese, Korean, German, French, Russian, Portuguese, Spanish and Italian.
- **Everything is saved** in History. Search it, mark favourites, and download clips as WAV or MP3.
- **Voice Design** (optional): describe a voice in words ("a calm, low British narrator") and create it.

> Only clone voices that are yours or that you have clear permission to use.

---

## Start it

### Windows

1. Double-click **`VoiceAICloner.bat`** in this folder.
2. The very first start sets everything up by itself. It downloads about 3 GB and takes 5–10 minutes.
   A small window shows the progress. Later starts take a few seconds.
3. The app opens in its own window. The first time, a short welcome tour helps you download the voice model
   (about 4 GB, plus 1.5 GB for automatic transcription; only once) and create your first voice.

The first start also puts a **VoiceAICloner** shortcut on your Desktop and in the Start menu. Use it from then on.
If you ever lose the shortcut: *Settings → Add desktop shortcut*.

### Mac (Apple Silicon: M1 or newer)

1. Double-click **`VoiceAICloner.command`** in this folder.
   - If macOS says it can't be opened, **right-click it → Open → Open**. You only need to do this once.
   - If it opens in a text editor instead, open Terminal in this folder and run
     `chmod +x VoiceAICloner.command scripts/launch.sh`, then double-click again.
2. The first start installs everything by itself (a few hundred MB, a few minutes). Later starts take a few
   seconds.
3. The app opens in its own window (Chrome or Edge if you have one, otherwise your default browser), with the
   same welcome tour.

**Tip:** to keep it in the Dock, drag `VoiceAICloner.command` onto the right-hand side of the Dock (next to the
Trash).

### Quitting

Use *Settings → Quit VoiceAICloner*, or close the small Terminal / command window. Starting it again while it's
already running just brings the existing app back.

---

## What you need

| | Windows | Mac |
|---|---|---|
| Computer | Windows 10 or 11, 64-bit | Apple Silicon (M1 or newer) |
| Graphics | NVIDIA card with 6 GB+ (e.g. RTX 3060/3070) for fast, streaming speech. Without one it still works, just slowly. | Built-in |
| Free disk space | about 12 GB | about 8 GB |
| Internet | Only for the first setup and model downloads | Same |

Nothing is installed system-wide. Python, the AI libraries and the models all live inside this folder.

## Your files

Everything you make is in the **`data`** folder next to this file:

- `data/voices`: your voices and their samples
- `data/history`: everything you've generated
- `data/models`: the downloaded AI models

*Settings → Your files* opens these folders for you.

## Updating

If you got the app with git, run `git pull` in this folder and start the app as usual. It notices the update and
installs anything new by itself. Your voices, history and models are kept.

## Moving or uninstalling

- **Move:** move the whole folder anywhere you like, then start it from the new place. The first start there
  repairs itself (about a minute) and updates the Desktop/Start-menu shortcuts.
- **Uninstall:** delete this folder, plus the Desktop/Start-menu shortcut on Windows. That removes everything.

## If something goes wrong

- **The setup window shows an error:** check your internet connection and free disk space, then start the app
  again. It continues where it left off.
- **The voice sounds wrong or robotic:** use a cleaner sample (one speaker, no music, 10–20 seconds), and make sure
  the written-down text matches exactly what is said in the sample.
- **It got slow or stuck:** *Settings → Restart voice engine*.
- **Logs** are in `data/logs` (`launcher.log` for setup, `app.log` for the app).
- **Health check:** open a terminal in this folder and run
  `.venv\Scripts\python -m voiceaicloner doctor` on Windows, or `.venv/bin/python -m voiceaicloner doctor` on Mac.
  It reports your graphics card, disk space and installed models.

## Keyboard shortcuts (Studio)

| Keys | Action |
|---|---|
| Ctrl + Enter (⌘ + Enter) | Generate |
| Esc | Stop |
| Ctrl + S (⌘ + S) | Download the result |

---

## For developers

- Backend: Python 3.12, FastAPI, [faster-qwen3-tts](https://pypi.org/project/faster-qwen3-tts/) (CUDA graphs on
  NVIDIA, GGML/Metal on Apple Silicon), with stock `qwen-tts` as a fallback. Source is in `src/voiceaicloner`.
- Frontend: React and TypeScript in `frontend/`. It is built into `src/voiceaicloner/web` and committed, so
  running the app needs no Node.js.
- Launchers: `scripts/launch.ps1` and `scripts/launch.sh` download a pinned [uv](https://github.com/astral-sh/uv)
  into `.runtime/` and run `uv sync --frozen` whenever `uv.lock` changes.

```sh
# demo mode: the full UI with a fake engine, no models needed
VoiceAICloner.bat --fake            # or: ./VoiceAICloner.command --fake

# tests
.venv/Scripts/python -m pytest -q   # macOS: .venv/bin/python

# frontend (needs Node 20+)
cd frontend && npm install && npm run dev     # dev server, proxies /api to :7865
cd frontend && npm run build                  # rebuild the bundled UI
```

Server options: `--port`, `--no-browser`, `--data-dir`, `--verbose`. Run `python -m voiceaicloner --help` for
details.
