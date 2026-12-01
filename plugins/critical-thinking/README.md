# critical-thinking

エージェントが書いた変更を、自分で説明できる程度に理解してからマージするためのプラグイン。

## コマンド

### `/quiz [diff の基点]`

差分を読み、次の 2 つを出します。

- 変更レポート: 変更の要約・暗黙の決定と前提・テストが確かめていないこと
- クイズ: 3〜5 問。回答すると採点して解説する

満点になるまでマージしない、という使い方を想定しています。ファイルは変更しません。

diff の基点を省略したときの対象は次のとおりです。

- 未コミットの変更（未追跡ファイルを含む）があれば、それ
- 無ければ、既定ブランチとの merge-base からの差分

## ファイル構成

```
plugins/critical-thinking/
├── .claude-plugin/plugin.json
├── commands/quiz.md
└── README.md
```

## インストール

```
/plugin marketplace update yuki-eto-plugins
/plugin install critical-thinking@yuki-eto-plugins
```

マーケットプレイスが未登録なら、先に `claude plugin marketplace add yuki-eto/claude-plugins` を実行します。
