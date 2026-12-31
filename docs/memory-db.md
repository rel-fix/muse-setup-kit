# 記憶のツール

ツールは [tools/memory-db/](../tools/memory-db/) にあります。手順の正本はスキル [sqlite_memory_index](../skills/sqlite_memory_index/SKILL.md) です。

- 本体：SQLite 1ファイル（id、section、summary、body、created、updated、deadline、status、source、uses、last_used、valid_from、valid_to、recorded_at。全文検索はFTS5 trigram）
- 目次：IDと1行の説明だけ。説明は対象＋状態＋期限の形で1行に収まる長さで書く。目次表示では改行を空白に置き換え、80文字を超えた分は末尾を「…」で切って表示する（データベース内の説明自体は切らない）
- ツール（mem.py）：search（全文検索の結果を先に置き、不足分を類似検索で補う。全文検索で見つからなかった語は空振りとして記録）／similar（文字n-gram TF-IDF＋SVD、numpyのみ）／get（使用回数と最終使用日を記録）／show（時間の属性付き）／add／update（前の版をhistoryへ閉じて残す）／supersede（旧事実を閉じて置き換える）／close（事実を終わらせる）／asof（時点Tで信じていたことを引く）／index（目次を作り直す）／count／misses／reorg
- 表：search_misses（引いて見つからなかった語）、history（書き換える前の版）、relations（同じ案件の記憶同士の結び付き）
- 時間付き事実と類似検索の出所は @hAru_mAki_ch の投稿「Ontology SQLite」（部分採用。型付けと推論は取り込んでいない）
- 時間付き事実：valid_from／valid_toは事実が成り立つ期間（valid_toは終了時刻、NULLは現在も成り立つ）、recorded_atはその版を記録した時刻。古い事実は消さず閉じ、目次と現在の検索から外してasofで引ける形にする。deadline（やることの期限）とは別物
- 定期（daily.py）：毎日定時に控え作成（7日分保持）、期限切れとvalid_to経過分の完了移行、目次の作り直し。消す前に控えを取る。systemdタイマーの雛形は tools/memory-db/systemd/ にあります（パスは自分の環境に合わせて置き換える）
- 学びの振り分け：失敗・訂正・教訓は書く前に「lint・スクリプト・実行時チェックにできるか」を問い、できれば仕組みへ入れてノートは書かない。残りは記憶／スキル／Todoへ振り分け、書く判定は「別の作業のプロンプトにも入れたいか」。追加時は重複・矛盾を照合し、報告に振り分け先と判定理由を明記する（出所は poteto/brainmaxxing の reflect、部分採用）
- 監査基準：毎日の機械再編とは分け、定期の見直しで意味の判断を行う。残す基準は「無いと確実に間違える／頻出／影響大」、分類は古い・重複・低価値・冗長・孤立で、古いものは消さず閉じ、削除は承認後。直すものが3件未満なら分類別件数だけ記録して早期終了し、新しい原則は「独立・証拠2件以上・行動可能」をすべて満たす場合だけ作る（出所は poteto/brainmaxxing の meditate、部分採用）
- 検索試験：よく引く語で正しい記憶が上位に入るかを定期的に確かめる。ツール自体の動作確認は `python3 tools/memory-db/test_mem.py`
- 注意：期限は自動抽出しない。`add` の期限引数か、後から付ける場合は明示して入れる（出来事の日付と混同しない）。状態と出所は `add --status/--source` と `status` コマンドで手で付ける。説明の自動補完はしない
- 時刻：ローカル時刻のISO文字列で統一する。SQLの現在時刻関数はUTCのため使わない（閉じた事実がUTCとの差の分だけ現在の検索に残る）
- 検索試験の語と期待するIDは、ツールと同じフォルダの search_test.tsv に残し、月1回の監査と検索の変更時に測り直す
- 記憶データベース本体と控えは公開リポジトリへ入れない（.gitignore 済み）
- 端の挙動：supersede は旧IDが存在しない、または既に閉じている場合はエラーになり、新しい記憶も関係も作らない。update は閉じた事実を復活させない（新しい事実として add するか、現在も成り立つ事実を supersede する）。将来の日付で閉じる予約（valid_toが未来）の事実は update でき、valid_to はそのまま残る
