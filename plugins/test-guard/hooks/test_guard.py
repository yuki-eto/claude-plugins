#!/usr/bin/env python3
"""guard.py のテーブル駆動テスト。

実行:
  python3 -m unittest discover -s plugins/test-guard/hooks -p 'test_*.py'
"""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guard  # noqa: E402

GUARD_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard.py")

# (command, テストのコマンドか)
DETECT_CASES = [
    # --- 当たる ---
    ("jest", True),
    ("vitest run", True),
    ("node_modules/.bin/jest", True),
    ("./node_modules/.bin/vitest", True),
    ("npx jest", True),
    ("npx vitest run", True),
    ("bunx vitest", True),
    ("pnpm exec jest", True),
    ("pnpm dlx vitest", True),
    ("yarn jest", True),
    ("npm exec jest", True),
    ("node --test", True),
    ("node --test src/", True),
    ("node --test=foo", True),
    ("node --test-concurrency=1 --test", True),
    ("npm test", True),
    ("npm t", True),
    ("npm run test", True),
    ("npm run test:unit", True),
    ("pnpm test", True),
    ("pnpm test:e2e", True),
    ("pnpm run test", True),
    ("yarn test", True),
    ("bun test", True),
    ("bun run test:unit", True),
    ("cd app && pnpm test", True),
    ("TZ=x pnpm test", True),
    ("FOO=1 BAR=2 npx jest", True),
    ("timeout 600 npx jest", True),
    ("time pnpm test", True),
    ("nice -n 10 pnpm test", True),
    ("nohup pnpm test", True),
    ("env FOO=1 pnpm test", True),
    ("command npx jest", True),
    ("mise exec node@24 -- pnpm test", True),
    ("echo start; npx jest --ci", True),
    ("echo \"a && b\" && pnpm test", True),
    ("pnpm test 2>&1 | tail -20", True),
    ("(cd app && pnpm test)", True),
    # --- 当たらない ---
    ("grep jest file", False),
    ("cat jest.config.js", False),
    ("git commit -m \"fix jest\"", False),
    ("git commit -m \"a && jest\"", False),
    ("echo vitest", False),
    ("echo \"x && pnpm test\"", False),
    ("ls node_modules/.bin/jest", False),
    ("pnpm install", False),
    ("pnpm run build", False),
    ("npm run lint", False),
    ("node script.mjs --testing", False),
    ("node --test-concurrency=1 script.mjs", False),
    ("node script.mjs", False),
    ("npx prettier --write .", False),
    ("pnpm exec tsc", False),
    ("mise exec node@24 -- pnpm build", False),
    ("ls", False),
    ("", False),
]

# 自分 (pid 100) の祖先: 100 <- 90 (bash) <- 80 (claude)
PS_BASE = [
    "    1     0 /sbin/launchd",
    "   80     1 claude",
    "   90    80 /bin/zsh -c npx jest --ci",
    "  100    90 python3 /path/guard.py",
]


def ps(*extra):
    return PS_BASE + list(extra)


# (追加の ps 行, 見つかる pid の一覧)
MUTEX_CASES = [
    ([], []),
    (["  200     1 node /app/node_modules/jest-worker/build/workers/processChild.js"], [200]),
    (["  201     1 node /app/node_modules/.bin/jest --ci"], [201]),
    (["  202     1 /app/node_modules/.bin/jest"], [202]),
    (["  203     1 node (vitest 1)"], [203]),
    (["  204     1 node /app/node_modules/vitest/vitest.mjs run"], [204]),
    (["  205     1 node --test src/a.test.js"], [205]),
    (["  206     1 grep jest file"], []),
    (["  207     1 node server.js"], []),
    (["  208     1 node script.mjs --testing"], []),
    (["  209     1 vim jest.config.js"], []),
    # 自分の祖先ではない兄弟（95 は 80 の子だが 100 の祖先ではない）は当たる
    (["   95    80 node --test sibling"], [95]),
    (["  210     1 node (vitest 1)", "  211     1 node (vitest 2)"], [210, 211]),
]


def fake_cwd(pid):
    return f"/work/{pid}"


class DetectTest(unittest.TestCase):
    def test_table(self):
        for command, expected in DETECT_CASES:
            with self.subTest(command=command):
                self.assertEqual(bool(guard.find_test_segments(command)), expected)

    def test_segment_split_respects_quotes(self):
        self.assertEqual(len(guard.split_segments('echo "a && b" && ls')), 2)
        self.assertEqual(len(guard.split_segments("echo 'a; b'")), 1)
        self.assertEqual(len(guard.split_segments("a 2>&1 | b")), 2)


class MutexTest(unittest.TestCase):
    def test_table(self):
        for extra, expected in MUTEX_CASES:
            with self.subTest(extra=extra):
                found = guard.find_running_tests(ps(*extra), 100)
                self.assertEqual(sorted(pid for pid, _ in found), expected)

    def test_ancestors_excluded(self):
        lines = [
            "   80     1 node --test ancestor",
            "   90    80 node (vitest 1)",
            "  100    90 python3 guard.py",
            "  300     1 node --test other",
        ]
        found = guard.find_running_tests(lines, 100)
        self.assertEqual([pid for pid, _ in found], [300])

    def test_busy_denies_with_details(self):
        lines = ps("  201     1 node /app/node_modules/.bin/jest --ci")
        reason = guard.evaluate("pnpm test", ps_lines_fn=lambda: lines, self_pid=100, cwd_of=fake_cwd)
        self.assertIn("201", reason)
        self.assertIn("/work/201", reason)
        self.assertIn("kill", reason)

    def test_report_limited_to_three(self):
        lines = ps(*[f"  {300 + i}     1 node (vitest {i})" for i in range(5)])
        reason = guard.evaluate("pnpm test", ps_lines_fn=lambda: lines, self_pid=100, cwd_of=fake_cwd)
        self.assertEqual(reason.count("- pid "), 3)

    def test_non_test_command_skips_ps(self):
        def boom():
            raise AssertionError("ps must not be read")

        self.assertIsNone(guard.evaluate("ls -la", ps_lines_fn=boom, self_pid=100))

    def test_ps_failure_is_fail_open(self):
        def fail():
            raise OSError("no ps")

        self.assertIsNone(guard.evaluate("pnpm test", ps_lines_fn=fail, self_pid=100))


class WorkerTest(unittest.TestCase):
    # (command, deny か)
    CASES = [
        ("npx jest", True),
        ("jest --ci", True),
        ("pnpm exec jest src/a.test.ts", True),
        ("TZ=x npx jest", True),
        ("npx jest --maxWorkers=2", False),
        ("npx jest --maxWorkers 2", False),
        ("npx jest -w 2", False),
        ("pnpm exec jest -i", False),
        ("jest --runInBand", False),
        ("pnpm test", False),
        ("npm run test:unit", False),
        ("npx vitest run", False),
        ("node --test", False),
    ]

    def test_table(self):
        for command, deny in self.CASES:
            with self.subTest(command=command):
                reason = guard.evaluate(command, ps_lines_fn=lambda: PS_BASE, self_pid=100)
                self.assertEqual(reason is not None, deny, reason)

    def test_example_in_reason(self):
        reason = guard.evaluate("npx jest src/a.test.ts", ps_lines_fn=lambda: PS_BASE, self_pid=100)
        self.assertIn("npx jest --maxWorkers=50% src/a.test.ts", reason)

    def test_mutex_comes_first(self):
        lines = ps("  201     1 node (vitest 1)")
        reason = guard.evaluate("npx jest", ps_lines_fn=lambda: lines, self_pid=100, cwd_of=fake_cwd)
        self.assertIn("別のテスト", reason)


class MainTest(unittest.TestCase):
    def run_hook(self, stdin_text, env=None):
        full_env = dict(os.environ)
        full_env.pop(guard.DISABLE_ENV, None)
        if env:
            full_env.update(env)
        return subprocess.run(
            [sys.executable, GUARD_PATH],
            input=stdin_text,
            capture_output=True,
            text=True,
            env=full_env,
        )

    @staticmethod
    def payload(command, tool="Bash"):
        return json.dumps({"tool_name": tool, "tool_input": {"command": command}, "cwd": "/tmp"})

    def test_output_shape(self):
        # ps の結果に依らず、出力は「空」か「deny の JSON」のどちらか
        proc = self.run_hook(self.payload("npx jest"))
        self.assertEqual(proc.returncode, 0)
        if proc.stdout:
            out = json.loads(proc.stdout)["hookSpecificOutput"]
            self.assertEqual(out["hookEventName"], "PreToolUse")
            self.assertEqual(out["permissionDecision"], "deny")
            self.assertTrue(out["permissionDecisionReason"])
        # worker 指定なしの jest は、動いているテストが無くても deny になる。あれば別の理由で deny
        else:
            self.fail("npx jest は必ず deny になるはず")

    def test_non_test_has_no_output(self):
        proc = self.run_hook(self.payload("ls -la"))
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")

    def test_other_tool_ignored(self):
        proc = self.run_hook(self.payload("npx jest", tool="Edit"))
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")

    def test_malformed_json(self):
        proc = self.run_hook("not json")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")

    def test_disable_env(self):
        proc = self.run_hook(self.payload("npx jest"), env={guard.DISABLE_ENV: "1"})
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")


if __name__ == "__main__":
    unittest.main()
