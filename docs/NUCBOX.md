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

## D3D11 と D3D12（実験版）を比較する

**主な確認点** は映像・音・コメントの同期、フレームの進行、細部の見え方です。既定は D3D11 です。D3D12（実験版）は対応する H.264 のデコードからウィンドウへの提示まで D3D12 を使います。[描画の分担と制約](BLOOD.md)も参照してください。

### 映像の時刻と参照画素だけを確認する

2 秒へのシークで想定と違う画像が選ばれた場合は、診断版の展開先で次を実行します。PR にある同一ビルドの値を使ってください。プレイヤーの描画デバイス、音声端点、ログインは使用しません。実機のハードウェア再生とは別に判定します。

~~~powershell
$label = 'Local'  # または Stream
$probeSha = '診断 EXE の SHA-256'
$motionSha = 'daily-motion.mp4 の SHA-256'
$timeline = Join-Path $env:TEMP ("BloodCue-Timeline-" + [guid]::NewGuid().ToString('N'))
./bloodcue-core/tests/native-video.ps1 -Product $label -ProbeSha256 $probeSha -MotionSha256 $motionSha -OutputDirectory $timeline -TimelineOnly
~~~

成功時は `verified=mf-timeline-and-reference-only` が出ます。失敗したらそこで止め、`$timeline/native-timeline.log` を保管します。圧縮入力 960 枚の表示順、11 地点のシーク、先頭から連続復号した NV12 参照画像 8 枚を確認します。番号は 0 始まり、時刻は 100 ns 単位です。

| 指定時刻 | 表示番号 | 種別 | 順序カウント | 次の画像の時刻 |
| --- | --- | --- | --- | --- |
| 19,999,999 | 119 | P | 238 | 20,000,000 |
| 20,000,000 と 20,000,001 | 120 | IDR | 0 | 20,166,667 |
| 20,166,666 | 120 | IDR | 0 | 20,166,667 |
| 20,166,667 | 121 | B | 2 | 20,333,333 |

`probe=movie-clock-` に初回の時刻と編集値、`probe=sample_time` に読み取り結果、IMFSample の時刻、取得できる場合は DTS を記録します。`probe=reader_comparison` は 2 秒の位置で MF の生の時刻と補正後の時刻に基づく画像候補を比較します。補正前の `raw_selection_poc=236`、`raw_selection_pts=19999999` と補正後の `shown_idr=true shown_pts=20000000` の各項目が揃うと、旧現象をこの読み取り環境で再現したことになります。既に編集済みの環境では補正量は 0 です。`probe=ordinal-` は目標時刻でシークせず、先頭から画像を数えて取得した NV12 の CRC32C を独立した FFmpeg の計算結果と照合します。

### デバイス喪失後は起動画面だけを先に確認する

前回の実機では、動画復号前の最初の描画で `DXGI_ERROR_DEVICE_HUNG` が発生しました。新しいビルドでは、先に Local の `*-native-video-probe-*` を別フォルダーに展開し、ルートで PowerShell 7.2 以降から次を **1 回だけ** 実行します。PR に記載された同じビルドのハッシュを使います。Stream では対応する成果物とハッシュに変更します。

~~~powershell
$label = 'Local'
$probeSha = '診断 EXE の SHA-256'
$motionSha = 'daily-motion.mp4 の SHA-256'
$startup = Join-Path $env:TEMP ("BloodCue-Startup-" + [guid]::NewGuid().ToString('N'))
./bloodcue-core/tests/native-video.ps1 -Product $label -ProbeSha256 $probeSha -MotionSha256 $motionSha -OutputDirectory $startup -StartupOnly -DebugLayer
~~~

新規のオフライン保存先で、準備中の画面からフェンス 1 と最初の提示、読込を中止した空画面、マスクの両端・透明な縁・サムネイルの保持を検査します。復号・音声・速度測定は行いません。`verified=hardware-startup-graphics-only` の場合に限り、次に下の「別の診断版で実機の復号画素を照合する」を行い、その後に通常版を比較します。`-CheckAvailability` は CI の描画確認用で、実機では指定しません。

**失敗したら再試行せず**、`$startup/native-startup.log` を保管します。試験用 EXE はデバイス生成前にプロセス内で [DRED](https://learn.microsoft.com/en-us/windows/win32/direct3d12/use-dred) を要求します。`-DebugLayer` は導入済みのデバッグレイヤーを使い、見つからない場合は `debug=unavailable` を記録します。OS・レジストリ・ドライバー設定は変えません。

- `debug=message` に重大度と ID を記録します。記録段階のエラーを検出したリストは送信しません。
- `dred=device` の HRESULT、`dred=node` の記録数と完了数、`dred=operation` の前後の命令を確認します。命令番号 3 は描画、12 はクリア、15 はリソース状態遷移です。取得できる場合は描画対象も記録します。ドライバーの並べ替えなどがあるため、最後の命令だけでは原因を確定できません。
- `dred=page-fault` はページフォールトと関連する使用中・解放済み割り当ての有無を示します。取得可否は HRESULT で確認します。GPU アドレスや生のメッセージ本文は収集しません。

### 手動で切り替えて確認する

1. Local と Stream で別々の `$trial` を作ります。同じ製品では切替前後で同じ `$trial` を使います。**Ctrl+, → 一般 → End → 描画方式** で、初回の「使用中」が **D3D11** であることを確認します。
2. **D3D12（実験版）** を選びます。選択直後の「使用中」が変わらないことを確認し、アプリを終了して同じ引数で再起動します。動画を開いた後に **使用中** と **診断情報を表示** の描画とデコードを記録します。**D3D11（既定）** に戻し、再起動して同じ動画を確認します。
3. 希望値は各 `$trial` 配下の Local では `NiconeonBlood`、Stream では `BloodCueStream` の `renderer.json` に保存します。ネイティブで非対応の動画を開くか、非対応 GPU で起動して D3D11 への「自動切替」を確認します。その試行をネイティブの成績に入れません。同じ希望値で再試行するにはアプリを再起動します。

| 各製品・各方式での確認 | 操作と見どころ |
| --- | --- |
| 1080p60、通常密度、1 倍と 2 倍 | 数字・合図音・コメントが揃うか、2 倍で音程が上がらないかを確認。動くパターンで黒画面、同じ画像の繰り返し、輪郭や文字のにじみ、色の変化、端の欠けを比較 |
| シークと停止 | 左右 5 秒を往復。シークバーで移動後に一時停止し、再開時の映像・音・コメントを確認。先頭・中盤・末尾の移動も試す |
| 全画面と別窓 | F11 と Esc を往復。設定・概要欄・コメント一覧を動かしてリサイズし、その間も主画面が進むことを確認。別窓での自動一時停止を有効にした場合は停止と復帰を確認 |
| 表示と取り込み | 100% と 150%、ライトとダーク、最小化からの復帰、左右に細長いウィンドウで縦横比・余白・弾幕を確認。WebView2 はログインを開かずに生成されないことを確認 |

旧版からの移行試験は、通常の試験とは別の空の保存先で行います。終了中に対象製品の設定フォルダーに `renderer.json` を作り、`{"version":1,"renderer":"D3D12"}` を保存します。起動後に D3D11 が選ばれ、ログに `renderer_migration=legacy selected=D3D11 saved=true` が一度だけ出ることを確認します。再起動後も D3D11 のままです。旧版ですでに `D3D12Native` を選んでいた場合は希望値を維持します。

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
Select-String -Path $log -Pattern '^(candidate=|support=|texture=|renderer_migration=|renderer=|pipeline=|h264=|display=|video=|error=|recovery=|event=(tick|seek|dialog_drag) )' |
    ForEach-Object { $_.Line }
~~~

- `renderer` が実際の方式、`requested` が起動時の希望です。`fallback=true` の場合は `reason` と `error` を記録します。初期化、映像形式、デコード、シーク、描画、リサイズ、別窓などを区別します。`adapter` は DXGI アダプター種別、`vendor_id` と `device_id` は 10 進数、`warp` は WARP による再試行の有無です。ドライバー名とバージョンは Windows でも確認します。
- ネイティブでは `renderer=D3D12Native`、`d3d11_device=false`、`d2d_target=false`、`h264=accepted`、`pipeline=D3D12Native decode=D3D12Video convert=D3D12 compose=D3D12 present=D3D12 fallback=false` を確認します。D3D11 のハードウェア処理では `decode=MF-D3D11 convert=D3D11VP` を確認します。
- `candidate` は DXGI と D3D12 のアダプター識別子を内部で照合した結果です。`support=VIDEO_DECODE_SUPPORT` の `stage=adapter` は起動時の予備検査、`stage=stream` は実際の H.264 の符号化寸法と NV12 での照会です。`hr`、`support_flags`、`configuration_flags`、`tier` と MF から得た `frame_num`、`frame_den`、`bitrate` を記録します。レート不明時は 0/1、ビットレート不明時は 0 です。`same_adapter=true` と `same_device=true` を確認します。
- `texture=NV12` は出力テクスチャから取得した寸法・配列数・形式・フラグです。`reference_only=true` の GPU では参照専用の別配列も作ります。`align32=true` なら高さは 32 の倍数です。確認素材では符号化・出力が 1920 × 1088、表示は上端から 1920 × 1080 で、末尾の余白を表示しません。
- `h264=accepted` と各 `display` の `output_id` は作成時に割り当てるログ用の番号です。`same_output=true` は表示用に選んだデコード出力と SRV のリソース、配列位置の一致を示します。Y 面は `display_y_subresource`、UV 面はその値に `array_size` を加えた番号です。B フレームの並べ替えで最後に復号した `decode_slot` と表示位置は異なることがあります。`shown_serial` はシークをまたいで割り当てる復号順の番号、`shown_type` は IDR・I・P・B、`shown_poc` は表示した画像の POC です。B フレームを含む映像では復号順の番号が提示順に並ぶとは限りません。
- 通常のネイティブ再生では `bitstream=cpu-upload` で圧縮データを送り、`statistics=readback` で復号統計を読みます。`decoded_cpu_transfer=false gpu_copy=false` は復号画像を CPU に渡さず、表示専用の別テクスチャにもコピーしないことを示します。診断版の別窓試験と一時停止中の画素比較では、確認用に追加で画像を読み戻します。`probe=nv12-readback diagnostic=true decoded_cpu_transfer=true` がその記録です。
- `decode_completed` と `decode_status` は D3D12 Video の統計と完了フェンスを確認した画像の数と直近の状態です。`native_draws` は D3D12 で合成した画面数、`glyph_runs` は描画したグリフ列数です。`decode_wait_us`、`draw_wait_us`、`present_us` はそれぞれネイティブ復号の送信から完了まで、D3D12 描画の送信から完了まで、DXGI Present 内の累積時間です。`*_peak_us` は最大値で、`read_peak_us` は MF 映像リーダーの最長読み取りです。明示的な D3D12 待ちが存在しない方式では対応するカウンターは 0 です。GPU の実行時間そのものは測っていません。
- `display` は提示直後のサンプルです。再生中に `dxgi_ok=true` で `dxgi_presents`、`uploaded`、`video_ms` が揃って進むかを見ます。`dx12_completed` は D3D12 の完了フェンス値で、D3D11 では 0 です。シークや一時停止の前後は区切って読みます。両方式ともシーク直後の最初の提示を記録します。D3D12 で音声ありの再生中は、表示中の主画面で最初の提示に続いて音声を再開すると `seek_start=true` になります。連続シークでは最後の移動先から再生されること、一時停止中は再生されないこと、最小化中は音声が継続することも確認します。
- `display=` の `interval_audio_us`、`interval_video_us`、`interval_draw_us`、`interval_end_draw_us`、`interval_present_us` は、今回の提示までの区間に計上した各処理の実時間（μs）です。前回の提示以降、描画を伴わない更新が複数回含まれることもあります。定期ログを出した時点の累積最大値 `read_peak_us` や `present_peak_us` と区別します。
- 試験結果の `audio_peak` と基準超過時の `peak` に絶対差が最大の標本を記録します。`sample` は評価対象の 1 番目から数え、`phase` はシーク前の `steady`、各シーク直後の初回提示 `landing`、以後の定期測定 `resumed` です。`seek` はシーク回数、`presents_since_landing` は直近の着地からの提示回数です。`media_minus_pts_ms`（描画に使った時計と映像の差）と `audio_minus_media_ms`（その時計と提示後の音声時計の差）の和が `audio_minus_pts_ms` です。シーク着地も含め、評価対象の 1 件でも絶対差が 150 ms を超えると音声必須の試験は失敗します。
- `media_ms` と `comment_ms` は描画に使った再生時刻とコメント時計です。`comment_cues` は描画側が読み込んだコメント数です。Local では最初の映像が同名コメントの読み込みより早いことがあります。0 件の間はコメント時計を評価せず、読み込み後に時刻と件数を確認します。`voice=true` のときに限り、`audio_after_ms` は提示後に読み取った XAudio2 の消費済みサンプルから推定したメディア時刻です。`audio_after_ms - video_ms` が正なら音声時計が先です。2 倍での値はメディア時間で、実時間の 2 倍に相当します。`underruns`、`p95_ms`、`peak_lag_ms` も確認します。ログだけではモニターの走査、スピーカーの遅延、聴感を確定できません。

CI ではさらに 1080p60 合成動画の 1 枚をソフトウェアで復号し、全周に別の色を加えてネイティブ描画に渡します。960 × 540 に縮小した外周全画素と内部の格子点を、BT.601・BT.709 とフル・リミテッドの 4 通りで整数演算の期待値と照合します。許容差は 8 ビット各色 1 段階です。結果は `probe=scaled-` と `contract=renderer-scene-scaling` です。

CI 成果物の `dist/frames/renderer-100.png` と `renderer-150.png` は D3D11 のバックバッファーです。一時停止した同じ画面を 2 回描画し、1 バイトでも差があれば失敗します。`native-100.png` と `native-150.png` は同じ同期デモのソフトウェア復号結果を入力としてネイティブの描画を検査したものです。いずれも 5 秒、ダーク 100% とライト 150% の条件です。文字の輪郭、濁点、端の切れ、弾幕の位置と色を比べます。CI のこの画像だけでは D3D12 Video デコードの成否はわかりません。

### 配布用 EXE で 1080p60 を自動確認する

実験用 CI は `tests/perf/motion.py --fixed` で x264 の CPU 非依存モードを使い、H.264 と AAC の圧縮データを別々に SHA-256 で照合します。Local と Stream で同じ MP4 のハッシュを確認し、Stream の HLS も同じサンプル、時刻、キーフレームを保った分割データを使用します。旧ビルドの動画やマニフェストとの混在は避けてください。

実験用 CI 成果物を展開した最上位で、64 ビット版 Python 3.11 以降を使います。アプリ ZIP の SHA-256 は PR の値とも照合します。合成動画、使い捨てのオフライン設定、通常密度のコメントを使います。Local は同名のコメント 64 件、Stream は合成カタログのデモ 12 件です。Stream で本番の検索・配信・認証は行いません。

~~~powershell
$label = 'Local'  # または Stream
$archive = "dist/BloodCue-$label-win-x64.zip"
$sha = (Get-Content -LiteralPath dist/SHA256SUMS.txt -First 1).Split(' ')[0]
$motionSha = (Get-Content -LiteralPath dist/SHA256SUMS.txt -Last 1).Split(' ')[0]
$logs = Join-Path $env:TEMP ("BloodCue-$label-" + [guid]::NewGuid().ToString('N'))
python bloodcue-core/tests/renderer.py $label $archive $sha --native --runs 4 --require-hardware --require-audio --motion dist/daily-motion.mp4 $motionSha --logs $logs
if ($LASTEXITCODE -ne 0) { throw '描画または音声の検証に失敗しました' }
Get-Content (Join-Path $logs summary.json) -Raw
~~~

各製品につき 2 方式 × 1 倍・2 倍 × 4 周の 16 試行です。順番は速度と周ごとに入れ替えます。全試行で同一の ZIP と、約 5 Mbps の動く H.264 素材を使用します。両製品の動画ハッシュが違う場合は同じ動画とハッシュを両方に指定してください。合図音と数字が入った 1080p60 の合成素材を使う場合は `--motion` とその後の 2 引数を外します。既定はミュートです。周囲に配慮して音量を下げた上で `--audible` を加えるとプレーヤー音量 10% で合図音が鳴ります。

試験は左右キーを対象ウィンドウだけに送り、設定、映像・音声・コメントの進行、シークと復帰を検査します。`--require-audio` は XAudio2 の再生時刻が進み、バッファーの枯渇がなく、提示後に採取した映像との時刻差がサンプルごとに 150 ms（メディア時間）以内であることを確認します。聴感や厳密なリップシンクは別に確認します。`--require-hardware` は WARP、識別不能なアダプター、Microsoft の仮想アダプター、CPU 動画処理を除外します。ネイティブの失敗を調べるときは、試行ごとの `.log` で `error`、`renderer`、`pipeline` の順に確認します。

`summary.json` には試行ごとの値が入ります。標準出力の `median` は各方式・各速度の中央値です。`uploaded_fps` は最初のシーク前の `uploaded × 1000 / elapsed_ms` で、ネイティブでは新しい映像を表示用に選択した回数を使います。`presents_s`、`p95_ms`、`peak_lag_ms`、プロセス CPU も同じ区間です。`forward_ms` と `back_ms` はキー送信からシーク準備完了の通知まで、`forward_present_ms` と `back_present_ms` は最初の提示後の通知までの実時間です。これらにはプロセス間の通知時間が含まれます。`pre_seek` は最初のシーク前の最終表示サンプルです。最上位の復号・描画の待ち時間、フェンス、提示後の A/V 差にはシーク後も含みます。各方式で同じ GPU、出力先、リフレッシュレートを使ったか記録し、単発の差から速度改善を結論付けません。

ネイティブの `event=avc_seek` と JSON の `native_seeks` には、要求時刻 `target`、リーダーに渡した時刻 `request`、最初の IDR の時刻 `first`、補正量 `shift`、表示区間 `pts`〜`next_pts`、順序カウント `poc`、復号枚数 `decoded` が入ります。`position_us` はワーカー退避と映像の位置変更、`prime_us` は音声を含めた再生準備に要した時間です。`decode_wait_us` はそのうち映像復号のフェンス待ちに使った時間です。最初の `display` の表示番号、時刻、順序カウントと照合し、別の画像が提示された場合は失敗します。

`--native` を外すと D3D11 のみを確認します。`--software` は D3D11 で CPU デコードを指定する診断用です。CI の `--check-native` はネイティブ要求のみを検査し、H.264 対応アダプターがない場合だけ明示的な D3D11 復帰を `confirmed-fallback` と記録します。

### 別の診断版で実機の復号画素を照合する

同じアプリ SHA の `*-native-video-probe-*` 成果物を別のフォルダーに展開します。PR に記録された診断 EXE と動画の SHA-256 を使い、PowerShell 7.2 以降で実行します。既存の保存先、認証、本番データは使いません。

~~~powershell
$label = 'Local'  # または Stream
$probeSha = '診断 EXE の SHA-256'
$motionSha = 'daily-motion.mp4 の SHA-256'
$out = Join-Path $env:TEMP ("BloodCue-Pixels-" + [guid]::NewGuid().ToString('N'))
./bloodcue-core/tests/native-video.ps1 -Product $label -ProbeSha256 $probeSha -MotionSha256 $motionSha -OutputDirectory $out
~~~

実際の D3D12 Video と XAudio2 を要求します。補助窓の移動・リサイズ、速度変更、全画面、複数のシークを確認します。一時停止中に 0 始まりの 120 枚目（IDR）、373 枚目（B）、65 枚目（B）、300 枚目（P）に順にシークし、`probe=landing-` に位置と種別を記録します。各地点で実際に表示した GPU の配列要素を確認し、可視範囲の全バイトを先頭から順に復号した独立の MF 参照画像と照合します。種別や時刻が違っても有効な画像は読み戻します。`probe=landing_detail` に生の時刻、補正量、選んだ画像と次の時刻、順序カウントを記録します。`probe=aperture-` の `observed` は照合値から識別した画像番号で、対象 8 枚に一致しないときは 0 です。`y` と `uv` は各面の相違バイト数です。各画像は 3,110,400 バイトで、成功時は `changed-0-peak-0` です。出力は `native-video.log` と、テスト用バックバッファーから作る `native-100.png`、`native-150.png` です。デスクトップは撮影しません。画素を読み戻す試行は速度比較から除きます。

### Stream で同じ GOP の HLS を確認する

Stream 診断版の展開先で実行します。上の `$probeSha`、`$motionSha` は Stream の値を使います。配信用の素材は CI で MP4 から映像・音声を再圧縮せずに分割し、各パケットの内容、相対 PTS・DTS、キーフレームと復号順を元の MP4 と照合しています。H.264 は 120 フレームずつの 8 GOP で、B フレームを含みます。Windows 側には FFmpeg は不要です。

~~~powershell
$manifestSha = 'render-hls/manifest.json の SHA-256'
$logs = Join-Path $env:TEMP ("BloodCue-HLS-" + [guid]::NewGuid().ToString('N'))
python tests/hls_render.py --probe-sha $probeSha --motion-sha $motionSha --manifest-sha $manifestSha --runs 4 --logs $logs --pixels
if ($LASTEXITCODE -ne 0) { throw 'HLS の検証に失敗しました' }
~~~

診断版では合成カタログとローカルの素材配信を使います。ログで映像処理を確認するときは行頭の `video=GPU` または `video=CPU` を読みます。`relaydiag` 行の `video` は映像のバイト数です。実際のループバック中継、Media Foundation、プレイヤーの操作・描画を通します。最初に映像 960 枚の読み取り、表示順、7 地点のシークで最初の IDR から目標フレームまでの選択を確認します。`probe=avc-landing-` は圧縮サンプルでの確認です。2 方式・2 速度をそれぞれ 4 回、実際の XAudio2 出力をミュートして測定します。`--pixels` では別プロセスで IDR と GOP の途中を前後にシークし、HLS 映像を MP4 の参照画像と照合します。ログと画像は指定した新規フォルダー内です。HLS の値は同じ診断版の 2 方式で比較し、通常版の MP4 の結果とは分けてください。CI 用の `--synthetic-pcm` は実機比較には使用しません。

### Windows CI の音声試験の読み方

通常の ZIP の試験は `verified` の `audio` と `audio_samples` に実際の音声端点の利用結果が出ます。音声端点のない環境では `audio=false`、`audio_samples=0` となり、実音声の検証には使えません。

別の検査用 EXE を使う `verified-synthetic-pcm` では、5 Mbps の 1080p60 動画から Media Foundation で実際に PCM を読み、倍速時も音程を保つ処理を通します。出力だけを独立した 48 kHz のテスト時計に差し替え、1 倍・2 倍で合図音の周波数、バッファー枯渇の有無、左右シークと提示後の時刻差を検査します。この結果には実際の音声端点やスピーカーの遅延は含まれません。D3D12 対応アダプターがなく D3D11 で動作を確認した場合は `confirmed-fallback-pcm` と区別します。検査用 EXE は通常のプレイヤー ZIP に含めません。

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
