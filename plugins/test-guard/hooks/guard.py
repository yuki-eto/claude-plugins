#!/usr/bin/env python3
"""test-guard: PreToolUse hook for the Bash tool.

重いテスト（jest / vitest / node --test / npm test 系）が同時に複数動いてマシンが
重くなるのを防ぐ。

1. テストのコマンドを流すとき、すでに別のテストが動いていれば deny する（1 つずつにする）。
2. jest を直に呼ぶコマンドに worker 数の指定が無ければ deny し、付けて流し直させる。

- 判定は決定的（LLM は使わない）。標準ライブラリのみ。
- 止める理由が無い場合は何も出力せず exit 0（allow は返さない）。
- 解析や ps に失敗した場合も fail-open（何も出力せず exit 0）。

出力形式:
  {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                          "permissionDecision": "deny",
                          "permissionDecisionReason": "..."}}
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from typing import Optional

DISABLE_ENV = "TEST_GUARD_DISABLE"
MAX_REPORT = 3
CMD_HEAD_LEN = 80

ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
TEST_SCRIPT_RE = re.compile(r"^(test|t|test:.+)$")
RUNNERS = {"jest", "vitest"}
SCRIPT_EXT_RE = re.compile(r"\.(mjs|cjs|js)$")
LEADING_KEYWORDS = {"then", "do", "else", "if", "while", "until", "!", "{", "(", "time"}
WORKER_FLAGS = {"-w", "-i", "--runInBand", "--maxWorkers"}


# ---------------------------------------------------------------------------
# コマンドの解析
# ---------------------------------------------------------------------------


def split_segments(command: str) -> list[str]:
    """引用符の外にある && || ; | & 改行でセグメントに分ける。"""
    segments: list[str] = []
    buf: list[str] = []
    quote: Optional[str] = None
    i = 0
    n = len(command)
    while i < n:
        c = command[i]
        if quote:
            buf.append(c)
            if c == "\\" and quote == '"' and i + 1 < n:
                buf.append(command[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c == "\\" and i + 1 < n:
            buf.append(c)
            buf.append(command[i + 1])
            i += 1
        elif c in "'\"":
            quote = c
            buf.append(c)
        elif c in ";|\n":
            segments.append("".join(buf))
            buf = []
            if c in "|" and i + 1 < n and command[i + 1] == "|":
                i += 1
        elif c == "&":
            prev = command[i - 1] if i > 0 else ""
            nxt = command[i + 1] if i + 1 < n else ""
            if prev in "<>" or nxt == ">":
                buf.append(c)
            else:
                segments.append("".join(buf))
                buf = []
                if nxt == "&":
                    i += 1
        else:
            buf.append(c)
        i += 1
    segments.append("".join(buf))
    return segments


def _skip_options(words: list[str], value_flags: set[str]) -> list[str]:
    i = 0
    while i < len(words) and words[i].startswith("-") and words[i] != "--":
        if words[i] in value_flags and i + 1 < len(words):
            i += 1
        i += 1
    if i < len(words) and words[i] == "--":
        i += 1
    return words[i:]


def strip_wrappers(words: list[str]) -> list[str]:
    """先頭の環境変数の代入とラッパー（env / time / timeout / nice / nohup / command / mise exec）を外す。"""
    while words:
        w = words[0]
        if ASSIGNMENT_RE.match(w) or w in LEADING_KEYWORDS:
            words = words[1:]
        elif w == "env":
            rest = _skip_options(words[1:], {"-u", "-C", "-S"})
            while rest and ASSIGNMENT_RE.match(rest[0]):
                rest = rest[1:]
            words = rest
        elif w in ("nohup", "command"):
            words = _skip_options(words[1:], set())
        elif w == "nice":
            words = _skip_options(words[1:], {"-n"})
        elif w == "timeout":
            rest = _skip_options(words[1:], {"-k", "-s"})
            words = rest[1:] if rest else []
        elif w == "mise" and len(words) > 1 and words[1] in ("exec", "x"):
            if "--" not in words:
                return []
            words = words[words.index("--") + 1 :]
        else:
            break
    return words


def _runner_name(word: str) -> Optional[str]:
    name = SCRIPT_EXT_RE.sub("", os.path.basename(word))
    return name if name in RUNNERS else None


def classify(words: list[str]):
    """テストのコマンドなら (kind, runner_index) を返す。kind は "jest"（jest を直に呼ぶ）か "test"。"""
    if not words:
        return None
    cmd = os.path.basename(words[0])
    rest = words[1:]

    if cmd in RUNNERS:
        return ("jest" if cmd == "jest" else "test", 0)

    if cmd in ("npx", "bunx", "pnpm", "yarn", "npm"):
        offset = 1
        if cmd == "pnpm" and rest and rest[0] in ("exec", "dlx"):
            offset = 2
            rest = rest[1:]
        elif cmd == "npm" and rest and rest[0] == "exec":
            offset = 2
            rest = rest[1:]
        elif cmd == "yarn" and rest and rest[0] == "exec":
            offset = 2
            rest = rest[1:]
        elif cmd in ("pnpm", "npm"):
            rest = None
        if rest is not None:
            for i, w in enumerate(rest):
                if w == "--" or w.startswith("-"):
                    continue
                name = _runner_name(w)
                if name:
                    return ("jest" if name == "jest" else "test", offset + i)
                break
            if cmd in ("npx", "bunx") or offset == 2:
                return None
        # fallthrough: npm / pnpm / yarn のスクリプト実行

    if cmd == "node":
        for w in rest:
            if w == "--test" or w.startswith("--test="):
                return ("test", 0)
        return None

    if cmd in ("npm", "pnpm", "yarn", "bun"):
        args = [w for w in words[1:] if not w.startswith("-")]
        if not args:
            return None
        if TEST_SCRIPT_RE.match(args[0]):
            return ("test", 0)
        if args[0] in ("run", "run-script") and len(args) > 1 and TEST_SCRIPT_RE.match(args[1]):
            return ("test", 0)
    return None


def find_test_segments(command: str) -> list[tuple[str, int, list[str]]]:
    """コマンドの中のテストのセグメントを (kind, runner_index, words) で返す。"""
    found = []
    for seg in split_segments(command):
        try:
            words = shlex.split(seg.strip().lstrip("({ \t").rstrip(")} \t"), comments=False)
        except ValueError:
            continue
        words = strip_wrappers(words)
        hit = classify(words)
        if hit:
            found.append((hit[0], hit[1], words))
    return found


def has_worker_flag(words: list[str], runner_index: int) -> bool:
    for w in words[runner_index + 1 :]:
        if w in WORKER_FLAGS or w.startswith("--maxWorkers=") or w.startswith("-w="):
            return True
        if re.fullmatch(r"-w\d+", w):
            return True
    return False


# ---------------------------------------------------------------------------
# 動いているテストの検出
# ---------------------------------------------------------------------------


def read_ps() -> list[str]:
    """ps の行（"pid ppid command"）を返す。失敗したら例外を投げる。"""
    out = subprocess.run(
        ["ps", "-ax", "-o", "pid=,ppid=,command="],
        capture_output=True,
        text=True,
        timeout=3,
        check=True,
    ).stdout
    return out.splitlines()


def parse_ps(lines: list[str]) -> list[tuple[int, int, str]]:
    rows = []
    for line in lines:
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        try:
            rows.append((int(parts[0]), int(parts[1]), parts[2]))
        except ValueError:
            continue
    return rows


def is_test_process(cmdline: str) -> bool:
    if "jest-worker" in cmdline:
        return True
    tokens = cmdline.split()
    if not tokens:
        return False
    head = os.path.basename(tokens[0])
    if _runner_name(head):
        return True
    if head != "node":
        return False
    args = tokens[1:]
    if args and re.match(r"^\(vitest\b", args[0]):
        return True
    for t in args:
        if t == "--test" or t.startswith("--test="):
            return True
    for t in args:
        if t.startswith("-"):
            continue
        return bool(_runner_name(t))
    return False


def find_running_tests(lines: list[str], self_pid: int) -> list[tuple[int, str]]:
    rows = parse_ps(lines)
    ppid_of = {pid: ppid for pid, ppid, _ in rows}
    excluded = {self_pid}
    cur = self_pid
    while cur in ppid_of and ppid_of[cur] not in excluded and ppid_of[cur] > 0:
        cur = ppid_of[cur]
        excluded.add(cur)
    return [(pid, cmd) for pid, _, cmd in rows if pid not in excluded and is_test_process(cmd)]


def process_cwd(pid: int) -> Optional[str]:
    try:
        out = subprocess.run(
            ["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
            capture_output=True,
            text=True,
            timeout=1,
        ).stdout
    except Exception:
        return None
    for line in out.splitlines():
        if line.startswith("n"):
            return line[1:]
    return None


# ---------------------------------------------------------------------------
# 判定
# ---------------------------------------------------------------------------


def busy_reason(running: list[tuple[int, str]], cwd_of=process_cwd) -> str:
    lines = []
    for pid, cmd in running[:MAX_REPORT]:
        head = cmd[:CMD_HEAD_LEN]
        cwd = cwd_of(pid)
        lines.append(f"- pid {pid}: {head}" + (f"（作業フォルダ: {cwd}）" if cwd else ""))
    more = f"\n（ほか {len(running) - MAX_REPORT} 件）" if len(running) > MAX_REPORT else ""
    return (
        "別のテストがすでに動いているため、このテストは流さない（重いテストを同時に動かさない）。\n"
        + "\n".join(lines)
        + more
        + "\n終わるのを待ってから流し直す。自分が起動したテストなら終わりを待つ。"
        "待てない・心当たりが無いときはユーザーに確かめる（勝手に kill しない）。"
    )


def worker_reason(words: list[str], runner_index: int) -> str:
    fixed = words[: runner_index + 1] + ["--maxWorkers=50%"] + words[runner_index + 1 :]
    example = " ".join(shlex.quote(w) for w in fixed)
    return (
        "jest の並列の worker の数を絞るため、`--maxWorkers=50%` を付けて流し直す。"
        f"（例: {example}）"
    )


def evaluate(command: str, ps_lines_fn=read_ps, self_pid: Optional[int] = None, cwd_of=process_cwd) -> Optional[str]:
    """止める理由を返す。止めないなら None。"""
    segments = find_test_segments(command)
    if not segments:
        return None

    try:
        lines = ps_lines_fn()
    except Exception:
        lines = []
    running = find_running_tests(lines, self_pid if self_pid is not None else os.getpid())
    if running:
        return busy_reason(running, cwd_of)

    for kind, idx, words in segments:
        if kind == "jest" and not has_worker_flag(words, idx):
            return worker_reason(words, idx)
    return None


def main() -> int:
    if os.environ.get(DISABLE_ENV) == "1":
        return 0
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "Bash":
            return 0
        command = (data.get("tool_input") or {}).get("command")
        if not isinstance(command, str) or not command:
            return 0
        reason = evaluate(command)
    except Exception:
        return 0
    if reason:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason,
                    }
                },
                ensure_ascii=False,
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
