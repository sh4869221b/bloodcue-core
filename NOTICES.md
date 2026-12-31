# 出典とライセンス

BloodCue Local（旧 Niconeon Blood）、BloodCue Stream と BloodCue Core の共通表記です。[利用条件](LICENSE.md) も参照してください。

このリポジトリには、アプリケーション全体に適用するライセンスを設定していません。各ライセンスの適用範囲は、以下に示すそれぞれの著作物です。ソースの公開によってアプリケーション全体の再配布や改変を一律に許諾するものではありません。

- [Niconeon v0.1.25](https://github.com/sh4869221b/niconeon/tree/9b3723deb8d24b27a42277713578a2205491f18f) の操作仕様、動作テスト、コメントの取得手順、保存時の検証方法を参照しました。BloodCue ではページスクリプトを使用しません。同期デモの sync.mp4 と試験用の silent.mp4 は同版の testdata にある作者の合成素材です。Core が sync.mp4 を、Local が silent.mp4 を管理します。silent.mp4 は開発用です。
- Local の `testdata/bars-*.mp4` は検査専用です。FFmpeg 7.1.5 の `smptebars` フィルター出力を libx264 で符号化した 3 秒の無音映像です。ダウンロードした映像や音楽、外部の DLL、FFmpeg 自体は含みません。検査用の 4 ファイルはアプリの ZIP にも含みません。
- BloodCue のロゴとアプリアイコンは、本プロジェクトのためのデザイン案から新たに作図しました。SVG と 9 サイズの Windows ICO は Core の tools/render-icons.py から再生成できます。
- [niconico-mygo-shared v0.3.4](https://github.com/sh4869221b/niconico-mygo-shared/tree/f65ac295d2f79bfcbcd0cda8c0ffdfa9a0cb33a5) の comment、commenttext、danmaku、テーマ処理と WebView2 の設計を参照しました。[元の出典](https://github.com/sh4869221b/niconico-mygo-shared/blob/f65ac295d2f79bfcbcd0cda8c0ffdfa9a0cb33a5/NOTICES.md) には Desktop MyGo、MyGo、その他の原著作物の情報があります。MyGo の表記は [MyGo-LICENSE](notices/MyGo-LICENSE) に収録しました。
- 仕様の比較には [Niconeon v0.1.26](https://github.com/sh4869221b/niconeon/tree/75396c8bc3609462778b487f3bdb1f3a7bd2a1b9)、[Niconico Desktop MyGo v0.4.27](https://github.com/sh4869221b/niconico-desktop-mygo/tree/902a3b34b1673a76a281bbb2b93e0d63a01f205b)、[niconico-mygo-shared v0.3.5](https://github.com/sh4869221b/niconico-mygo-shared/tree/f247fe4d8bce8c46fbe24ace2864a343b3398951) を参照しました。検索・視聴リクエスト、画面の状態、一覧・NG の挙動を Blood で実装しています。旧製品の Go 実装、公式の動画やコメントを同梱していません。
- 起点となった BloodNiconeon-PureBlood-pitch-x64-rc2.zip の SHA-256 は `8e530aeffd3e51d142f39b09056d67ce65d6ce710f41b5b4683c2ae446fa0692` です。Blood の WSOLA と Windows ネイティブ再生経路を引き継ぎました。
- [Blood 0.0.29](https://github.com/anomalyco/blood/tree/e81cbcb1b714fe58b5f7105029795fb684385674) の標準ライブラリと pkg/regex を使用します。[MITライセンス](notices/LICENSE)、[Unicodeライセンス](notices/UNICODE-LICENSE.txt)、[Blood配布物の第三者表記](notices/THIRD-PARTY-NOTICES.md) を収録しています。これらの表記はアプリケーション全体への再配布許諾を意味しません。
- Microsoft Windows、Media Foundation、Direct3D、Direct2D、DirectWrite、XAudio2、WebView2 は各権利者の製品です。インストール済みのシステム機能を利用します。コンパイラー、SDK、WebView2 Runtime、Go のランタイム、外部の実行補助プログラムは同梱していません。
