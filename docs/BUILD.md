# BloodCue をビルドする

再現対象は Windows x64 の Local と Stream です。Linux x86-64 ホストからクロスビルドします。Docker、Go、Visual Studio のインストールは不要です。製品にコンパイラー、SDK、WebView2 ランタイム、FFmpeg、検査専用 EXE は含めません。

| 開発用ツール | 入手先と照合 |
| --- | --- |
| Blood 0.0.30 | [公式の Linux x86-64 版](https://github.com/anomalyco/blood/releases/tag/v0.0.30) の SHA-256 `634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab` |
| Zig 0.14.1 | [公式の Linux x86-64 版](https://ziglang.org/download/) の SHA-256 `24aeeec8af16c381934a6cd7d95c807a8cb2cf7df9fa40d359aa884195c4716c` |
| pkg/regex | [Blood と同じコミット](https://github.com/anomalyco/blood/tree/c28f09053cb2fdabfd3bd6ee6aa8222ad3614309/pkg/regex) の識別子と内容を `bloodcue-core/windows/package.lock` に固定 |
| 開発・検査用 | Bash、GNU コマンド、Git、curl、tar、xz、Python 3.11 以降、Node.js 22 以降。HLS 検査用データの準備には FFmpeg と OpenSSL、Windows 試験には PowerShell 7.2 以降と Python 3 が必要 |

Core と各アプリのルートには外部依存がありません。各 `workspace.blood` に [Blood 0.0.30](https://github.com/anomalyco/blood/releases/tag/v0.0.30) を固定し、ビルド時に自動更新しません。Windows 用の `pkg/regex` は `tools/stage.py` で組み立てた Local と Stream の両方で `blood pkg update` を実行し、一致した `package.lock` を `windows/package.lock` に反映しています。通常のビルドでは `blood pkg fetch` 後にこのファイルとの完全一致を確認します。

Windows 版の HTTPS は WinHTTP、Stream の HLS 復号は Windows の BCrypt を使います。Blood の `crypto.awslc` と `tls.awslc` はリンクしないため、Windows ARM64 のリンク確認にも AWS-LC のアーカイブは不要です。OpenSSL は Stream の合成 HLS を作るときだけ使います。

## ソースの取得

アプリは Git の作業ツリーから作ります。GitHub のソース ZIP にはサブモジュールの内容と履歴が入っていません。次の例で、対象のリポジトリ名に `bloodcue-local` または `bloodcue-stream` を指定します。既存の検証用クローンを使う場合は `git submodule update --init` を行います。

~~~bash
name=bloodcue-local
git clone --recurse-submodules "https://github.com/sh4869221b/$name.git"
cd "$name"
git rev-parse HEAD
git ls-tree HEAD bloodcue-core
python3 bloodcue-core/tools/pin.py
~~~

## アプリを Linux からビルドする

アプリのルートで実行します。ビルド結果がない新しい作業ツリーを使ってください。`ci-toolchain.sh` がコンパイラーと Zig の公式アーカイブのハッシュ、およびライセンス表示を照合します。Blood の `v1/ws` と `v1/pkgs` は作業ツリー外のキャッシュを使用します。

~~~bash
set -euo pipefail
export RUNNER_TEMP="$(mktemp -d)"
export GITHUB_ENV="$RUNNER_TEMP/tool-paths"
bloodcue-core/tools/ci-toolchain.sh
while IFS= read -r entry; do export "$entry"; done < "$GITHUB_ENV"
bloodcue-core/tools/ci-player.sh
cat dist/SHA256SUMS.txt
sha256sum dist/*Probe.exe
~~~

- `tools/ci-player.sh` は固定先を照合し、文書とログイン境界、Blood の check、lint、VM テストと 32 シードのプロパティテストを行います。製品ごとに `tools/stage.py` が通常版と検査版の Windows 用ワークスペースを組み立て、それぞれの EXE を生成します。
- アプリ側の `./build.sh` は開発中の通常コンパイル、`./build.sh --probe` は検査用、`./build.sh --check-arm64` はリンク確認専用です。配布候補は Windows x64 だけです。
- `dist/BloodCue-Local-win-x64.zip` または `dist/BloodCue-Stream-win-x64.zip` に、アプリの `COMMIT.txt`、共有部の `CORE_COMMIT.txt` とファイル別照合表を格納します。検査版の混入、異なるアダプター、アイコンの欠落、コミットの不一致を検出します。
- `dist/*Probe.exe` と Stream の `dist/mock-hls` は合成サービスを使う検査用です。通常の ZIP には混ぜません。プラグイン、コンパイラー、SDK、個人ファイルを収録しません。

### CI のツールと再利用範囲

最初に設定の取り違えを確認するには、Core のルートで `python3 tools/ci_contracts.py` を実行します。両製品の合成プロファイルを一時ディレクトリに生成し、設定ファイルのキー・値の型とレンダラーの保存名を Blood の宣言と照合します。ユーザーのプロファイルは読み書きしません。

各アプリではルートから `/usr/bin/python3 bloodcue-core/tools/ci_contracts.py Local`（または `Stream`）を実行します。Ubuntu の `python3-yaml` を使い、アダプターの保存先、Windows 検査用の成果物 ID、ZIP と検査用 EXE のハッシュ参照、保存するファイルの一覧も確認します。CI ではこの判定をビルドと同時に開始し、両方が成功してから Windows 検査に進みます。実際のデコード、再生、ハッシュの検証は従来のテストで行います。

`ci-player.sh` は通常版と検査版を別々の作業ディレクトリでビルドします。共有ライブラリと製品の公開パッケージは通常版を組み立てたワークスペースでまとめて検査し、VM の全テストと 32 シードを実行します。検査版にも `blood check` を実行します。リソースとオブジェクトの生成はリンクの直前まで独立です。Stream の時間制限付き探索は、コンパイルや素材生成と CPU を競合させないため別の Linux ランナーで実行します。

GitHub Actions で実行をまたいで再利用するのは、公開されている Zig の圧縮ファイルだけです。PR からはキャッシュに保存しません。取得元にかかわらず展開前に SHA-256 を検査し、異なる場合は中止します。Zig を更新するときは `tools/ci-setup/action.yml` のキーと `tools/ci-toolchain.sh` の配布 URL・ハッシュを一緒に変更します。

通常の CI は `testdata/sync.mp4` と `testdata/hd60.mp4` をそのまま使います。Stream は前者の映像と音声を FFmpeg で分割し、OpenSSL で保護付きの比較入力も作ります。再エンコードは行いません。旧版のコンパイラーや実行ファイルは取得しません。Blood のストア、テスト結果、EXE と ZIP も実行間で共有しません。

## Windows で検査する

各アプリの Windows ジョブは、Linux 側の検査結果を確認してから同一の成果物 ID で ZIP と検査用 EXE を取得します。アプリのコミット、Core の固定先、ファイルの SHA-256 を照合します。中止・未完了・失敗は配布候補を保存する条件を満たしません。成功時は main への push で 1 日間、同一リポジトリ内の PR 本文で `[windows-artifact]` を指定した場合は 7 日間、検査した ZIP と照合表だけを保存します。

同じコミットとサブモジュールを用意した別の検証用クローンに `dist` を移します。Linux 側で得た ZIP とプローブの SHA-256 を別経路で照合し、PowerShell 7 で以下の `$zipHash` と `$probeHash` に小文字の値を渡します。個人データや実アカウントは不要です。

~~~powershell
$ErrorActionPreference = 'Stop'
# Local
./bloodcue-core/tests/windows-smoke.ps1 -Sha256 $zipHash
./bloodcue-core/tests/family-probe.ps1 -Product Local -Sha256 $probeHash
./tests/native-probe.ps1 -Sha256 $probeHash
~~~

~~~powershell
$ErrorActionPreference = 'Stop'
# Stream
./bloodcue-core/tests/windows-smoke.ps1 -Sha256 $zipHash -Stream
./bloodcue-core/tests/family-probe.ps1 -Product Stream -Sha256 $probeHash
Copy-Item -LiteralPath bloodcue-core/testdata/sync.mp4 -Destination dist/sync.mp4
$trial = @('tests/hls_probe.py','--exe','dist/BloodCueStreamProbe.exe','--fixture','dist/mock-hls','--identity')
python @trial --suite --stall-ms 300
if ($LASTEXITCODE -ne 0) { throw 'HLS probe failed' }
~~~

- `windows-smoke.ps1` は通常版の ZIP で版、アイコン、コミット、同梱ファイルを照合します。Local は日本語のファイル名とコメント、Stream は同梱デモを使い、既定の D3D11 で前後シーク直後の映像とコメント時計を確認します。
- `family-probe.ps1` は両製品の Win32 操作、UI Automation、描画デバイス喪失からの復帰、設定ファイルの置換と復元、合成ログインを検査します。保存と復元は別プロセスで行います。復元後はプレーヤーのウィンドウを破棄してから、同じプロセス内の新しいプロファイルで合成ログインを確認します。実際の音声出力が必要な試験には `-RequireVoice` を指定します。
- Local は `tests/native-probe.ps1` で Windows シェルと使い捨てファイルの識別、実際に復号した PCM と画素、停止中の終了を検査します。測定コマンドの引数とレポートは Linux で `pwsh -NoProfile -NonInteractive -File tests/measure.test.ps1` により検査します。
- Stream は `tests/hls_probe.py` で合成 HLS の HTTP 応答、Media Foundation の復号とシーク、配信更新中の取り消しを確認します。出力端点がない場合も PCM を復号します。合成時計による試験から実機の音声遅延は判定できません。

## 日常利用の性能を比較する

旧版との性能比較と長尺動画生成は CI から削除しました。過去の測定条件と結果、独立した測定コマンドは Core リポジトリの `docs/PERFORMANCE.md` に記載しています。

## Core のみを検査する

Core のリポジトリのルートで新しい `RUNNER_TEMP` と `GITHUB_ENV` を用意し、同じ要領で `tools/ci-toolchain.sh` の出力を読み込み、`tools/test-workspace.sh` と `python3 -m unittest discover -s tests -p 'core_test.py' -v` を実行します。Core の `cue` と `browse` に Windows SDK やネットワーク権限は必要ありません。

開発中に一部だけを確認する場合は、パッケージやテストファイルのパスを指定できます。例えば一覧表示の変更なら、Core のルートで次のように実行します。

~~~bash
"$BLOOD" check browse/
"$BLOOD" test --engine vm browse/catalog_tests.blood
~~~

対象外のパッケージのエラーを検出しない場合があります。提出前には上記の `tools/test-workspace.sh` で全体を確認してください。

### 手動・週次の追加検査

Core の Actions で「BloodCue Core」を手動実行するか、Core のルートで `tools/test-workspace.sh --explore` を実行します。Linux の Native には Clang 16 以降が必要です。毎週水曜 19:17 UTC と手動の実行は同時に 1 本までで、追加ジョブの上限は 20 分です。通常の PR と main への push では従来の VM 検査を実行します。

Blood 0.0.30 の `blood test --list` は実行計画だけを返します。追加検査では一覧と VM で実行した全テストの名前を照合し、実行結果から `std.Tape` の有無やシード数を判別します。

- `cue` と `browse` の `std.Tape` 付き 8 件を、1 件あたり 3 秒間 VM で探索します。自動検出の上限は 16 件で、どちらかのパッケージが 0 件でも失敗します。失敗時はログのコミットと Blood 0.0.30 を用意し、表示された `blood test --engine vm --replay 'bt1_…'` を同じルートで実行します。
- 固定例と `std.Tape` を含むシード付きテスト（0〜31）を VM と最適化 Native で照合します。ファイバーは VM でのみ実行します。結果キャッシュを使わず、対象名、実行数、シード範囲と成否を検査して所要時間を表示します。
- Stream の CI ではアプリのルートから `python3 -u bloodcue-core/tools/portable.py delivery` を実行し、配信処理にも同じ探索・照合を行います。

通常の CI は読み取り専用で、Windows 検査用の成果物を 1 日保管します。Core はアプリに静的に組み込まれます。各アプリは公開対象の main と同じコミットを指す新しい版タグでだけ、Windows 検査に合格した ZIP と SHA256SUMS.txt を発行します。書き込み権限は発行ジョブだけにあります。[実機の確認票](NUCBOX.md) と [検証範囲](VERIFICATION.md) を参照してください。
