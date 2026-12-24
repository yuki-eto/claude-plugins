# test-guard

Claude が Bash でテストを流すとき、重いテストが同時に複数動いてマシンが重くなるのを防ぐプラグイン。

Bash ツールの PreToolUse フックでコマンド文字列を解析し、次の 3 つを確かめます。判定は決定的で、LLM は使いません。

## 何をするか

| 対象 | 動き |
| --- | --- |
| 1 つずつにする | テストのコマンドを流すとき、`ps` で動いているテストを探し、1 つでもあれば deny する。pid・コマンドの先頭 80 字（最大 3 件）・作業フォルダ（取れたとき）を理由に添える |
| jest の worker | jest を直に呼ぶコマンドに `--maxWorkers`・`-w`・`--runInBand`・`-i` が無ければ deny し、`--maxWorkers=50%` を付けた例を理由に添える |
| コマンドの中の並列 | 1 つのコマンドの中で、テストと別の重い処理（別のテストも含む）が `&` で同時に動くなら deny し、順に流す例を理由に添える。この判定は `ps` を読む前に行う |

### テストのコマンドとみなすもの

コマンドを `&&` `||` `;` `|` 改行で分け（引用符の中では分けない）、先頭の環境変数の代入とラッパー（`env`・`time`・`timeout`・`nice`・`nohup`・`command`・`mise exec … --`）を外した語で判定します。

- `jest` / `vitest`（`node_modules/.bin/jest` なども）
- `npx` / `bunx` / `pnpm exec` / `pnpm dlx` / `yarn` / `npm exec` の後ろが jest / vitest
- `node --test`（`--test` と `--test=…`。`--test-concurrency=1` だけでは当たらない）
- `npm` / `pnpm` / `yarn` / `bun` の `test`・`t`・`test:<何か>`、`run test`・`run test:<何か>`
- 上の形でパッケージマネージャーのオプションが挟まるもの（`pnpm --filter web test`、`npm --prefix app test`、`pnpm -C app exec jest` など）

`grep jest file`・`git commit -m "fix jest"`・`pnpm run build` などは対象外です。

### 動いているテストとみなすもの

コマンドラインに `jest-worker` を含む / jest・vitest の実行 / `node (vitest 1)` 形の vitest worker / `node --test`。hook 自身と、その祖先のプロセスは除きます。

### 重い処理とみなすもの（並列の判定）

上のテストのコマンドに加えて、次のものを数えます。

- `eslint`、`tsc`（`--watch`・`-w` 付きは除く）、`next build`、`vite build`、`cdk synth`（`node_modules/.bin/tsc` なども）
- `npx` / `bunx` / `pnpm exec` / `pnpm dlx` / `yarn exec` / `npm exec` / `bun x`、または `pnpm tsc`・`yarn eslint` の形で呼ぶ上の処理
- `npm` / `pnpm` / `yarn` / `bun` のスクリプト `lint`・`typecheck`・`type-check`・`build`・`synth`（`:<何か>` 付きも。`run` の有無は問わない。`pnpm --filter web lint` も当たる）

`pnpm dev`・`next dev`・`vite`・`cdk deploy`・`sleep` など、`--watch` を付けて常駐させるものは数えません（`build:watch` のようなスクリプト名は数えます）。

同時に動くかは、`&`・`wait`・`( )`・`{ }`・`$( )` を読んで判定します。引用符の中（`"$( )"` は除く）・コメント・ヒアドキュメントの本文は見ません。

| 止まる形 | 通る形 |
| --- | --- |
| `pnpm lint & pnpm test & wait` | `pnpm lint && pnpm test` |
| `(pnpm lint) & (pnpm test) & wait` | `pnpm lint & wait; pnpm test` |
| `pnpm test a & pnpm test b` | `pnpm lint; sleep 1 & pnpm test` |
| `(pnpm lint &); pnpm test` | `pnpm dev & pnpm test` |
| `pnpm lint & (wait); pnpm test` | `pnpm lint & pnpm exec tsc & wait`（テストを含まない） |

## 止められたときの Claude の動き

- 別のテストが動いているとき: 終わるのを待ってから流し直す。自分が起動したテストなら終わりを待つ。待てない・心当たりが無いときはユーザーに確かめる（勝手に kill しない）。
- jest に worker の指定が無いとき: 理由の例のとおり `--maxWorkers=50%` を付けて流し直す。
- コマンドの中でテストが並列になるとき: `pnpm lint && pnpm test` のように 1 つずつ順に流す形に直す（前が失敗しても続けるなら `;` でつなぐ）。別々の Bash コマンドに分けて同時に流すのも避ける。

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
- テストを含まない並列（lint と型検査を同時に流すなど）。
- 別々の Bash コマンドに分かれたテストと lint などの同時実行。`ps` で見つけることはできるが、無関係な作業の lint でもテストが止まるため見送っている。
- `concurrently`・`xargs -P`・`npm-run-all -p` などツールの中での並列。
- `for … done &` のように制御構文ごと裏に回す形、ループの中で 1 つのテストを `&` で何度も起こす形、`bash -c "…"` の中。
- `wait` は、引数があってもすべての終わりを待つとみなす。
- `bun x vitest`・`yarn workspace web test` など、テストのコマンドと見分けられない形（どの判定も効かない）。
- `pnpm lint>log` のように空白を挟まないリダイレクトや、バッククォートの中。
- 止まりすぎる形: `wait` 以外の方法で終わりを待っていても、並列とみなす（`pnpm build && pnpm start & npx wait-on … && pnpm test:e2e`）。`if` / `else` の別々の枝も区別しない。`wait` を使うか、Bash コマンドを順に分ける。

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
