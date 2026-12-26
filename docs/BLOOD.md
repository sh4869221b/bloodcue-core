# BloodCue Core とアプリの責務

実装言語は [Blood 0.0.23](https://github.com/anomalyco/blood/tree/f3fc22cb0beab5bef698feaf274a7d472deb61af) です。Windows の API と COM は Blood から直接呼びます。自作の補助プロセス、C、C++、Go、pkg/ui、ページ内スクリプトは使用しません。ビルド・試験に使う Python、PowerShell、Bash、Node.js はアプリの実行に不要です。

## どこを直すか

| 領域 | ソース | 所有する状態と境界 |
| --- | --- | --- |
| Core の再生とコメント計算 | `bloodcue-core/cue` | 100 ns の Timeline、ミリ秒単位の表示、速度の百分率、WSOLA、コメント検証、密度、衝突、追従。Windows ハンドルや通信を持たない |
| Core の URL と一覧 | `bloodcue-core/browse` | Route、Visit、Destination、Card、Page、公開と認証のサービス分類、公式リンクとコピー専用の外部リンク。受信データから新規の通信先を無条件に作らない |
| Core の Windows 実装 | `bloodcue-core/windows` | `main` が App の寿命を管理。`playback` がソースリーダー、デバイス、音声を所有。`ui` と `dialogs` は同じコマンドと配置を使用 |
| Core の保存と通信 | `windows/comments`、`windows/account`、`windows/browse`、`windows/storage.blood` | キャッシュ、NG、認証、履歴、HTTPS、公開情報。対象動画と要求世代、保存時の既存内容、保存先を検証 |
| Local | `bloodcue-local/source` | ファイル・フォルダー引数、ディレクトリ列挙、選択と同一性、削除確認、Windows シェル、ごみ箱。旧版と同じプロファイル識別子を保持 |
| Stream | `bloodcue-stream/source` | サービスの検索、一覧、詳細、配信許可、再接続、画質変更。`relay` は視聴ごとに隔離したループバックの入出力を担当 |
| Stream の配信規則 | `bloodcue-stream/delivery` | 視聴情報の整合、利用可能なトラック、HLS 参照の変換、ローカル要求の文法と範囲検証。ネットワーク権限を持たない |

## 同じ処理を使う仕組み

Core の `workspace.blood` は `bloodcue` と `browse` を列挙します。Local はサブモジュール内の両パッケージを使用し、Stream はさらに自身の `delivery` を追加します。各パッケージの `caps: []` は、ファイル・通信・プロセスを必要としない部分の境界です。Local には `delivery` をリンクしません。

`tools/stage.py` は Windows の共有ソースと一方のアプリのソースをビルドごとの `player` パッケージに集め、選んだアプリのコールバック記号を追加します。どちらの `main` も同じイベントループです。製品ごとに `start_source`、`service_source`、`shutdown_source` と一覧固有の操作を与えます。内部のデバイスと UI の大量の可変状態をすべて公開 API にする必要がないため、Windows 部はこの方式を使います。Core 側の Windows 共有部と共通テストはアプリのリポジトリには複製しません。

## 値と寿命

- 受信データは `Option` と型付きの失敗で分類します。たとえば、ページ上の数値が未知なら空欄で、取得した 0 は表示します。中止・期限・HTTP 状態・文字コード・未完了を区別し、破損内容を以前の保存分の代わりにしません。
- `WindowRequest` と `DialogSection` により、同じ設定タブを再び表示することと、新しい入力を開始することを区別します。通常の開閉と全画面専用の開閉は `ReadingWindow` で分けます。復元時にログイン等のウィンドウを開けないよう、対象を明示しています。
- `Playback` の映像と音声を候補ごとに準備し、同じ選択要求が有効な間だけ採用します。候補を破棄する場合は所有するリーダー等を解放します。音声の再作成に失敗した場合は、現在の速度と保存済みの選択を変えません。Media Foundation のサンプルの移譲には `move`、失敗時の解放には `errdefer` を使用します。
- ファイルとネットワークを持つ処理は `needs` で境界を示します。`Win`、`Com`、`Callbacks` と `std.Unsafe` は Windows 側に置き、ハンドルを扱う関数から値型に戻します。数値のスロットやウィンドウメッセージ値は Windows の ABI に対応します。
- `SessionPreference`、検証済みアカウントと候補を分離します。外部サービスが一時的に失敗したときや新しいユーザーの確認に失敗したときは、前のセッションを誤って失効させません。同じアカウントの失効、切り替え、ログアウトでは以前の私的応答を採用しません。
- `settings.json` は Local の旧スキーマを維持します。追加した表示・音量・履歴の好みは `player-preferences.json` に分けました。保存済み文書が読めない、別プロセスで変わった、バージョンが新しすぎる場合は上書きを避けます。

## ログインと配信

明示的な公式ログインを受けたときだけ、`account/login_window.blood` が可視の認証ウィンドウを作ります。WebView2 の利用はこの処理に限定します。公式の遷移先と Cookie の名前・ドメイン・パス・Secure・HttpOnly を照合し、認証結果を取り出したらコントローラーを解放してからネイティブで確認します。中止と遅いコールバックも分けます。ユーザー単位の DPAPI と製品・保存先への結び付けを使い、持続可能なセッションのみ保存します。ログイン状態をファイルだけで確定しません。

WinHTTP の認証付き GET は `account/native_api.blood` で要求ごとにホスト、パスと用途を照合します。公開サムネイル、ゲストのコメント、コメントのスレッド、配信断片にはアカウント Cookie を渡しません。過去分は認証済みの視聴情報を使ってネイティブに要求します。保存された有効期限との端末時計の比較は通信を伴いません。

Stream の配信は公式の視聴情報と許可応答を検査し、HLS プレイリストの参照先をセッションごとに登録します。Media Foundation は `127.0.0.1` 上のセッションに固有の URL を開きます。ネットワークの任意 URL を指定するプロキシではありません。配信用の識別値を使えるホストを限定し、GET・HEAD と単一範囲を検証します。CDN の拒否は配信の再取得対象です。アカウント失効と同じ処理は行いません。ブラウザーによる再生への切り替えはありません。

## 3 つのリポジトリと履歴

- [Local](https://github.com/sh4869221b/bloodcue-local) が従来の Niconeon Blood の履歴を継承します。既存の v0.1.0 と v0.1.1 は当時のソフトウェアを指します。既存の設定・キャッシュ・NG と保存先の識別子も保ちます。
- [Core](https://github.com/sh4869221b/bloodcue-core) と [Stream](https://github.com/sh4869221b/bloodcue-stream) は分割前の開発版 `39eb7333c6281ff6e6013fca6c9a17c0367aa7a8` から必要なソース・検査・出典を移しました。この値はローカルの開発履歴の識別子です。
- 両アプリの `bloodcue-core` は gitlink でコミットを固定します。確認にはアプリのルートで `git rev-parse HEAD:bloodcue-core` と `git -C bloodcue-core rev-parse HEAD` を使います。先に Core のテストを行い、両アプリの固定先を同じコミットに更新してから、Windows の各入口で共通のテストを実行します。
- ビルド手順、試験の応答、保護された認証状態の境界は Core で共有します。Windows のファイル操作と配信の許可・動画リレーは別のアダプターが担当します。Core の CI は読み取り専用です。各アプリのリリースは、そのアプリのタグを作成したときだけ行います。

[ビルド](BUILD.md) · [機能の比較](PARITY.md) · [試験結果](VERIFICATION.md) · [出典](../NOTICES.md)
