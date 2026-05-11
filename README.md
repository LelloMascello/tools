# AutoDocs 🤖

> A fully local AI documentation agent that automatically updates your `README.md` on every meaningful `git commit` — no cloud, no API keys, no internet.

---

## How it works

```
git commit
    ↓
post-commit hook  (.git/hooks/post-commit)
    ↓
agent.py
    ├── reads: git diff HEAD~1..HEAD
    └── reads: README.md
    ↓
llama.cpp  (Gemma 4 E2B, local)
    ↓
README.md updated
    ↓
git commit -m "docs: update README [auto-docs]"
    ↓
git push
```

---

## Project layout

```
~/Projects/tools/
├── agent.py          # Core agent (Python)
├── post-commit       # Hook template (copied into each repo)
├── install.sh        # Installs / removes the hook
├── start-server.sh   # Starts the llama.cpp server
└── README.md         # This file
```

---

## Requirements

| Requirement | Notes |
|---|---|
| Python 3.8+ | `python3 --version` |
| `requests` | `pip3 install requests` |
| Git | 2.x+ |
| llama.cpp built | `~/llama.cpp/build/bin/llama-server` |
| Gemma 4 E2B Q4_K_M | `~/llama.cpp/mymodels/gemma-4-E2B-it-Q4_K_M.gguf` |

---

## Quick start

### 1 — Install the hook in all your projects

```bash
cd ~/Projects/tools
chmod +x install.sh start-server.sh post-commit
./install.sh
```

To install in a single repo only:

```bash
./install.sh ~/Projects/pi-dash
```

### 2 — Start the llama.cpp server

**Foreground** (see output directly):
```bash
./start-server.sh
```

**Background** (runs silently, survives terminal close):
```bash
./start-server.sh --bg
```

Stop the background server:
```bash
./start-server.sh --stop
```

### 3 — Commit as usual

```bash
cd ~/Projects/pi-dash
# … edit some code …
git add .
git commit -m "feat: add temperature sensor"
```

AutoDocs will fire in the background. A few seconds later:

```
✅  AutoDocs: README updated and committed.
```

---

## Configuration

All settings live at the top of `agent.py`:

| Variable | Default | Description |
|---|---|---|
| `LLAMA_URL` | `http://127.0.0.1:8080/v1/chat/completions` | llama.cpp server endpoint |
| `MAX_TOKENS` | `4096` | Max tokens the LLM may produce |
| `TEMPERATURE` | `0.2` | Lower = more conservative edits |
| `MIN_DIFF_LINES` | `5` | Skip diffs smaller than this |
| `AUTO_DOCS_TAG` | `[auto-docs]` | Infinite-loop guard tag |
| `CODE_EXTENSIONS` | *(set)* | File types that trigger the agent |
| `REQUEST_TIMEOUT` | `120 s` | Abort LLM call after this |

---

## Infinite-loop protection

Auto-doc commits contain `[auto-docs]` in their message. The agent checks the latest commit message first and **immediately exits** if it finds that tag, so it never triggers itself.

The hook also passes `--no-verify` when creating the docs commit, which prevents hooks from running on it.

---

## Logs

```bash
tail -f ~/.autodocs.log          # agent activity
tail -f ~/.autodocs-server.log   # llama.cpp server (background mode)
```

---

## Removing the hook

```bash
# From all repos
./install.sh --remove

# From one repo
./install.sh --remove ~/Projects/pi-dash
```

---

## Tech stack

| Component | Choice |
|---|---|
| LLM runtime | llama.cpp |
| Model | Google Gemma 4 E2B (Q4_K_M) |
| Trigger | Git `post-commit` hook |
| Language | Python 3 |
| Privacy | 100% local — no data leaves your machine |
