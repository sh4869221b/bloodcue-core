# BloodCue Core

[BloodCue Local](https://github.com/sh4869221b/bloodcue-local) と [BloodCue Stream](https://github.com/sh4869221b/bloodcue-stream) が使う **共有ライブラリ** です。再生位置、音声、コメント一覧、弾幕、ヒートマップ、NG、設定と画面操作を両製品で揃えます。Windows 用プレイヤーに静的に組み込みます。

![Local、Stream、Core のアイコン](docs/screenshots/family.png)

| 場所 | 役割 | 検査 |
| --- | --- | --- |
| [cue](cue) | Blood パッケージ `bloodcue`。コメント変換、時刻、位置、密度、追従、音程を保つ WSOLA | ファイル・通信権限なしでテスト |
| [browse](browse) | 型付きの検索条件・URL・一覧・セッション判定 | 同じく権限なしでテスト |
| [windows](windows) | Win32、Media Foundation、XAudio2、Direct3D、D2D、DirectWrite、画面・保存・認証・通信 | 実際の Local と Stream のアダプターをそれぞれ組み込んで検査 |
| [tests/shared](tests/shared) | 再生、一覧、キー、音声失敗、認証失効の契約 | 両アプリで同じ試験を実行 |
| [tools](tools) | 依存検査、Windows ビルド、梱包と照合 | CI で使用。アプリの実行時には不要 |

動画ファイルの操作は Local、検索・視聴許可・配信中継は Stream が持ちます。Core 自身は実行ファイルや共有ログインサービスを提供しません。WebView2 の生成経路は、利用者が明示的に開いたログイン画面に限ります。アカウントを定期的に照会しません。

## コメントの取得

両製品とも確認済みのログインがあればそのアカウントで通常コメントを取得し、未ログインや失効時は公開分を利用します。Stream は同じ動画とログイン状態で取得した直近の再生情報を一度だけ利用できます。Local は同名 JSON を優先し、必要な場合に動画 ID から取得します。認証済みの現在コメントは表示専用です。[操作ガイド](GUIDE.md) に、過去コメントの取得間隔、共有NG、補助ウィンドウの一時停止設定をまとめています。

## 単体で確認する

Linux x86-64、Blood 0.0.28、Node.js 22 以降、Python 3.11 以降を使います。作業ツリーのルートで実行してください。

~~~bash
export BLOOD=/absolute/path/to/blood
tools/test-workspace.sh
python3 -m unittest discover -s tests -p 'core_test.py' -v
~~~

最初のコマンド群で `check`、`lint`、通常の VM テスト、32 シードのプロパティテスト、WebView2 の呼び出し元を確認します。後段は梱包資料や依存固定の検査です。Windows 側はアプリの Git サブモジュールが指すコミットを使用します。変更を取り込むには両アプリを同じコミットに更新し、両方の CI で確認します。ビルド中に最新版を取得する処理はありません。

[ビルドと CI](docs/BUILD.md) · [日常利用の性能測定・再現手順](docs/PERFORMANCE.md) · [設計](docs/BLOOD.md) · [機能対照表](docs/PARITY.md) · [操作ガイド](GUIDE.md) · [検証範囲](docs/VERIFICATION.md) · [利用条件](LICENSE.md) · [出典](NOTICES.md)
