#!/usr/bin/env python3
"""
AutoDocs Agent — local AI documentation updater.
Triggered by a git post-commit hook.

The agent owns the full llama.cpp server lifecycle:
  start server → wait until ready → call LLM → kill server
The GPU is only occupied for the duration of the LLM call.
"""

import os
import sys
import subprocess
import signal
import time
import requests
import json
import logging
from pathlib import Path

# ── llama.cpp server config ───────────────────────────────────────────────────
LLAMA_BIN   = Path.home() / "llama.cpp/build/bin/llama-server"
MODEL_PATH  = Path.home() / "llama.cpp/mymodels/gemma-4-E2B-it-Q4_K_M.gguf"
MMPROJ_PATH = Path.home() / "llama.cpp/mymodels/mmproj-F16.gguf"
HOST        = "127.0.0.1"
PORT        = 8080
GPU_LAYERS  = 99
CTX_SIZE    = 8192

LLAMA_URL            = f"http://{HOST}:{PORT}/v1/chat/completions"
HEALTH_URL           = f"http://{HOST}:{PORT}/health"
SERVER_READY_TIMEOUT = 120   # seconds to wait for the server to become ready
HEALTH_POLL_INTERVAL = 1.0   # seconds between health checks

# ── LLM generation config ─────────────────────────────────────────────────────
MODEL_NAME      = "gemma-4-E2B"   # label only — llama-server ignores it
MAX_TOKENS      = 4096
TEMPERATURE     = 0.2
REQUEST_TIMEOUT = 180             # seconds for the actual LLM HTTP call

# ── Agent behaviour ───────────────────────────────────────────────────────────
AUTO_DOCS_TAG   = "[auto-docs]"   # infinite-loop guard
MIN_DIFF_LINES  = 5               # skip diffs smaller than this
CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".rs", ".c", ".cpp",
    ".h", ".java", ".kt", ".swift", ".rb", ".php", ".sh", ".yaml",
    ".yml", ".toml", ".json", ".env.example",
}

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_FILE = Path.home() / ".autodocs.log"
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("autodocs")

# ── Desktop notifications ─────────────────────────────────────────────────────

def notify(title: str, body: str, urgency: str = "normal") -> None:
    """Fire a notify-send notification; silently no-ops if the tool is absent."""
    try:
        subprocess.run(
            ["notify-send", "-u", urgency, title, body],
            check=False,
            timeout=5,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass  # notify-send not installed or timed out — not a fatal error

# ── Server lifecycle ──────────────────────────────────────────────────────────

def _build_server_cmd() -> list[str]:
    cmd = [
        str(LLAMA_BIN),
        "-m", str(MODEL_PATH),
        "--host", HOST,
        "--port", str(PORT),
        "-ngl", str(GPU_LAYERS),
        "--ctx-size", str(CTX_SIZE),
        "--log-disable",
    ]
    if MMPROJ_PATH.exists():
        cmd += ["--mmproj", str(MMPROJ_PATH)]
    return cmd


def _wait_until_ready(timeout: float) -> bool:
    """Poll /health until the server responds 200 or timeout is reached."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = requests.get(HEALTH_URL, timeout=2)
            if r.status_code == 200:
                return True
        except requests.exceptions.RequestException:
            pass
        time.sleep(HEALTH_POLL_INTERVAL)
    return False


def start_server() -> subprocess.Popen:
    """Spawn llama-server and block until it is ready to accept requests."""
    if not LLAMA_BIN.exists():
        raise RuntimeError(f"llama-server binary not found: {LLAMA_BIN}")
    if not MODEL_PATH.exists():
        raise RuntimeError(f"Model not found: {MODEL_PATH}")

    log.info("Starting llama.cpp server…")
    proc = subprocess.Popen(
        _build_server_cmd(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        # Own process group so we can kill it cleanly even if it spawns children
        start_new_session=True,
    )

    log.info(f"Server PID {proc.pid} — waiting for /health…")
    if not _wait_until_ready(SERVER_READY_TIMEOUT):
        proc.kill()
        raise RuntimeError(
            f"llama-server did not become ready within {SERVER_READY_TIMEOUT}s"
        )

    log.info("Server is ready.")
    return proc


def stop_server(proc: subprocess.Popen) -> None:
    """Terminate the server process group and wait for it to exit."""
    if proc.poll() is not None:
        return  # already exited
    log.info(f"Stopping llama.cpp server (PID {proc.pid})…")
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    log.info("Server stopped.")

# ── Git helpers ───────────────────────────────────────────────────────────────

def git(*args: str, cwd: Path) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def get_last_commit_message(repo: Path) -> str:
    return git("log", "-1", "--pretty=%s", cwd=repo)


def get_diff(repo: Path) -> str:
    """Diff HEAD vs HEAD~1; fall back to full tree on the very first commit."""
    try:
        return git("diff", "HEAD~1", "HEAD", cwd=repo)
    except RuntimeError:
        empty = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
        return git("diff", empty, "HEAD", cwd=repo)


def is_meaningful_diff(diff: str) -> bool:
    lines = diff.splitlines()
    changed_lines = [
        l for l in lines
        if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))
    ]
    changed_files = [
        l[len("diff --git a/"):].split()[0]
        for l in lines if l.startswith("diff --git")
    ]
    has_code = any(Path(f).suffix in CODE_EXTENSIONS for f in changed_files)
    return has_code and len(changed_lines) >= MIN_DIFF_LINES


def get_readme(repo: Path) -> str:
    for name in ("README.md", "readme.md", "Readme.md"):
        p = repo / name
        if p.exists():
            return p.read_text(encoding="utf-8")
    return ""


def write_readme(repo: Path, content: str) -> None:
    (repo / "README.md").write_text(content, encoding="utf-8")


def make_docs_commit(repo: Path) -> None:
    git("add", "README.md", cwd=repo)
    git(
        "commit", "-m", f"docs: update README {AUTO_DOCS_TAG}",
        "--no-verify",   # prevent the hook from firing on our own commit
        cwd=repo,
    )


def push(repo: Path) -> None:
    try:
        git("push", cwd=repo)
        log.info("Pushed to remote.")
    except RuntimeError as e:
        log.warning(f"Push skipped (no remote configured?): {e}")

# ── LLM call ─────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are an expert technical writer maintaining a project README.md.
Your job is to update the README to reflect the latest code changes described
in the git diff you receive.

Rules:
- Return ONLY the full updated README.md content, nothing else.
- Preserve existing structure, headings, and formatting.
- Update only the sections genuinely affected by the diff.
- Do NOT add sections for features not present in the diff.
- Do NOT remove sections unrelated to the diff.
- Do NOT invent or hallucinate functionality.
- Keep the tone and style consistent with the existing README.
- If no meaningful documentation update is needed, return the original README unchanged.
"""


def call_llm(diff: str, readme: str, project_name: str) -> str:
    user_message = (
        f"Project: {project_name}\n\n"
        f"--- GIT DIFF ---\n{diff[:12000]}\n\n"
        f"--- CURRENT README.md ---\n{readme[:8000]}\n\n"
        "Update the README.md to reflect the changes shown in the diff.\n"
        "Return ONLY the updated README.md content."
    )

    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": user_message},
        ],
        "max_tokens":  MAX_TOKENS,
        "temperature": TEMPERATURE,
    }

    resp = requests.post(
        LLAMA_URL,
        headers={"Content-Type": "application/json"},
        data=json.dumps(payload),
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()

# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    # Resolve repo root — git sets GIT_DIR to the .git/ folder
    repo = Path(os.environ.get("GIT_DIR", ".")).resolve()
    if repo.name == ".git":
        repo = repo.parent

    log.info(f"AutoDocs triggered in: {repo}")

    # ── Infinite-loop guard ──
    last_msg = get_last_commit_message(repo)
    if AUTO_DOCS_TAG in last_msg:
        log.info("Skipping — last commit is an auto-docs commit.")
        return

    # ── Evaluate diff BEFORE touching the GPU ──
    try:
        diff = get_diff(repo)
    except RuntimeError as e:
        log.error(f"Could not get diff: {e}")
        return

    if not diff:
        log.info("Empty diff — nothing to do.")
        return

    if not is_meaningful_diff(diff):
        log.info("Diff is trivial or docs-only — skipping.")
        return

    readme = get_readme(repo)
    if not readme:
        log.info("No README.md found — will create a stub.")
        readme = f"# {repo.name}\n\n> Documentation generated automatically by AutoDocs.\n"

    # ── Start server → call LLM → stop server ──────────────────────────────
    # The server is guaranteed to be stopped even if the LLM call raises.
    server_proc = None
    try:
        server_proc = start_server()

        log.info(f"Calling LLM for project '{repo.name}'…")
        updated = call_llm(diff, readme, repo.name)

    except Exception as e:
        log.error(f"LLM stage failed: {e}")
        print(f"\n⚠️  AutoDocs: {e}\n", file=sys.stderr)
        notify("AutoDocs ❌ Failed", str(e), urgency="critical")
        return
    finally:
        if server_proc is not None:
            stop_server(server_proc)

    # ── Sanity checks ──
    if len(updated) < 20:
        log.warning("LLM returned suspiciously short content — aborting.")
        return

    if updated.strip() == readme.strip():
        log.info("README unchanged — no commit needed.")
        return

    # ── Write, commit, push ──
    write_readme(repo, updated)
    log.info("README.md updated.")

    try:
        make_docs_commit(repo)
        log.info("Docs commit created.")
    except RuntimeError as e:
        log.error(f"Could not create docs commit: {e}")
        return

    push(repo)
    notify("AutoDocs ✅ Done", f"{repo.name}: README updated and pushed.")
    print("\n✅  AutoDocs: README updated and committed.\n")


if __name__ == "__main__":
    main()
