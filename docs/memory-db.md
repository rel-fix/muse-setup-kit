# 記憶の道具

道具は [tools/memory-db/](../tools/memory-db/) にあります。手順の正本はスキル [sqlite_memory_index](../skills/sqlite_memory_index/SKILL.md) です。

- 本体：SQLite 1ファイル（id、section、summary、body、created、updated、deadline、status、source、uses、last_used、valid_from、valid_to、recorded_at。全文検索はFTS5 trigram）
- 目次：IDと1行の説明だけ。説明は対象＋状態＋期限の形
- 道具（mem.py）：search（全文検索の結果を先に置き、不足分を類似検索で補う。全文検索で見つからなかった語は空振りとして記録）／similar（文字n-gram TF-IDF＋SVD、numpyのみ）／get（使用回数と最終使用日を記録）／show（時間の属性付き）／add／update（前の版をhistoryへ閉じて残す）／supersede（旧事実を閉じて置き換える）／close（事実を終わらせる）／asof（時点Tで信じていたことを引く）／index（目次を作り直す）／count／misses／reorg
- 表：search_misses（引いて見つからなかった語）、history（書き換える前の版）、relations（同じ案件の記憶同士の結び付き）
- 時間付き事実：valid_from／valid_toは事実が成り立つ期間（valid_toは終了時刻、NULLは現在も成り立つ）、recorded_atはその版を記録した時刻。古い事実は消さず閉じ、目次と現在の検索から外してasofで引ける形にする。deadline（やることの期限）とは別物
- 定期（daily.py）：毎日定時に控え作成（7日分保持）、期限切れとvalid_to経過分の完了移行、目次の作り直し。消す前に控えを取る。systemdタイマーの雛形は tools/memory-db/systemd/ にあります（パスは自分の環境に合わせて置き換える）
- 検索試験：よく引く語で正しい記憶が上位に入るかを定期的に確かめる。道具自体の動作確認は `python3 tools/memory-db/test_mem.py`
- 注意：期限の自動抽出は「期限・まで」の近くにある日付だけ。状態は手で付けるものだけ。説明の自動補完はしない
- 記憶データベース本体と控えは公開リポジトリへ入れない（.gitignore 済み）
