# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository Overview

Claude Code のプラグインマーケットプレイス `yuki-eto-plugins` のリポジトリ。

- `.claude-plugin/marketplace.json` — マーケットプレイスの定義。収録プラグインの一覧を持つ。
- `plugins/<name>/` — 各プラグインの実体。`.claude-plugin/plugin.json` をマニフェストとして持ち、必要に応じて `agents/` `commands/` `skills/` `hooks/` を置く。

収録プラグイン:

- `model-routing` — Opus 司令塔 + Fable エスカレーションのモデル振り分け構成。`coder` / `explorer` / `reviewer` / `advisor` の 4 エージェントと、メイン会話に委譲ポリシーを注入する SessionStart の `hooks/session_context.py` を提供する。委譲ポリシーの正本は `session_context.py` の `POLICY`。委譲ルールやエージェントを変えたら `POLICY` と `README.md` の委譲フローを合わせ、`hooks/test_session_context.py` を通す。
- `no-shell-edit` — フックのみのプラグイン。PreToolUse(Bash) で `hooks/guard.py` がコマンドを解析し、Bash をエディタ代わりに使う操作（単一ファイルへの `sed -i`、ファイルへのリダイレクト、インライン python の書き込み等）を deny して Edit / Write に誘導する。複数ファイルの一括 `sed -i` は許可、`patch` / `git apply` は ask。判定ロジックを変えたら `hooks/test_guard.py` にケースを追加する。
- `test-guard` — フックのみのプラグイン。PreToolUse(Bash) で `hooks/guard.py` がテストのコマンド（jest / vitest / `node --test` / `npm test` 系）を見分け、別のテストが `ps` で動いていれば deny して 1 つずつにし、jest を直に呼ぶコマンドに worker 数の指定（`--maxWorkers` / `-w` / `--runInBand` / `-i`）が無ければ deny して付け直させる。また、1 つのコマンドの中でテストと別の重い処理（lint・型検査・ビルドなど）が `&` で同時に動くなら deny する。`updatedInput` は許可の確認を飛ばすため使わない。`TEST_GUARD_DISABLE=1` で無効。判定ロジックを変えたら `hooks/test_guard.py` にケースを追加する。
- `godot-csharp` — Godot 4.x (.NET/C#) 向け。`skills/godot-csharp-playbook/`（SKILL.md + `references/` の各章 + `templates/` の雛形）、`skills/godot-agent-driving/`、`commands/godot-new-project.md`、PreToolUse(Bash) の `hooks/dotnet_flags.py`（Godot プロジェクトで `dotnet build` / `test` にサンドボックス用フラグが無いと additionalContext で警告。`dotnet test` に `--no-build` が無い場合も警告。deny はしない）。判定ロジックを変えたら `hooks/test_dotnet_flags.py` にケースを追加する。章を追加・改名したら SKILL.md の表とリンクを更新する。
- `marp-slides` — Marp でのスライド作成向け。天野由貴「情報デザインを意識したスライド作成入門 第3版」（CC BY-SA 4.0）の原則を Marp に落とし込む。`skills/marp-slide-design/`（SKILL.md + `references/` の各章 + `templates/` のテーマ `info-design`・雛形デッキ）、`commands/marp-new-deck.md`・`commands/marp-review.md`、`scripts/lint_deck.py`（デッキの機械的な違反を検出する。hook ではなく `/marp-review` から呼ぶ）。判定ロジックを変えたら `scripts/test_lint_deck.py` にケースを追加する。テーマの色・クラス・サイズを変えたら `references/marp-implementation.md` と `templates/deck.md` を合わせ、雛形が lint を通ることを確認する。
- `tech-notes` — 作業中に得た技術的な知見を匿名化して `~/tech-notes` に記録する。`skills/note/SKILL.md` のみのプラグイン。記録先のルール（書き方・匿名化・置き場所）は `~/tech-notes/CLAUDE.md` 側に持ち、スキルには複製せず「読んで従え」と指示するだけにする。
- `session-title` — フックのみのプラグイン。UserPromptSubmit の `hooks/title_prefix.py` が `sessionTitle` を返し、セッション名の先頭に `[リポジトリ名]`（worktree でも本体のリポジトリ名。リポジトリ外・Desktop のフォルダ未選択時は `[global]`）を付ける。判定ロジックを変えたら `hooks/test_title_prefix.py` にケースを追加する。
- `critical-thinking` — コマンドのみのプラグイン。`commands/quiz.md`（`/quiz`）が差分から変更レポート（変更の要約・暗黙の決定と前提・テストが確かめていないこと）とクイズを出し、回答を採点する。ファイルは変更しない。

このリポジトリ自身の作業でも、ファイルの作成・変更は Edit / Write ツールで行う（シェルのリダイレクトや `sed -i` は使わない）。

## Validation

変更後は必ず実行する。

```bash
claude plugin validate .
claude plugin validate ./plugins/model-routing
claude plugin validate ./plugins/no-shell-edit
claude plugin validate ./plugins/test-guard
claude plugin validate ./plugins/godot-csharp
claude plugin validate ./plugins/marp-slides
claude plugin validate ./plugins/tech-notes
claude plugin validate ./plugins/session-title
claude plugin validate ./plugins/critical-thinking
python3 -m unittest discover -s plugins/model-routing/hooks -p 'test_*.py'
python3 -m unittest discover -s plugins/no-shell-edit/hooks -p 'test_*.py'
python3 -m unittest discover -s plugins/test-guard/hooks -p 'test_*.py'
python3 -m unittest discover -s plugins/godot-csharp/hooks -p 'test_*.py'
python3 -m unittest discover -s plugins/marp-slides/scripts -p 'test_*.py'
python3 -m unittest discover -s plugins/session-title/hooks -p 'test_*.py'
python3 plugins/marp-slides/scripts/lint_deck.py plugins/marp-slides/skills/marp-slide-design/templates/deck.md --theme plugins/marp-slides/skills/marp-slide-design/templates/theme.css
```

## Adding a Plugin

1. `plugins/<name>/` を作成し、`plugins/<name>/.claude-plugin/plugin.json` に `name` / `version` / `description` を書く。
2. `.claude-plugin/marketplace.json` の `plugins` 配列に `name` / `source`（`./plugins/<name>`）/ `description` を追加する。
3. `claude plugin validate .` と `claude plugin validate ./plugins/<name>` で検証する。
