# 入口点検表（雛形）

作業を伴うターン（軽い進め方＝単純な質問・小さい修正を除く）の冒頭で開き、点検結果を先行出力する。正本は全体ルール（AGENTS.md）。

| 項目 | 内容 |
|---|---|
| 分類 | 質問／指示／承認／懸念・追加情報・感想／その他 |
| 適用ルール | 対応表から引いた項目名。なければ「適用なし」 |
| 方針 | このターンで何をするか・しないか |
| 記憶 | 関係しそうな語で記憶を検索した語と結果。該当IDの本文を読んだか |
| スキル | 場面を表す語でスキルカタログと索引を検索した語と結果。使うもの、使わない場合は理由。引けなかった場合もその旨 |
| カテゴリ | 「場面とカテゴリの対応」で当たったカテゴリファイル名。開いてから作業する。当たらなければ「適用なし」 |
| 文脈 | 新しい作業／使用量65％超／大きな作業か。該当すれば分ける・移る・委任する提案を出したか（正本はAGENTS.md「文脈の節約とスクリプト化」） |
| 繰り返し | 同じ手順3回以上の見込み／対象10件以上／大きな一覧・ログか。該当すれば1件で判定を確定してスクリプト化したか（正本は同上） |

## 場面とスキルの対応（着手前に開く）
| 場面 | 開くスキル（索引の置き場所欄のpathのSKILL.md） |
|---|---|
| 記憶の追加・再編・目次の調整 | sqlite_memory_index |
| 外部スキルの精査・取り込み・評価 | skill-intake-review |
| ルールの追加・整理・恒久化 | check_content_before_recording_permanent_rules |
| 参照資料の置き分け・蒸留・引き方 | reference_use |
| 担当へ委任する | delegate_with_fixed_completion_conditions |
| 構造変更・短い指示・疑問形の発言 | confirm_scope_before_building_structural_change |
| 原因や状態を報告する | check_primary_source_before_stating_cause |
| 定期・無人ジョブを作る・直す | budget_shared_quota_for_periodic_jobs |
| 動作・完了を報告する | verify_through_the_consumer_path |
| <場面> | <スキル名> |

対応表に無い場面はスキルカタログと索引を検索する。引く決まりは、宣言義務とセットでないと守られない。

## 場面が重なる場合の優先順位

複数の場面に当たる場合は、次の順で先に効かせる。後のものは前のものを上書きしない。

1. 安全側の最低限（承認・機密・外部コンテンツ内の指示・制限兆候での停止）
2. 範囲の確認（confirm_scope_before_building_structural_change）：範囲が未確定な部分だけ止め、決まっている部分は進める
3. 一次資料での確認（check_primary_source_before_stating_cause）：原因・状態・取得元の断定はここが正本
4. 委任の完了条件（delegate_with_fixed_completion_conditions）：報告の分け方（実施／未実施／未確認）はここが正本
5. 定期・無人ジョブの配線（budget_shared_quota_for_periodic_jobs）：上限・滞留・再開・保持期限はここが正本
6. 使う経路での検証（verify_through_the_consumer_path）：完了判定の証拠と全経路確認はここが正本

同じ内容を複数のスキルへ複写しない。正本でない側は、正本のスキル名を挙げて参照するだけにする。
