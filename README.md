# muse-setup-kit

[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3-blue?logo=python&logoColor=white)](https://www.python.org/)
[![storage](https://img.shields.io/badge/storage-SQLite-blue?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Ko-fiで寄付する](https://img.shields.io/badge/Ko--fi-%E5%AF%84%E4%BB%98%E3%81%99%E3%82%8B-FF5E5B?logo=kofi&logoColor=white)](https://ko-fi.com/rel_fix)
[![OFUSEで応援する](https://img.shields.io/badge/OFUSE-%E5%BF%9C%E6%8F%B4%E3%81%99%E3%82%8B-FF8C42)](https://ofuse.me/f9357f40)

## 概要

長く使うAIエージェントのセットアップと運用のためのキットです。主対象はMuseで、常駐文脈・スキル登録・クラウドブラウザのような具体的な話はMuseの環境を前提に書いています。記憶・ルール・スキルの分け方のような中身は、他のエージェント環境でも使えます。使うほど記憶・ルール・スキルが増える前提で、すべてを常駐させると文脈が膨らむため、増えた分を常駐から分け、場面が来たら必要なものだけを開く形を、雛形・スキル・ツール一式でまとめています。引く決まりは、宣言の段階とセットでないと守られません。

元々ある機能と重なる部分は正本を1つに決め、止められないものはキット側を取り込まず、導入形（最小／完成形（旧称：部分）／記憶DB移行形（旧称：フル））で部分導入できます。記憶は、最小・完成形では既存の仕組みを正本とし、記憶DB移行形ではデータベースを正本として既存の記憶ファイルは索引にします。移行は目次が常駐文脈を圧迫し始めたときに検討します。

記憶をデータベースで管理する仕組みは他にもあります。ここでは、常駐文脈を少なく保つ運用の形として、ルールやスキル、委任や定期ジョブの手順、冪等性、足す前に組み直す、旧経路の扱い、委任の区切りといった運用原則と合わせてまとめています。

## 同梱するもの

記憶の部分は記憶DB移行形だけが対象です。索引・使用記録・評価一覧・開き忘れ記録は、索引がスキル登録の正本の場合だけ置き、キット側で管理する分と候補だけが対象です。登録側が正本の場合は置かず、既存の登録との二重登録にはしません。

<table>
<thead><tr><th width="18%">対象</th><th width="52%">形</th><th width="30%">置き場所</th></tr></thead>
<tbody>
<tr><td>記憶の持ち場</td><td>記憶が増えたら移行を検討する段階導入。本体はSQLite、目次ファイルは常駐段階を下げていない分の検索IDと1行だけ（下げた分は検索で引く。waitingと期限付きは下げない）。時間付き事実（古い事実は消さず閉じて時点指定で引く）、類似検索、学びの振り分け、月1回の監査基準を含む。毎日定時に控え作成・期限切れ（active）とvalid_to経過分（waitingを含む）の完了移行と、期限を過ぎたwaitingの報告（期限だけでは完了にしない）・目次の作り直しを行い、空振り記録と使用記録、検索試験で調整する</td><td><a href="skills/sqlite_memory_index/SKILL.md">sqlite_memory_index</a><br><a href="tools/memory-db/mem.py">tools/memory-db</a><br><a href="docs/memory-db.md">docs/memory-db.md</a></td></tr>
<tr><td>ルールのカテゴリ分け</td><td>全体には毎回必要なものと「場面とカテゴリの対応表」だけを置き、場面限定はカテゴリファイルへ分ける。宣言は入口点検表の段階に従う</td><td><a href="templates/AGENTS.md">templates/AGENTS.md</a><br><a href="templates/agents/category.md">templates/agents/category.md</a><br><a href="templates/intake_checklist.md">templates/intake_checklist.md</a><br><a href="skills/check_content_before_recording_permanent_rules/SKILL.md">check_content_before_recording_permanent_rules</a></td></tr>
<tr><td>スキルの置き場所</td><td>場面限定はカテゴリごとの置き場所へ置き、正本（登録側または索引）へ登録する。着手前に場面を表す語で検索し、語と結果を入口点検表の宣言の段階で宣言する</td><td><a href="templates/skill-library/INDEX.md">templates/skill-library/INDEX.md</a></td></tr>
<tr><td>スキルの取捨選択・統合・分割</td><td>増やし続けず置き換える。省いて薄くしない。同じ内容は長所を組み合わせてより良い形を作る。矛盾を出さない。場面が違うものは使い分けを明記する</td><td><a href="skills/skill-intake-review/SKILL.md">skill-intake-review</a></td></tr>
<tr><td>文脈の節約とスクリプト化</td><td>新しい作業・使用量65％超・大きな作業の前に、分ける／移る／委任する提案を出す。同じ手順3回以上の見込み・対象10件以上・大きな一覧／ログは、1件で判定を確定してスクリプト化し、件数・失敗・結論だけ読む。判定の正本は入口点検表で、templates/AGENTS.md には判定を書かない</td><td><a href="templates/AGENTS.md">templates/AGENTS.md</a><br><a href="templates/intake_checklist.md">templates/intake_checklist.md</a></td></tr>
<tr><td>参照知識の使い方</td><td>置き分け、蒸留、場面での引き方と証跡。精査手順とは場面で使い分ける</td><td><a href="skills/reference_use/SKILL.md">reference_use</a></td></tr>
<tr><td>運用の手順</td><td>委任の完了条件、範囲の確認、一次資料での確認、定期・無人ジョブの上限と滞留対処、使う経路での検証</td><td><a href="skills/delegate_with_fixed_completion_conditions/SKILL.md">delegate_with_fixed_completion_conditions</a><br><a href="skills/confirm_scope_before_building_structural_change/SKILL.md">confirm_scope_before_building_structural_change</a><br><a href="skills/check_primary_source_before_stating_cause/SKILL.md">check_primary_source_before_stating_cause</a><br><a href="skills/budget_shared_quota_for_periodic_jobs/SKILL.md">budget_shared_quota_for_periodic_jobs</a><br><a href="skills/verify_through_the_consumer_path/SKILL.md">verify_through_the_consumer_path</a></td></tr>
<tr><td>仕組みの調査と説明（任意）</td><td>探索を分けて並行に調べ、仕組みを説明する。コードを扱う環境向けの任意スキル</td><td><a href="skills/codebase-explanation/SKILL.md">codebase-explanation</a></td></tr>
<tr><td>配線の機械判定</td><td>必須ファイルの実在、置換漏れ、索引とカテゴリのpath実在、記録ファイルの形式、記憶の正本記録と導入形の一致、分岐と合わない記録ファイルの配置、常駐目次とデータベースの照合、検索表の中身のずれ（両方向）と検索試験（実検索の経路で判定し、言い回しの行は未判定として分ける）、データベースの型と値の妥当性、個人記録がgitに追跡・未無視になっていないこと、記録とデータベース（表の中身とスキーマ定義）に秘密らしい形が入っていないことを判定する。ツールとキットスキルは静的な形ではなくキット原本との一致と版数で確認し、実際に動くかは一時フォルダと一時データベースで実行して確かめる（追加・検索・秘密の拒否・waitingを完了にしないこと・下げた分が検索で引けて目次に出ないこと・控えと目次の生成・export（既存ファイルへ上書きせず、.jsonl以外へ書かないこと）／import（空のデータベースへだけ入り、既存データへの合流は未対応で拒否すること）・読み取りが作成も移行もしないこと）。systemdは記録がsystemdの場合に、systemdの置き場所へ日次ユニットが設置されているか（配置先の写しだけでは配線なし。優先側のマスクは問題になる）だけを判定し、実効設定・有効化・タイマーの稼働はdoctorで判定せず未確認と出して手で `systemctl cat/is-enabled/list-timers` で確かめる（終了コード3で、合格にはならない）。git確認が失敗した場合、登録側が正本の場合、既存の記憶・既存のタスク管理・既存の定期実行のような配置先の外の実体も未確認として出す。個人記録は入れ子のリポジトリと記録した目次・記録した文書台帳（名前によらない）も対象にする。原本と違うスクリプトは実行しない。安全側の最低限と429判定の正本は全体ルール1か所で、全スキルは冒頭に安全側の最低限の一般文と正本への参照だけを置き、禁止先や秘密の種類の一覧は複写せず、429の見分け自体はdoctorで単体判定せず手で確認する未確認として出す。スキルのdescriptionは存在と形式（閉じたfrontmatter内の1行の空でない値）だけを判定し、意味（いつ使うかが書けているか）は長さで代用せず未確認として手で確かめる。秘密のパターンはtemplates/secret_patterns.txtが正本で、全導入形で全体ルールと同じフォルダへ置き、mem.pyが全体ルールと同じフォルダの写し（記録した置き場所が配置先の外ならツール横の写し）を実行時に読み（欠けたら入口で止まる。他の祖先フォルダの同名ファイルでは代用しない）、doctorはキット原本の同じファイルを読む。読めない場合は秘密走査を未確認とする。一覧に無い名前の個人記録は判定せず未確認として出し、git statusで手で確かめる。templates/配下や記録した置き場所以外のsecret_patterns.txtも個人記録として判定し、フォルダ名やファイル名やリンクの形で除外しない（リンク先が範囲外でも、置かれた名前と場所で判定する。秘密らしい名前のフォルダ配下、.aws／.ssh自体、__pycache__配下、個人記録の名前のフォルダ配下、末尾に空白やドットが付いた名前も個人記録として判定する）。カテゴリ対応表にカテゴリファイルの行が無い形、索引が正本の場合にキットスキルが2か所に置かれた形・索引の行が無い／2行ある形・索引のpathが別のスキルを開く形（よく使うスキルの常駐側配置は索引のpathが実物を指せばよい）、任意スキルを置いたのに索引へ登録していない形、最小形に任意スキルを含むキットスキルを置いた形、カテゴリ対応表の先が空・雛形のままの形、任意スキルの参照ファイルの改変、記憶DB移行形でない形に残った記憶ツールの記録欄（未置換の雛形を含む）と記憶ツール一式（test_mem.pyと日次ユニットを含む）と入口点検表のデータベース記憶の行、記憶DB移行形で全体ルールと入口点検表からデータベース記憶への経路が消えた形、未置換の記録雛形（依頼一覧・評価一覧等）、索引に候補段階の行がある形も問題として出す。文書台帳は記録欄の有無・重複・値と、台帳を置く場合の列の形・全列の雛形残り・置き場所の重複（表記ゆれとリンク先が同じ分も同一として判定する）・削除可否の値・置き場所と索引pathの実在だけを判定し、「置かない」は判定も未確認も出さず、「既存の仕組み」は未確認として出す。既存の自動記憶が止まったことと月1回監査の配線は配置先の外の実体として未確認に残す。走査できない形式の記録は秘密走査を未確認として出す。キット側から実行する。自動では直さない</td><td><a href="tools/doctor.py">tools/doctor.py</a></td></tr>
<tr><td>文書とフォルダの持ち場</td><td>案件フォルダ、生成物、一時ファイル、控えは置き場所を先に決めてから作る。正本は1つ、最新版を識別できる形にし、保管期限と廃棄の決まりを持ち、廃止したものは印を付けて現行と混ぜない。完成形・記憶DB移行形では文書台帳の記録を必須とし、台帳のpath／既存の仕組み／置かない、のどれかを必ず選ぶ（既存の構成・台帳があれば既存が正本で二重に作らない。最小形には入れない）。移したら参照を繋ぎ直し、旧アドレスの残存0件と参照先の実在を照合する。削除は台帳で削除可と明記したものだけを候補とし、それでも承認と参照確認を通す（台帳の削除可は削除の許可そのものではない）</td><td><a href="templates/AGENTS.md">templates/AGENTS.md</a><br><a href="templates/document_registry.md">templates/document_registry.md</a></td></tr>
<tr><td>書き方と記録</td><td>例は環境の実例をそのまま入れず一般的な言い方へ直す。案は思いつきを並べず、効果が測れるか、手間に対して使う場面があるかを添える。ルールは出所を分け、曖昧さの削除を全面禁止や例外の新造にしない</td><td><a href="templates/AGENTS.md">templates/AGENTS.md</a><br><a href="skills/check_content_before_recording_permanent_rules/SKILL.md">check_content_before_recording_permanent_rules</a></td></tr>
</tbody>
</table>

## 併用を推奨する外部ツール

スキルを取り込む前の機械検査は、このキットには同梱していません。上流のツールのため、各自で導入してください。

<table>
<thead><tr><th width="18%">対象</th><th width="52%">形</th><th width="30%">置き場所</th></tr></thead>
<tbody>
<tr><td>スキル取り込みの機械検査</td><td>仕様適合と既知パターンの最初の検査（MIT）</td><td><a href="https://github.com/Anas912847/skillcheck">Anas912847/skillcheck</a></td></tr>
<tr><td>スキルのセキュリティ監査</td><td>難読化や外部送信などの証拠付き判定とスコア（ライセンス未確認）</td><td><a href="https://github.com/thiennhant95/agent-skills/tree/main/skill-firewall">thiennhant95/skill-firewall</a></td></tr>
<tr><td>指示ファイルの走査</td><td>秘密情報の混入、注入、広すぎる権限の検出（Apache-2.0）</td><td><a href="https://github.com/cachly-dev/agent-rules-audit">cachly-dev/agent-rules-audit</a></td></tr>
</tbody>
</table>

使い分けは[skill-intake-review](skills/skill-intake-review/SKILL.md)の「機械検査」に書いてあります。

## 新規エージェントへの渡し方

新しいAIエージェントへは、このリポジトリのURLと一緒に、次の指示を渡してください。

```text
このリポジトリでセットアップしてください。SETUP.md の手順に従い、配置前に計画とファイル一覧を提示し、個人の値は聞いてから入れてください。既存ファイルは上書きせず、差分を提示してください。
```

## セットアップ

記憶のツールを使う場合の前提はPython 3です。標準ライブラリのみで動き、類似検索だけ任意でnumpyを使います（無ければ全文検索のみに戻ります）。

導入形は、最小（全体ルール、カテゴリファイル、入口点検表、秘密パターンだけ。スキル登録とタスク管理は既存のまま）、完成形（Muse向けの既定。既存の仕組みを正本として組み込む）、記憶DB移行形（記憶のデータベース管理まで）の3つから判定します。判定表は[SETUP.md](SETUP.md)の冒頭にあります。手順の正本も[SETUP.md](SETUP.md)です。概要は、全体ルールとカテゴリファイル、入口点検表、スキル（索引が正本の場合は索引と置き場所、登録側が正本の場合は既存の登録方法）を配置し、配線を確認する形です。記憶のツールと毎日定時の処理、月1回の監査は、記憶の正本をキット側に決めた場合だけ設置します。個人の値や環境固有の内容は雛形へ入れず、実行時の参照にしてください。状態や説明の自動判定は誤判定が多いため、手で付けるものだけにします。記憶データベース本体と控え、移行の生成物、その他の個人記録は公開リポジトリへ入れないでください。キットの `.gitignore` はキットをcloneしたフォルダの中でだけ効くため、配置先がgit管理下の場合は、配置先リポジトリの `.gitignore` へ統合する手順（[SETUP.md](SETUP.md)）を行ってください。

## 運用

- 作業開始時：入口点検表で分類し、記憶とスキルを場面を表す語で検索する。宣言は段階化する（軽い進め方は宣言なし、通常作業は分類・検索語と結果・開いたカテゴリファイルを1行、外部作用や不可逆な作業だけ全項目。判定の正本は入口点検表）
- スキルを取り込むとき：精査4点を確認し、既存の似たスキルと照合してから置き場所を決める（[skill-intake-review](skills/skill-intake-review/SKILL.md)）
- 使ったスキルは正本側の使用記録へ残し、使われていないものは置き場所と正本の登録を見直す
- 毎日定時（記憶DB移行形の場合）：控え作成、期限切れ（active）とvalid_to経過分（waitingを含む）の完了移行、期限を過ぎたwaitingの報告（期限だけでは完了にしない）、目次の作り直し（[docs/memory-db.md](docs/memory-db.md)）。空振り記録を見て目次の説明へ言葉を足す
- 秘密の入口：秘密そのものは、すべての記録へ入れない（禁止先の正本は全体ルールの安全側の最低限で、一覧は複写しない）。秘密は専用の保管場所に置き、記録には項目名と有無だけを書く。入ってしまったら漏えいとして失効・交換し、すべての記録（履歴と控えを含む）から除去する
- 月1回：文書台帳を置いた場合は台帳と実フォルダを照合し、保管期限を過ぎたものと廃止したものを現行と分ける。記憶DB移行形の場合は記憶の監査（[sqlite_memory_index](skills/sqlite_memory_index/SKILL.md) の監査基準）と検索試験（search_test.tsv の語と期待するID）。削除は承認を得てから行う。取り込んでいない場合は、目次が常駐文脈を圧迫していないか、検索の空振りが増えていないか、記憶が手で見直せない量になっていないかを確認し、移行を検討する
- キットの更新：適用した版（コミットまたは取得日）を記録しておき、更新時は差分だけを1ファイルずつ当て、個人の値と環境固有の直しを残す。手順は[SETUP.md](SETUP.md)の「キットを更新する」

## 向いていないもの

- 短期間だけ使うエージェント。分ける手間に対して使う場面がありません
- ファイルを開いて読む仕組みが無い環境。索引とカテゴリファイルが効きません
- 記憶やルールを手で調整したくない場合。検索の空振りと使用記録を見て直す前提です
- 既存の自動記憶・自動整理を止められない環境で、記憶まで置き換えたい場合。その場合は記憶の部分を取り込まず、ルールとスキルの部分だけを取り込む形になります。元々ある機能と重なる部分は、どれも正本を1つに決め、止められないものはキット側を取り込みません

## 開発の応援

このキットは無料です。役に立ったら開発の応援をいただけると助かります。

[![Ko-fiで寄付する](https://img.shields.io/badge/Ko--fi-%E5%AF%84%E4%BB%98%E3%81%99%E3%82%8B-FF5E5B?logo=kofi&logoColor=white)](https://ko-fi.com/rel_fix)
[![OFUSEで応援する](https://img.shields.io/badge/OFUSE-%E5%BF%9C%E6%8F%B4%E3%81%99%E3%82%8B-FF8C42)](https://ofuse.me/f9357f40)

## ライセンス

MIT（[LICENSE](LICENSE)）
