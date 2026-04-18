from pathlib import Path
import subprocess
import time
import json

ROOT = Path(r"D:\AIGameDeveloper\TheSurvivors_work")
TASK_FILE = ROOT / "automation" / "tasks" / "next-task.txt"
STATE_FILE = ROOT / "automation" / "state" / "loop-state.json"
REPORT_FILE = ROOT / "reports" / "latest-test-summary.txt"
LOG_FILE = ROOT / "automation" / "state" / "last-run.txt"


def run_command(cmd, cwd=ROOT):
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        text=True,
        capture_output=True,
        shell=True,
        encoding="utf-8",
        errors="replace"
    )


def read_text(path: Path, default=""):
    if path.exists():
        return path.read_text(encoding="utf-8", errors="ignore")
    return default


def write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"iteration": 0, "failures": 0}


def save_state(state):
    write_text(STATE_FILE, json.dumps(state, indent=2))


def run_one_iteration():
    state = load_state()
    state["iteration"] += 1
    save_state(state)

    task_text = read_text(TASK_FILE).strip()
    if not task_text:
        write_text(LOG_FILE, "No task found.\n")
        return

    prompt_file = ROOT / "automation" / "tasks" / "current-task.txt"
    write_text(prompt_file, task_text)

    cmd = f'opencode run < "{prompt_file}"'
    result = run_command(cmd)

    log = []
    log.append(f"Iteration: {state['iteration']}")
    log.append("=== OpenCode STDOUT ===")
    log.append(result.stdout)
    log.append("=== OpenCode STDERR ===")
    log.append(result.stderr)

    summary = read_text(REPORT_FILE, "No test summary found.")
    log.append("=== Test Summary ===")
    log.append(summary)

    write_text(LOG_FILE, "\n".join(log))

    if "EditMode exit: 0" in summary:
        state["failures"] = 0

        commit_result = run_command(r'cmd /c automation\scripts\auto-commit.bat')
        log.append("=== Auto Commit STDOUT ===")
        log.append(commit_result.stdout)
        log.append("=== Auto Commit STDERR ===")
        log.append(commit_result.stderr)
    else:
        state["failures"] += 1

    save_state(state)

    if state["failures"] >= 3:
        raise RuntimeError("Stopped after 3 consecutive failures.")


if __name__ == "__main__":
    try:
        run_one_iteration()
        print("One iteration finished.")
    except Exception as e:
        write_text(LOG_FILE, f"Loop crashed:\n{e}\n")
        print(f"Loop crashed: {e}")