"""Stands in for Claude's command line in tests. FAKE_CLAUDE names a JSON file with the steps to take."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

TICK = "import sys,time\nfor _ in range(300):\n    open(sys.argv[1],'a').write('x'); time.sleep(0.1)"


def say(**message):
    print(json.dumps(message), flush=True)


def engine(*args):
    script = Path(__file__).resolve().parents[2] / "scripts" / "jobinthebag.py"
    return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, check=False)


def scout():
    """The loop of the scout skill, for a home with no mail and no jobs."""
    while True:
        r = engine("next", "--json")
        action = json.loads(r.stdout) if r.returncode == 0 else {"action": "refused"}
        if action["action"] in ("done", "refused"):
            return
        engine("submit", str(action["id"]), "--json", "{}")


def main():
    if sys.argv[1:3] == ["auth", "status"]:
        print(json.dumps({"loggedIn": True, "authMethod": "claude.ai"}))
        return 0
    plan = json.loads(Path(os.environ["FAKE_CLAUDE"]).read_text(encoding="utf-8"))
    sys.stdin.read()
    for step, value in plan:
        if step == "say":
            say(**value)
        elif step == "init":
            say(type="system", subtype="init", skills=value, slash_commands=value)
        elif step == "engine":
            engine(*value)
        elif step == "scout":
            scout()
        elif step == "child":
            subprocess.Popen([sys.executable, "-c", TICK, value])
        elif step == "error":
            print(value, file=sys.stderr, flush=True)
        elif step == "write":
            Path(value[0]).write_text(value[1], encoding="utf-8")
        elif step == "wait":
            time.sleep(value)
        elif step == "exit":
            return value
    return 0


if __name__ == "__main__":
    sys.exit(main())
