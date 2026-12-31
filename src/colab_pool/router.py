"""Automatic multi-account failover, cooldown engine, and session routing for google-colab-cli."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

DEFAULT_BASE_DIR = Path.home() / ".colab-accounts"
SESSION_SCOPED_CMDS = {
    "exec", "upload", "download", "ls", "edit", "install",
    "status", "log", "stop", "ssh", "repl", "drivemount",
}
FAILOVER_CMDS = {"run", "new"}
GLOBAL_VALUE_OPTS = {"--client-oauth-config", "-c", "--config", "--auth"}

AUTH_PATTERNS = re.compile(
    r"invalid_grant|token.*expired|unauthenticated|401\b|not authorized|re-?authenticate|credentials.*invalid",
    re.IGNORECASE,
)
QUOTA_PATTERNS = re.compile(
    r"quota|rate[\s_-]*limit|too many|usage limit|compute unit|insufficient|"
    r"cannot connect to gpu|no gpu|resource_exhausted|limit reached|"
    r"max(?:imum)?.*session|active assignments|429\b|403\b|permission denied|"
    r"exceeded|subscription|entitlement|requires colab pro|pro or pro\+|"
    r"backend(?:s)? unavailable|no backends|could not allocate|allocation failed|"
    r"assignment failed|cannot assign|over capacity|high demand|"
    r"temporarily unavailable|cannot assign a backend|unavailable right now",
    re.IGNORECASE,
)
LOCAL_USAGE_PATTERNS = re.compile(
    r"No such option:|Missing argument|Missing option|Invalid value for|"
    r"Got unexpected extra argument|No such command|"
    r"Try '.*--help' for help|Path '.*' does not exist",
    re.IGNORECASE,
)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def get_base_dir() -> Path:
    return Path(os.environ.get("COLAB_ACCOUNTS_DIR", str(DEFAULT_BASE_DIR))).expanduser()


def get_colab_bin() -> str:
    return os.environ.get("COLAB_BIN") or shutil.which("colab") or "colab"


def get_cooldown_seconds() -> tuple[int, int, int]:
    return (
        int(os.environ.get("COLAB_COOLDOWN_QUOTA", "3600")),
        int(os.environ.get("COLAB_COOLDOWN_AUTH", "21600")),
        int(os.environ.get("COLAB_COOLDOWN_ERR", "300")),
    )


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def log(msg: str) -> None:
    print(f"[colab-pool] {msg}", file=sys.stderr, flush=True)


def ensure_base_dir(base_dir: Path | None = None) -> Path:
    bd = base_dir or get_base_dir()
    bd.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(bd, 0o700)
    except OSError:
        pass
    return bd


def load_json(path: Path) -> dict:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def save_json(path: Path, data: dict) -> None:
    bd = ensure_base_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(bd))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.write("\n")
        try:
            os.chmod(tmp_name, 0o600)
        except OSError:
            pass
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def get_default_profile(base_dir: Path | None = None) -> str:
    f = (base_dir or get_base_dir()) / "default"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    return ""


def set_default_profile(name: str, base_dir: Path | None = None) -> None:
    bd = ensure_base_dir(base_dir)
    default_file = bd / "default"
    fd, tmp_name = tempfile.mkstemp(prefix="default.", dir=str(bd))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(name + "\n")
        try:
            os.chmod(tmp_name, 0o600)
        except OSError:
            pass
        os.replace(tmp_name, default_file)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def is_logged_in(name: str, base_dir: Path | None = None) -> bool:
    bd = base_dir or get_base_dir()
    kf = bd / name / "xdg_data" / "python_keyring" / "keyring_pass.cfg"
    if not kf.is_file() or kf.stat().st_size == 0:
        return False
    try:
        text = kf.read_text(encoding="utf-8", errors="ignore")
        return bool(re.search(r"oauth(_5f)token|google(_2D|-)colab(_2D|-)cli", text))
    except OSError:
        return False


def profile_sort_key(name: str, default: str) -> tuple:
    is_def = 0 if name == default else 1
    if name.startswith("pro"):
        tier = 0
    elif name.startswith("free"):
        tier = 2
    else:
        tier = 1
    m = re.match(r"^([a-zA-Z._-]+?)(\d+)$", name)
    nat = (m.group(1), int(m.group(2)), name) if m else (name, 0, name)
    return (is_def, tier, nat)


def list_logged_in_profiles(base_dir: Path | None = None) -> list[str]:
    bd = base_dir or get_base_dir()
    if not bd.exists():
        return []
    default = get_default_profile(bd)
    profiles = [
        d.name for d in bd.iterdir()
        if d.is_dir() and is_logged_in(d.name, bd)
    ]
    profiles.sort(key=lambda n: profile_sort_key(n, default))
    return profiles


def prune_cooldowns(cooldowns: dict, now: float | None = None) -> dict:
    ts = time.time() if now is None else now
    return {
        k: v for k, v in cooldowns.items()
        if isinstance(v, dict) and float(v.get("until", 0)) > ts
    }


def set_cooldown(profile: str, seconds: int, reason: str, base_dir: Path | None = None) -> None:
    bd = base_dir or get_base_dir()
    cd_file = bd / "cooldowns.json"
    cd = prune_cooldowns(load_json(cd_file))
    now = time.time()
    cd[profile] = {"until": round(now + seconds, 1), "reason": reason, "set_at": round(now, 1)}
    save_json(cd_file, cd)


def clear_cooldown(profile: str | None = None, base_dir: Path | None = None) -> None:
    bd = base_dir or get_base_dir()
    cd_file = bd / "cooldowns.json"
    if profile is None:
        save_json(cd_file, {})
        return
    cd = load_json(cd_file)
    if profile in cd:
        del cd[profile]
        save_json(cd_file, cd)


def fmt_remaining(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    if s >= 3600:
        h, rem = divmod(s, 3600)
        return f"{h}h{rem // 60:02d}m"
    if s >= 60:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s}s"


def parse_subcommand_and_session(args: list[str]) -> tuple[str | None, str | None, bool, bool]:
    i = 0
    subcmd = None
    has_help = False
    while i < len(args):
        a = args[i]
        if a == "--":
            break
        if a in ("-h", "--help"):
            has_help = True
            i += 1
            continue
        if a in GLOBAL_VALUE_OPTS:
            i += 2
            continue
        if a.startswith("--") and "=" in a:
            i += 1
            continue
        if a.startswith("-"):
            i += 1
            continue
        subcmd = a
        i += 1
        break

    session_name = None
    has_keep = False
    j = i
    while j < len(args):
        a = args[j]
        if a == "--":
            break
        if a in ("-h", "--help"):
            has_help = True
            j += 1
            continue
        if a == "--keep":
            has_keep = True
            j += 1
            continue
        if a in ("-s", "--session") and j + 1 < len(args):
            session_name = args[j + 1]
            j += 2
            continue
        if a.startswith("--session="):
            session_name = a.split("=", 1)[1]
            j += 1
            continue
        if a in ("--gpu", "--tpu", "--timeout", "--env") and j + 1 < len(args):
            j += 2
            continue
        if a.startswith(("--gpu=", "--tpu=", "--timeout=", "--env=")):
            j += 1
            continue
        if subcmd == "run" and not a.startswith("-"):
            break
        j += 1

    return subcmd, session_name, has_keep, has_help


def profile_env(profile: str, base_dir: Path | None = None) -> dict[str, str]:
    bd = base_dir or get_base_dir()
    pdir = bd / profile
    (pdir / "home" / ".config" / "colab-cli").mkdir(parents=True, exist_ok=True)
    (pdir / "xdg_data" / "python_keyring").mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["HOME"] = str(pdir / "home")
    env["XDG_CONFIG_HOME"] = str(pdir / "home" / ".config")
    env["XDG_DATA_HOME"] = str(pdir / "xdg_data")
    env["PYTHON_KEYRING_BACKEND"] = "keyrings.alt.file.PlaintextKeyring"
    env.setdefault("PYTHONUNBUFFERED", "1")
    return env


def classify_failure(output: str) -> tuple[str, int]:
    cd_quota, cd_auth, cd_err = get_cooldown_seconds()
    clean = strip_ansi(output)
    if AUTH_PATTERNS.search(clean):
        return ("auth", cd_auth)
    if QUOTA_PATTERNS.search(clean):
        return ("quota/limit", cd_quota)
    return ("error", cd_err)


def is_local_usage_error(returncode: int, output: str) -> bool:
    clean = strip_ansi(output)
    if LOCAL_USAGE_PATTERNS.search(clean):
        return True
    if returncode == 2 and "Usage:" in clean:
        return True
    return False


def run_once(profile: str, args: list[str], capture_limit: int = 65536) -> tuple[int, str, bool]:
    env = profile_env(profile)
    cmd = [get_colab_bin(), *args]
    captured: list[str] = []
    captured_len = 0
    cap_lock = threading.Lock()
    interrupted = False

    def record(chunk: str) -> None:
        nonlocal captured_len
        with cap_lock:
            captured.append(chunk)
            captured_len += len(chunk)
            while captured_len > capture_limit and len(captured) > 1:
                captured_len -= len(captured.pop(0))

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        errors="replace",
    )

    def handle_sig(signum, _frame):
        nonlocal interrupted
        interrupted = True
        try:
            proc.send_signal(signum)
        except OSError:
            pass

    old_int = signal.signal(signal.SIGINT, handle_sig)
    old_term = signal.signal(signal.SIGTERM, handle_sig)

    def pump(stream, out):
        try:
            for line in iter(stream.readline, ""):
                out.write(line)
                out.flush()
                record(line)
        finally:
            stream.close()

    t_out = threading.Thread(target=pump, args=(proc.stdout, sys.stdout), daemon=True)
    t_err = threading.Thread(target=pump, args=(proc.stderr, sys.stderr), daemon=True)
    t_out.start()
    t_err.start()

    try:
        rc = proc.wait()
        t_out.join(timeout=5)
        t_err.join(timeout=5)
    finally:
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)

    return rc, "".join(captured), interrupted


def record_session_owner(session_name: str, profile: str, base_dir: Path | None = None) -> None:
    bd = base_dir or get_base_dir()
    sfile = bd / "sessions.json"
    sessions = load_json(sfile)
    sessions[session_name] = profile
    save_json(sfile, sessions)


def remove_session_owner(session_name: str, base_dir: Path | None = None) -> None:
    bd = base_dir or get_base_dir()
    sfile = bd / "sessions.json"
    sessions = load_json(sfile)
    if session_name in sessions:
        del sessions[session_name]
        save_json(sfile, sessions)


def build_candidate_list(base_dir: Path | None = None, now: float | None = None) -> list[str]:
    bd = base_dir or get_base_dir()
    profiles = list_logged_in_profiles(bd)
    if not profiles:
        return []
    cd_file = bd / "cooldowns.json"
    ts = time.time() if now is None else now
    cd = prune_cooldowns(load_json(cd_file), now=ts)
    save_json(cd_file, cd)

    ready = [p for p in profiles if p not in cd]
    cooled = sorted(
        (p for p in profiles if p in cd),
        key=lambda p: float(cd[p].get("until", ts)),
    )
    if not ready and cooled:
        soonest = cooled[0]
        rem = float(cd[soonest].get("until", ts)) - ts
        log(f"All accounts are in cooldown; retrying from soonest ({soonest}, expires in {fmt_remaining(rem)})")
    return ready + cooled


def cmd_run_failover(args: list[str], force_failover: bool = False) -> int:
    no_failover = os.environ.get("COLAB_NO_FAILOVER") == "1"
    cleaned_args = []
    for a in args:
        if a == "--no-failover":
            no_failover = True
        else:
            cleaned_args.append(a)
    args = cleaned_args

    subcmd, session_name, has_keep, has_help = parse_subcommand_and_session(args)
    default_prof = get_default_profile()
    if has_help or (not default_prof and not list_logged_in_profiles()):
        target = default_prof or "pro1"
        os.execvpe(get_colab_bin(), [get_colab_bin(), *args], profile_env(target))

    if subcmd in SESSION_SCOPED_CMDS and not force_failover:
        sessions = load_json(get_base_dir() / "sessions.json")
        owner = sessions.get(session_name) if session_name else None
        if owner and is_logged_in(owner):
            if owner != default_prof:
                log(f"Routing session '{session_name}' to profile '{owner}'")
            rc, _out, _intr = run_once(owner, args)
            if subcmd == "stop" and rc == 0 and session_name:
                remove_session_owner(session_name)
            return rc
        target = default_prof if (default_prof and is_logged_in(default_prof)) else (list_logged_in_profiles() or [default_prof])[0]
        rc, _out, _intr = run_once(target, args)
        if subcmd == "stop" and rc == 0 and session_name:
            remove_session_owner(session_name)
        return rc

    should_failover = force_failover or (not no_failover and subcmd in FAILOVER_CMDS)
    if not should_failover:
        target = default_prof if default_prof else (list_logged_in_profiles() or ["pro1"])[0]
        rc, _out, _intr = run_once(target, args)
        return rc

    candidates = build_candidate_list()
    if not candidates:
        log("No logged-in profiles found.")
        return 1

    if subcmd == "run":
        for idx, a in enumerate(args):
            if a == "run":
                j = idx + 1
                while j < len(args):
                    tok = args[j]
                    if tok == "--":
                        j += 1
                        break
                    if tok in ("-s", "--session", "--tpu", "--gpu", "--timeout", "--env"):
                        j += 2
                        continue
                    if tok.startswith("-"):
                        j += 1
                        continue
                    if not Path(tok).exists():
                        log(f"Local script not found: {tok} (aborting without failover)")
                        return 2
                    break
                break

    attempts: list[tuple[str, int, str]] = []
    for idx, profile in enumerate(candidates):
        if idx == 0:
            if profile != default_prof:
                log(f"Default '{default_prof or 'none'}' unavailable/in cooldown; starting with '{profile}'")
        else:
            log(f"Switching to next account: '{profile}' ({idx + 1}/{len(candidates)})...")

        rc, out, interrupted = run_once(profile, args)
        if interrupted:
            log(f"Interrupted by user on '{profile}'; stopping without failover.")
            return rc if rc != 0 else 130

        if rc == 0:
            clear_cooldown(profile)
            if profile != get_default_profile():
                set_default_profile(profile)
                log(f"Succeeded on '{profile}' (default switched to '{profile}')")
            elif idx > 0:
                log(f"Succeeded on '{profile}'")
            if session_name and (subcmd == "new" or (subcmd == "run" and has_keep)):
                record_session_owner(session_name, profile)
            return 0

        if is_local_usage_error(rc, out):
            log(f"Local CLI/usage error on '{profile}' (exit {rc}); aborting without failover.")
            return rc

        reason, cd_secs = classify_failure(out)
        set_cooldown(profile, cd_secs, reason)
        attempts.append((profile, rc, reason))
        log(f"'{profile}' failed (exit {rc}, reason: {reason}, cooldown {fmt_remaining(cd_secs)}).")

    log("All accounts failed:")
    for prof, rc, reason in attempts:
        log(f"  - {prof}: exit {rc} ({reason})")
    return attempts[-1][1] if attempts else 1


def main() -> int:
    if len(sys.argv) < 2:
        log("Usage: colab-pool <run|auto|cooldowns|reset-cooldown|sessions-map|is-cooled|list> [args...]")
        return 1

    action = sys.argv[1]
    rest = sys.argv[2:]

    if action == "run":
        return cmd_run_failover(rest, force_failover=False)
    if action == "auto":
        return cmd_run_failover(rest, force_failover=True)
    if action == "list":
        profiles = list_logged_in_profiles()
        default = get_default_profile()
        cd = prune_cooldowns(load_json(get_base_dir() / "cooldowns.json"))
        now = time.time()
        if not profiles:
            print("No logged-in profiles found.")
            return 0
        for p in profiles:
            mark = "*" if p == default else " "
            info = cd.get(p)
            state = f"cooldown {fmt_remaining(float(info['until']) - now)} ({info.get('reason', 'error')})" if info else "ready"
            print(f"{mark} {p:<14} {state}")
        return 0
    if action == "cooldowns":
        cd_file = get_base_dir() / "cooldowns.json"
        cd = prune_cooldowns(load_json(cd_file))
        save_json(cd_file, cd)
        if not cd:
            print("No active cooldowns.")
        else:
            now = time.time()
            for k in sorted(cd):
                rem = float(cd[k].get("until", now)) - now
                print(f"  {k:<12} {fmt_remaining(rem):<10} {cd[k].get('reason', 'error')}")
        return 0
    if action == "reset-cooldown":
        target = rest[0] if rest else None
        clear_cooldown(target)
        print(f"Cleared cooldown for: {target or 'ALL profiles'}")
        return 0
    if action == "sessions-map":
        s = load_json(get_base_dir() / "sessions.json")
        if not s:
            print("No tracked sessions.")
        else:
            for k in sorted(s):
                print(f"  {k} -> {s[k]}")
        return 0
    if action == "is-cooled":
        if not rest:
            return 1
        cd = prune_cooldowns(load_json(get_base_dir() / "cooldowns.json"))
        info = cd.get(rest[0])
        if not info:
            return 1
        rem = float(info.get("until", time.time())) - time.time()
        print(f"{fmt_remaining(rem)} ({info.get('reason', 'error')})")
        return 0

    log(f"Unknown action: {action}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
