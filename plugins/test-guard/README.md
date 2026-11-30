# test-guard

Claude が Bash でテストを流すとき、重いテストが同時に複数動いてマシンが重くなるのを防ぐプラグイン。

Bash ツールの PreToolUse フックでコマンド文字列を解析し、テストのコマンドなら次の 2 つを確かめます。判定は決定的で、LLM は使いません。

## 何をするか

| 対象 | 動き |
| --- | --- |
| 1 つずつにする | テストのコマンドを流すとき、`ps` で動いているテストを探し、1 つでもあれば deny する。pid・コマンドの先頭 80 字（最大 3 件）・作業フォルダ（取れたとき）を理由に添える |
| jest の worker | jest を直に呼ぶコマンドに `--maxWorkers`・`-w`・`--runInBand`・`-i` が無ければ deny し、`--maxWorkers=50%` を付けた例を理由に添える |

### テストのコマンドとみなすもの

コマンドを `&&` `||` `;` `|` 改行で分け（引用符の中では分けない）、先頭の環境変数の代入とラッパー（`env`・`time`・`timeout`・`nice`・`nohup`・`command`・`mise exec … --`）を外した語で判定します。

- `jest` / `vitest`（`node_modules/.bin/jest` なども）
- `npx` / `bunx` / `pnpm exec` / `pnpm dlx` / `yarn` / `npm exec` の後ろが jest / vitest
- `node --test`（`--test` と `--test=…`。`--test-concurrency=1` だけでは当たらない）
- `npm` / `pnpm` / `yarn` / `bun` の `test`・`t`・`test:<何か>`、`run test`・`run test:<何か>`

`grep jest file`・`git commit -m "fix jest"`・`pnpm run build` などは対象外です。

### 動いているテストとみなすもの

コマンドラインに `jest-worker` を含む / jest・vitest の実行 / `node (vitest 1)` 形の vitest worker / `node --test`。hook 自身と、その祖先のプロセスは除きます。

## 止められたときの Claude の動き

- 別のテストが動いているとき: 終わるのを待ってから流し直す。自分が起動したテストなら終わりを待つ。待てない・心当たりが無いときはユーザーに確かめる（勝手に kill しない）。
- jest に worker の指定が無いとき: 理由の例のとおり `--maxWorkers=50%` を付けて流し直す。

## 無効化

環境変数 `TEST_GUARD_DISABLE=1` を設定すると、フックは何も判定しません。`settings.json` の `env` に書きます。

```json
{
  "env": { "TEST_GUARD_DISABLE": "1" }
}
```

## 効かないもの

- `npm test` などで package.json の script から jest が動く形の worker 数。script の中身は見分けられないため、worker の判定の対象外（1 つずつにする判定は効く）。
- テストを中で起こすスクリプト（ゲートなど）の中の重なり。コマンド文字列からは見えない。
- 人が端末で流すテスト。止めることはしない。動いているものとして検出するだけ。

## updatedInput を使わない理由

コマンドに `--maxWorkers` を足して書き換える（`updatedInput`）には、`permissionDecision` を `"allow"` にして返す必要があります。`allow` を返すと、本来出る許可の確認を飛ばしてしまいます。そのため書き換えず、deny で理由と例を返して Claude に直させます。

## ファイル構成

```
plugins/test-guard/
├── .claude-plugin/plugin.json
├── hooks/
│   ├── hooks.json        # PreToolUse(Bash) → guard.py
│   ├── guard.py          # 判定本体（python3 標準ライブラリのみ、fail-open）
│   └── test_guard.py     # テーブル駆動テスト
└── README.md
```

解析や `ps` に失敗した場合は fail-open（何も出力せず exit 0）です。止める理由が無いときも何も出力しません（allow は返さない）。

## テスト

```bash
python3 -m unittest discover -s plugins/test-guard/hooks -p 'test_*.py'
```

フック単体を手で試す場合:

```bash
echo '{"tool_name":"Bash","tool_input":{"command":"npx jest"}}' | python3 plugins/test-guard/hooks/guard.py
```

## インストール

```
/plugin marketplace update yuki-eto-plugins
/plugin install test-guard@yuki-eto-plugins
```

マーケットプレイスが未登録なら、先に `claude plugin marketplace add yuki-eto/claude-plugins` を実行します。ローカルで試す場合は `claude --plugin-dir ./plugins/test-guard` で起動し、`/hooks` で登録を確認してください。
