# Windows 実機の確認票

Windows x64 での確認項目です。既存版の合格記録は BloodCue の実機合格として扱いません。以下は別の検証環境で行う機能確認の手順です。日常利用中の PC や実アカウントでの実行を前提にしません。

## 使い捨ての保存先で起動する

1. 使用する ZIP と発行時の SHA-256 を照合し、製品ごとに空のフォルダーへ展開します。未署名です。Windows の保護設定を変更する必要はありません。
2. 音量を下げます。PowerShell で試す製品のフォルダーを開き、その製品の行だけを使います。保存先は別のローカルディレクトリにします。同じ製品を再起動する時は最初に作った `$trial` を再利用します。

~~~powershell
$trial = Join-Path $env:LOCALAPPDATA ('BloodCue-Trial-' + [guid]::NewGuid().ToString('N'))
.\BloodCueLocal.exe --profile-dir $trial --demo
.\BloodCueStream.exe --profile-dir $trial --demo
~~~

確認に使う動画は同梱の合成素材または専用に作ったものに限ります。デモ以外のファイルを試す前に **オフラインモード** をオンにします。

## 実験版で D3D11 と D3D12 を比較する

**主な確認点** は映像・音・コメントの同期、フレームの進行、細部の見え方です。実験版ではメイン画面の最終描画と提示が変わります。Media Foundation の動画処理には D3D11 または CPU、合成には Direct2D と DirectWrite を使います。[描画の分担と制約](BLOOD.md) も参照してください。

### 手動で切り替えて確認する

1. Local と Stream でそれぞれ別の `$trial` を作ります。同じ製品では切替前後で同じ `$trial` を使います。**Ctrl+, → 一般 → End → メイン画面の描画** で、初回の「使用中」が **D3D11** であることを確認します。
2. **D3D12（実験版）** を選びます。選択直後に「使用中」が変わらないことを確認します。ウィンドウを閉じて終了し、同じ引数で再起動します。「使用中」と **診断情報を表示** の「主画面の描画」を記録します。診断情報の「映像デコード」は別の処理です。
3. **D3D11（既定）** に戻し、終了・再起動で反映されることも確認します。希望値は各 `$trial` 配下の Local では `NiconeonBlood`、Stream では `BloodCueStream` の `renderer.json` に保存されます。利用できなかった場合も希望値は維持し、現在の方式に「自動切替」と表示します。その試行は D3D12 の実測には含めません。

| 各製品・各方式での確認 | 操作と見どころ |
| --- | --- |
| 1080p60、通常密度、1 倍と 2 倍 | 数字・合図音・コメントが揃うか、2 倍で音程が上がらないかを確認。動くパターンで黒画面、同じ画像の繰り返し、輪郭や文字のにじみ、色の変化、端の欠けを比較 |
| シークと停止 | 左右 5 秒を往復。シークバーで移動後に一時停止し、再開時の映像・音・コメントを確認。先頭・中盤・末尾の移動も試す |
| 全画面と別窓 | F11 と Esc を往復。設定・概要欄・コメント一覧を動かしてリサイズし、その間も主画面が進むことを確認。別窓での自動一時停止を有効にした場合は停止と復帰を確認 |
| 表示と取り込み | 100% と 150%、ライトとダーク、最小化からの復帰、左右に細長いウィンドウで縦横比・余白・弾幕を確認。WebView2 はログインを開かずに生成されないことを確認 |

### 通常の EXE のみでログを取る

展開先で `$trial` を作成済みの状態で、製品に合わせて `$label` を指定します。毎回新しいログ名を使います。次の例は合成デモ専用です。

~~~powershell
$label = 'Local'  # または Stream
$exe = Join-Path $PWD "BloodCue$label.exe"
$log = Join-Path $env:TEMP ("BloodCue-$label-" + [guid]::NewGuid().ToString('N') + '.log')
$prior = $env:BLOOD_TRACE
try {
    $env:BLOOD_TRACE = '1'
    $arguments = '--profile-dir "' + $trial + '" --demo'
    $p = Start-Process -FilePath $exe -ArgumentList $arguments -RedirectStandardOutput $log -Wait -PassThru
    $p.ExitCode
} finally {
    $env:BLOOD_TRACE = $prior
}
Select-String -Path $log -Pattern '^(renderer=|display=|video=|event=(tick|seek|dialog_drag) )' |
    ForEach-Object { $_.Line }
~~~

- `renderer` が実際の方式、`requested` が起動時の希望です。`fallback=true` の `reason` は初期化が `init`、描画・提示が `draw`、リサイズが `resize` です。`adapter` は DXGI アダプター種別、`warp` は WARP による再試行の有無、`video=GPU/CPU` は動画処理の経路です。
- `display` は提示直後のサンプルです。再生中に `dxgi_ok=true` で `dxgi_presents`、`uploaded`、`video_ms` が揃って進むかを見ます。`dx12_completed` は D3D12 の完了フェンス値で、D3D11 では 0 です。シークや一時停止の前後は区切って読みます。
- `media_ms` と `comment_ms` は描画に使った再生時刻とコメント時計です。`voice=true` のときに限り、`audio_after_ms` は提示後に読み取った XAudio2 の消費済みサンプルから推定したメディア時刻です。`audio_after_ms - video_ms` が正なら音声時計が先です。2 倍での値はメディア時間で、実時間の 2 倍に相当します。`underruns`、`p95_ms`、`peak_lag_ms` も確認します。ログだけではモニターの走査、スピーカーの遅延、聴感を確定できません。

### 1080p60 の同一素材で自動確認する

実験用 CI 成果物を展開した最上位で、64 ビット版 Python 3.11 以降を使います。アプリ ZIP の SHA-256 は PR の値とも照合します。次の例は合成素材と使い捨てのオフライン設定だけを使います。Local は同名の通常コメント 64 件、Stream は合成カタログのデモ 12 件です。Stream のデモでは本番の検索・配信・認証は確認できません。

~~~powershell
$label = 'Local'  # または Stream
$archive = "dist/BloodCue-$label-win-x64.zip"
$sha = (Get-Content -LiteralPath dist/SHA256SUMS.txt -First 1).Split(' ')[0]
$logs = Join-Path $env:TEMP ("BloodCue-$label-" + [guid]::NewGuid().ToString('N'))
python bloodcue-core/tests/renderer.py $label $archive $sha --require-hardware --require-audio --logs $logs
if ($LASTEXITCODE -ne 0) { throw '描画または音声の検証に失敗しました' }
~~~

1 回で D3D11 と D3D12 の各 1 倍・2 倍を同一 ZIP から起動し、再生中に対象ウィンドウだけへ左右キーを送ります。起動、実際の方式、映像・表示・コメントの進行、シークと復帰を検査します。既定はミュートです。音量を下げた上で `--audible` を加えるとプレイヤー音量 10% で同期音が鳴ります。複数回試す場合は `--runs 3` を指定します。ログの保存先には毎回新しいフォルダーを指定します。

動きの多い 5 Mbps の合成素材を使う場合は、同じコマンドに `--motion dist/daily-motion.mp4 $motionSha` を加えます。`$motionSha` は `(Get-Content dist/SHA256SUMS.txt -Last 1).Split(' ')[0]` で取得します。動画を CPU 変換に固定する場合だけ `--software` を追加します。DXGI アダプターや音声端点がない環境では対応する `--require-*` を外して検査できます。その結果はハードウェア・音声ありの記録と分けます。

## 同じ確認を Local と Stream で行う

| 操作 | 期待する動作 |
| --- | --- |
| 起動と同期デモ | 明示的な認証をしていない間は WebView2 を生成しない。16 秒の数字、短い合図音、固定と流れる文字が同じ時刻で進む |
| Space、Home、左右、シークバー | 停止中に 5 秒へ動かしても再開しない。再生位置の文字と密度を再現。表示と音声が別の動画の状態にならない |
| Ctrl+↑、Ctrl+↓、速度メニュー | 映像上で 2 倍と等速。音程を保つ。検索・設定の入力欄、一覧、Tab 順の別の操作部では速度を変えない。日本語 IME の確定で動画を開かない |
| 音量とミュート | 動画を切り替えても音量と消音を維持。前回値での起動をオン・オフしても固定値を保持する。出力デバイスの使えない環境では失敗時の表示と保存値を確認 |
| Ctrl+L、R、Esc、移動、Enter | 手動で行を移動すると追従停止。現在位置へ 1 回戻る操作と継続追従を区別。長文から同じ位置へ復帰。その時刻へシーク |
| C、密度、NG と解除 | 弾幕非表示でも一覧と密度は残る。NG の対象は 3 つとも除外。別の動画の同じ匿名 ID は除外しない。解除または取り消しで復帰 |
| Ctrl+I と Ctrl+L、F11 と Esc | 2 つの別窓が共存し、全画面を出ると元の開閉状態に戻る。静止画も黒くならない。全画面の時計と文字が読める |
| 開閉の記憶と再起動 | 設定で記憶を選び、通常時の 2 つの別窓を開いて終了。次の動画で復元され、映像に対して Space を使える。記憶を解除すれば自動で開かない |
| システム・ライト・ダーク | 100% と 150% で選択、非アクティブ、フォーカス、ヒント、スクロール、別窓、タイトルバーを確認。文字拡大、高コントラスト、動き軽減、読み上げ、モニター間移動、取り外した画面の復元を確認 |

## 入力元の確認

- Local では合成素材だけのフォルダーを用意し、ドロップ、素早い切り替え、読めないファイル、列幅とサムネイル、名前の中央省略、位置の復元を試します。同名コメントを意図的に不正な JSON にした場合、警告を出してオンライン取得を止めます。
- ごみ箱・削除は [開発用の Windows テスト](BUILD.md) が作る使い捨て素材だけを対象にします。実ファイルや既存フォルダーで試さないでください。キャンセルと部分失敗、再生対象の解放、フォルダーを含む削除キーの禁止を確認します。
- Stream の検索・再生は `family-probe.ps1` の合成一覧、模擬許可応答、ローカル HLS を使います。画質変更、一時停止中の再接続、旧応答の破棄、配信切れとアカウント失効の区別を調べます。実アカウントでの確認はこの試験から除外します。
- 共有する確認結果はコミット、ZIP のハッシュ、OS・表示倍率、操作と結果に絞ります。プロファイル本体、認証画面、ユーザー名やパス、実際の投稿本文、配信 URL は含めません。
