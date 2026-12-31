# muse-setup-kit

[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Ko-fiで寄付する](https://img.shields.io/badge/Ko--fi-%E5%AF%84%E4%BB%98%E3%81%99%E3%82%8B-FF5E5B?logo=kofi&logoColor=white)](https://ko-fi.com/rel_fix)
[![OFUSEで応援する](https://img.shields.io/badge/OFUSE-%E5%BF%9C%E6%8F%B4%E3%81%99%E3%82%8B-FF8C42)](https://ofuse.me/f9357f40)

長く使うAIエージェントのセットアップと運用のためのキットです。常駐文脈を少なく保ち、場面が来たら必要なものだけを開く形を、雛形・スキル・ツール一式でまとめています。

## なぜ

記憶、ルール、スキルをすべて常駐させると、使うほど文脈が膨らみます。場面限定のものを外へ分け、索引から引く形にすると、常駐分を増やさずに増やせます。引く決まりは、宣言義務とセットでないと守られません。

記憶をデータベースで管理する仕組みは他にもあります。ここでは、常駐文脈を少なく保つ運用の形として、ルールやスキル、委任や定期ジョブの手順と合わせてまとめています。

## 同梱するもの

<table>
<thead><tr><th width="18%">対象</th><th width="52%">形</th><th width="30%">置き場所</th></tr></thead>
<tbody>
<tr><td>記憶の持ち場</td><td>本体はSQLite、目次ファイルは検索IDと1行だけ。時間付き事実（古い事実は消さず閉じて時点指定で引く）、類似検索、学びの振り分け、月1回の監査基準を含む。毎日定時に控え作成・期限切れの完了移行・目次の作り直しを行い、空振り記録と使用記録、検索試験で調整する</td><td><a href="skills/sqlite_memory_index/SKILL.md">sqlite_memory_index</a><br><a href="tools/memory-db/mem.py">tools/memory-db</a><br><a href="docs/memory-db.md">docs/memory-db.md</a></td></tr>
<tr><td>ルールのカテゴリ分け</td><td>全体には毎回必要なものと「場面とカテゴリの対応表」だけを置き、場面限定はカテゴリファイルへ分ける。開いたファイル名を宣言する</td><td><a href="templates/AGENTS.md">templates/AGENTS.md</a><br><a href="templates/agents/category.md">templates/agents/category.md</a><br><a href="templates/intake_checklist.md">templates/intake_checklist.md</a><br><a href="skills/check_content_before_recording_permanent_rules/SKILL.md">check_content_before_recording_permanent_rules</a></td></tr>
<tr><td>スキルの置き場所</td><td>場面限定はカテゴリごとの置き場所と索引へ。着手前に場面を表す語で検索し、語と結果を宣言する</td><td><a href="templates/skill-library/INDEX.md">templates/skill-library/INDEX.md</a></td></tr>
<tr><td>スキルの取捨選択・統合・分割</td><td>増やし続けず置き換える。省いて薄くしない。同じ内容は長所を組み合わせてより良い形を作る。矛盾を出さない。場面が違うものは使い分けを明記する</td><td><a href="skills/skill-intake-review/SKILL.md">skill-intake-review</a></td></tr>
<tr><td>文脈の節約</td><td>新しい作業・使用量65％超・大きな作業の前に、分ける／移る／委任する提案を出す。判定の正本は templates/AGENTS.md、入口点検表は短い判定質問だけを持つ</td><td><a href="templates/AGENTS.md">templates/AGENTS.md</a><br><a href="templates/intake_checklist.md">templates/intake_checklist.md</a></td></tr>
<tr><td>スクリプト化</td><td>同じ手順3回以上の見込み・対象10件以上・大きな一覧／ログは、1件で判定を確定してスクリプト化し、件数・失敗・結論だけ読む。判定の正本は templates/AGENTS.md</td><td><a href="templates/AGENTS.md">templates/AGENTS.md</a><br><a href="templates/intake_checklist.md">templates/intake_checklist.md</a></td></tr>
<tr><td>参照知識の使い方</td><td>置き分け、蒸留、場面での引き方と証跡。精査手順とは場面で使い分ける</td><td><a href="skills/reference_use/SKILL.md">reference_use</a></td></tr>
<tr><td>運用の手順</td><td>委任の完了条件、範囲の確認、一次資料での確認、定期・無人ジョブの上限と滞留対処、使う経路での検証</td><td><a href="skills/delegate_with_fixed_completion_conditions/SKILL.md">delegate_with_fixed_completion_conditions</a><br><a href="skills/confirm_scope_before_building_structural_change/SKILL.md">confirm_scope_before_building_structural_change</a><br><a href="skills/check_primary_source_before_stating_cause/SKILL.md">check_primary_source_before_stating_cause</a><br><a href="skills/budget_shared_quota_for_periodic_jobs/SKILL.md">budget_shared_quota_for_periodic_jobs</a><br><a href="skills/verify_through_the_consumer_path/SKILL.md">verify_through_the_consumer_path</a></td></tr>
<tr><td>案の出し方</td><td>思いつきを並べない。効果が測れるか、手間に対して使う場面があるかを添える。良い案が思いつかないならそう言う</td><td><a href="templates/AGENTS.md">templates/AGENTS.md</a></td></tr>
</tbody>
</table>

## 併用を推奨する外部ツール

スキルを取り込む前の機械検査は、このキットには同梱していません。上流のツールのため、各自で導入してください。

<table>
<thead><tr><th width="18%">対象</th><th width="52%">形</th><th width="30%">置き場所</th></tr></thead>
<tbody>
<tr><td>スキル取り込みの機械検査</td><td>仕様適合と既知パターンの最初の検査（MIT）</td><td><a href="https://github.com/Anas912847/skillcheck">github.com/Anas912847/skillcheck</a></td></tr>
<tr><td>スキルのセキュリティ監査</td><td>難読化や外部送信などの証拠付き判定とスコア</td><td><a href="https://github.com/thiennhant95/agent-skills/tree/main/skill-firewall">github.com/thiennhant95/skill-firewall</a></td></tr>
<tr><td>指示ファイルの走査</td><td>秘密情報の混入、注入、広すぎる権限の検出（Apache-2.0）</td><td><a href="https://github.com/cachly-dev/agent-rules-audit">github.com/cachly-dev/agent-rules-audit</a></td></tr>
</tbody>
</table>

使い分けは[skill-intake-review](skills/skill-intake-review/SKILL.md)の「機械検査」に書いてあります。

## 新規エージェントへの渡し方

新しいAIエージェントへは、このリポジトリのURLと一緒に、次の指示を渡してください。

```text
このリポジトリでセットアップしてください。SETUP.md の手順に従い、配置前に計画とファイル一覧を提示し、個人の値は聞いてから入れてください。既存ファイルは上書きせず、差分を提示してください。
```

## セットアップ

前提はPython 3です。記憶のツールは標準ライブラリのみで動き、類似検索だけ任意でnumpyを使います（無ければ全文検索のみに戻ります）。

1. `templates/AGENTS.md` を全体ルールとして置き、対応表のカテゴリを自分の作業に合わせて直す。`<memory-db>` はツールを置いたフォルダに置き換える
2. `templates/agents/category.md` を複製し、場面限定のルールを入れる
3. `templates/intake_checklist.md` を入口点検表として置き、場面とスキルの対応を自分のスキルに合わせて直す
4. `templates/skill-library/INDEX.md` を索引とし、場面限定スキルを `skill-library/<カテゴリ>/<名前>/` へ置いて索引にpathを登録する。`skills/` の9件も同じ形で置く（よく使うものだけ常駐側のスキル置き場所へ）。あわせて `templates/usage.tsv` を `skill-library/usage.tsv`、`templates/evaluation_list.md` を `skill-library/evaluation_list.md`、`templates/todo.md` を全体ルールと同じフォルダ、`templates/search_test.tsv` を記憶のツールと同じフォルダへ置く
5. 記憶のツールの動作を確認し、最初の記憶を入れる

```bash
python3 tools/memory-db/test_mem.py
python3 tools/memory-db/mem.py add "進行中" "最初の記憶" "本文をここに書く"
python3 tools/memory-db/mem.py search "記憶"
python3 tools/memory-db/mem.py index
```

6. 毎日定時に `tools/memory-db/daily.py` を回す（控え作成、期限切れの完了移行、目次の作り直し。消す前に控えを取る）。systemdタイマーの雛形は `tools/memory-db/systemd/` にあります

個人の値や環境固有の内容は雛形へ入れず、実行時の参照にしてください。状態や説明の自動判定は誤判定が多いため、手で付けるものだけにします。記憶データベース本体と控えは公開リポジトリへ入れないでください（.gitignore 済み）。

## 運用

- 作業開始時：入口点検表で分類し、記憶とスキルを場面を表す語で検索し、語と結果、開いたカテゴリファイル名を宣言する
- スキルを取り込むとき：精査4点を確認し、既存の似たスキルと照合してから置き場所を決める（[skill-intake-review](skills/skill-intake-review/SKILL.md)）
- 使ったスキルは使用記録へ残し、使われていないものは置き場所と索引を見直す
- 毎日定時：控え作成、期限切れの完了移行、目次の作り直し。空振り記録を見て目次の説明へ言葉を足す
- 月1回：記憶の監査（sqlite_memory_index の監査基準）と検索試験（search_test.tsv の語と期待するID）。削除は承認を得てから行う
- キットの更新：適用した版（コミットまたは取得日）を記録しておき、更新時は差分だけを1ファイルずつ当て、個人の値と環境固有の直しを残す。手順は[SETUP.md](SETUP.md)の「キットを更新する」

## 向いていないもの

- 短期間だけ使うエージェント。分ける手間に対して使う場面がありません
- ファイルを開いて読む仕組みが無い環境。索引とカテゴリファイルが効きません
- 記憶やルールを手で調整したくない場合。検索の空振りと使用記録を見て直す前提です

## 開発の応援

このキットは無料です。役に立ったら開発の応援をいただけると助かります。

[![Ko-fiで寄付する](https://img.shields.io/badge/Ko--fi-%E5%AF%84%E4%BB%98%E3%81%99%E3%82%8B-FF5E5B?logo=kofi&logoColor=white)](https://ko-fi.com/rel_fix)
[![OFUSEで応援する](https://img.shields.io/badge/OFUSE-%E5%BF%9C%E6%8F%B4%E3%81%99%E3%82%8B-FF8C42)](https://ofuse.me/f9357f40)

## ライセンス

MIT（[LICENSE](LICENSE)）
