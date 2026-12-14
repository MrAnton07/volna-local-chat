"""Local launcher. Own only the services we start."""

import os
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
HOME = Path(os.getenv("VOLNA_HOME", ROOT / ".runtime")).resolve()
OLLAMA = "http://127.0.0.1:11434"
API = "http://127.0.0.1:8000"
UI = "http://127.0.0.1:8501"
children = []
STOP = ROOT / "data" / "stop.request"


def responds(url):
    try:
        return httpx.get(url, timeout=1, trust_env=False).is_success
    except httpx.HTTPError:
        return False


def start(command, url, env):
    proc = subprocess.Popen(command, cwd=ROOT, env=env)
    children.append(proc)
    for _ in range(100):
        if proc.poll() is not None:
            raise SystemExit(f"Сервис остановился: {command[0]}")
        if responds(url):
            return
        time.sleep(0.25)
    raise SystemExit(f"Сервис не ответил: {url}")


def main():
    if responds(API + "/config") and responds(UI + "/_stcore/health"):
        print("Чат уже запущен", UI)
        if "--no-browser" not in sys.argv:
            webbrowser.open(UI)
        return
    for port in (8000, 8501):
        with socket.socket() as test:
            if test.connect_ex(("127.0.0.1", port)) == 0:
                raise SystemExit(f"Порт {port} занят.")
    STOP.parent.mkdir(exist_ok=True)
    STOP.unlink(missing_ok=True)
    env = dict(
        os.environ,
        OLLAMA_HOST=OLLAMA,
        OLLAMA_CONTEXT_LENGTH=os.getenv("NUM_CTX", "16384"),
        API_URL=API,
        OLLAMA_NO_CLOUD="1",
        OLLAMA_NUM_PARALLEL="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    if not env.get("LLM_BASE_URL"):
        portable = HOME / "runtime" / "ollama.exe"
        ollama = str(portable) if portable.exists() else shutil.which("ollama")
        if portable.exists():
            env.update(OLLAMA_MODELS=str(HOME / "models"), USERPROFILE=str(HOME))
        if not responds(OLLAMA + "/api/tags"):
            if not ollama:
                raise SystemExit(
                    "Установите Ollama с https://ollama.com/download и перезапустите чат."
                )
            start([ollama, "serve"], OLLAMA + "/api/tags", env)
        tags = httpx.get(OLLAMA + "/api/tags", trust_env=False).json()["models"]
        local = [m["name"] for m in tags if not m.get("remote_host") and "cloud" not in m["name"]]
        model = env.get("MODEL", "qwen2.5:1.5b")
        if model not in local:
            if not ollama:
                raise SystemExit(f"Загрузите модель через ollama pull {model}")
            subprocess.run([ollama, "pull", model], env=env, check=True)
    python = sys.executable
    start(
        [python, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", "8000"],
        API + "/health",
        env,
    )
    start(
        [python, "-m", "streamlit", "run", "ui/app.py", "--server.port=8501"],
        UI + "/_stcore/health",
        env,
    )
    print(f"Чат {UI}   API {API}/docs   Для остановки нажмите Ctrl+C", flush=True)
    if "--no-browser" not in sys.argv:
        webbrowser.open(UI)
    while all(p.poll() is None for p in children):
        if STOP.exists():
            STOP.unlink()
            return
        time.sleep(1)
    raise SystemExit("Один из сервисов завершил работу.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    finally:
        for child in reversed(children):
            if child.poll() is None:
                if os.name == "nt":
                    # Windows venv launchers and Ollama both spawn child processes.
                    subprocess.run(
                        ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        check=False,
                    )
                else:
                    child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
