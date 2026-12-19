"""The temp sweep: files in RAM that nothing cleans until a reboot.

/tmp and $XDG_RUNTIME_DIR are tmpfs, so every byte in them is held in memory or
swap. systemd-tmpfiles empties /tmp only of what was left untouched for 10 days,
and the runtime dir goes only at logout. A laptop that only ever sleeps keeps:

- scratchpads and task output of Claude sessions that ended (/tmp/claude-UID)
- the log folder of every Omarchy shell that was restarted (quickshell/by-id)
- caches that tools unpack into /tmp

What may go, checked again just before each delete:

- it belongs to this user and is a plain file or folder: never a link, socket,
  pipe or mount, and nothing inside it lives on another filesystem
- nothing touched it for SWEEP_IDLE_SECONDS. That is the newest mtime or ctime of
  anything inside; ctime counts because an unpacked archive keeps old mtimes
- no process uses it: none has its working folder there, runs a program from
  there, holds a file there open, or maps one
- in /tmp, outside the Claude folder, only folders and files of at least
  SWEEP_MIN_BYTES with no socket or pipe inside. Small things cost no memory,
  and sockets mean a program still talks through them
- a Claude folder named after a running session stays
- a shell's log folder goes only when that shell's process is gone
"""

import os
import shutil
import stat

from . import state as st

SWEEP_EVERY_SECONDS = 6 * 3600
SWEEP_IDLE_SECONDS = 2 * 24 * 3600
SHELL_IDLE_SECONDS = 3600
SWEEP_MIN_BYTES = 50 * 1024 ** 2
DELETED = " (deleted)"


def _list(path):
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def paths_in_use(env):
    """Every path a process of this user has as cwd or exe, holds open, or maps."""
    used = set()
    for name in _list(env.proc):
        if not name.isdigit():
            continue
        base = os.path.join(env.proc, name)
        links = [os.path.join(base, "cwd"), os.path.join(base, "exe")]
        links.extend(os.path.join(base, "fd", fd) for fd in _list(os.path.join(base, "fd")))
        for link in links:
            try:
                target = os.readlink(link)
            except OSError:
                continue
            if target.startswith("/"):
                used.add(target.removesuffix(DELETED))
        try:
            with open(os.path.join(base, "maps"), encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    parts = line.rstrip("\n").split(None, 5)
                    if len(parts) == 6 and parts[5].startswith("/"):
                        used.add(parts[5].removesuffix(DELETED))
        except OSError:
            pass
    return used


def _in_use(path, used):
    prefix = path + "/"
    return any(u == path or u.startswith(prefix) for u in used)


def _measure(path, dev):
    """(bytes held, newest change, has a socket or pipe, reaches another filesystem). Never follows links."""
    held, newest, special, other_fs = 0, 0.0, False, False
    stack = [path]
    while stack:
        p = stack.pop()
        try:
            s = os.lstat(p)
        except OSError:
            continue
        held += s.st_blocks * 512
        newest = max(newest, s.st_mtime, s.st_ctime)
        if s.st_dev != dev:
            other_fs = True
            continue
        if stat.S_ISSOCK(s.st_mode) or stat.S_ISFIFO(s.st_mode) or stat.S_ISCHR(s.st_mode) or stat.S_ISBLK(s.st_mode):
            special = True
        elif stat.S_ISDIR(s.st_mode):
            stack.extend(os.path.join(p, n) for n in _list(p))
    return held, newest, special, other_fs


def _live_shells(env):
    """by-id folders whose shell process still runs, from quickshell's by-pid links."""
    by_pid = os.path.join(env.runtime_dir, "quickshell", "by-pid")
    live = set()
    for name in _list(by_pid):
        if name.isdigit() and os.path.isdir(os.path.join(env.proc, name)):
            try:
                live.add(os.path.basename(os.readlink(os.path.join(by_pid, name)).rstrip("/")))
            except OSError:
                pass
    return live


def candidates(env):
    """(kind, path) of everything the sweep looks at. Nothing is judged here."""
    out = []
    claude_name = "claude-%d" % env.uid
    claude = os.path.join(env.tmp_dir, claude_name)
    for top in _list(claude):
        path = os.path.join(claude, top)
        if os.path.isdir(path) and not os.path.islink(path):
            # A folder per project, then one per session or scratchpad: those are the units.
            out.extend(("claude", os.path.join(path, n)) for n in _list(path))
        else:
            out.append(("claude", path))
    for name in _list(env.tmp_dir):
        if not name.startswith(".") and name != claude_name:
            out.append(("tmp", os.path.join(env.tmp_dir, name)))
    by_id = os.path.join(env.runtime_dir, "quickshell", "by-id")
    out.extend(("shell", os.path.join(by_id, n)) for n in _list(by_id))
    return out


def judge(env, kind, path, used, live_ids, live_shells, now):
    """(bytes held, None) when it may go, else (bytes held, why it stays)."""
    try:
        s = os.lstat(path)
        parent = os.lstat(os.path.dirname(path))
    except OSError:
        return 0, "gone"
    if s.st_uid != env.uid:
        return 0, "not yours"
    if not (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode)):
        return 0, "not a file or folder"
    if s.st_dev != parent.st_dev:
        return 0, "a mount"
    held, newest, special, other_fs = _measure(path, s.st_dev)
    if other_fs:
        return held, "holds a mount"
    if kind == "claude" and os.path.basename(path) in live_ids:
        return held, "session running"
    if kind == "shell":
        if os.path.basename(path) in live_shells:
            return held, "shell running"
        if now - newest < SHELL_IDLE_SECONDS:
            return held, "recent"
    else:
        if special:
            return held, "has a socket or pipe"
        if kind == "tmp" and held < SWEEP_MIN_BYTES:
            return held, "small"
        if now - newest < SWEEP_IDLE_SECONDS:
            return held, "recent"
    if _in_use(path, used):
        return held, "in use"
    return held, None


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def _drop_dead_links(env):
    by_pid = os.path.join(env.runtime_dir, "quickshell", "by-pid")
    for name in _list(by_pid):
        link = os.path.join(by_pid, name)
        if os.path.islink(link) and not os.path.exists(link):
            try:
                os.unlink(link)
            except OSError:
                pass


def sweep(env, live_ids, dry_run=False):
    now = env.wall()
    used = paths_in_use(env)
    live_shells = _live_shells(env)
    removed, failed = [], []
    for kind, path in candidates(env):
        held, why = judge(env, kind, path, used, live_ids, live_shells, now)
        if why is not None:
            continue
        if not dry_run:
            try:
                _remove(path)
            except OSError as e:
                failed.append({"kind": kind, "path": path, "bytes": held, "error": e.strerror or str(e)})
                continue
        removed.append({"kind": kind, "path": path, "bytes": held})
    if not dry_run:
        _drop_dead_links(env)
    freed = sum(r["bytes"] for r in removed)
    result = {"ok": not failed, "dryRun": dry_run, "freedBytes": freed, "removed": removed, "failed": failed}
    if removed and not dry_run:
        st.append_history({"at": now, "event": "sweep", "freedBytes": freed, "count": len(removed),
                           "paths": [r["path"] for r in removed], "failed": len(failed)})
    return result


def due(now):
    data = st.read_json(st.state_file("sweep.json"), {})
    last = data.get("lastRun") if isinstance(data, dict) else None
    # A clock set back (last in the future) must not stop sweeps for good.
    return isinstance(last, bool) or not isinstance(last, (int, float)) or not 0 <= now - last < SWEEP_EVERY_SECONDS


def mark_run(now):
    st.write_json(st.state_file("sweep.json"), {"lastRun": now})
