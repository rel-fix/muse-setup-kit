# 記憶のツール

ツールは [tools/memory-db/](../tools/memory-db/) にあります。本書はツール仕様（コマンド、表、端の挙動、定期処理）だけを置き、判断手順（時間付き事実の意味、学びの振り分け、監査基準）の正本はスキル [sqlite_memory_index](../skills/sqlite_memory_index/SKILL.md) です。

- 本体：SQLite 1ファイル（id、section、summary、body、created、updated、deadline、status、source、uses、last_used、valid_from、valid_to、recorded_at。全文検索はFTS5 trigram）
- 目次：IDと1行の説明だけ。説明は対象＋状態＋期限の形で1行に収まる長さで書く。目次表示では改行を空白に置き換え、80文字を超えた分は末尾を「…」で切って表示する（データベース内の説明自体は切らない）
- ツール（mem.py）：search（全文検索の結果を先に置き、不足分を類似検索で補う。全文検索で見つからなかった語は空振りとして記録）／similar（文字n-gram TF-IDF＋SVD、numpyのみ）／get（使用回数と最終使用日を記録）／show（時間の属性付き）／add／update（前の版をhistoryへ閉じて残す）／supersede（旧事実を閉じて置き換える）／close（事実を終わらせる）／asof（時点Tで信じていたことを引く）／index（目次を作り直す）／count／misses／reorg
- 表：search_misses（引いて見つからなかった語）、history（書き換える前の版）、relations（現時点では supersede の置き換え関係の記録だけ。関係だけ結ぶ relate コマンドがあり、a が新しい方・b が古い方（向きは supersede と同じ）。関係は relations コマンドで引く）
- スキーマ版数：PRAGMA user_version に記録する。ツールより新しい版数のデータベースは開かずに止まる
- get --no-touch：使用回数と最終使用日を記録せずに読む。監査と検索試験用で、通常の読み取りでは使わない（使用記録が実態より少なくなるため）
- 終了コード：0は正常、1は見つからない・値が不正、2は使い方の誤り
- 復旧：控えから戻す前に現在の控えを取り、承認を得てから戻す。戻す控えは件数が取れることを先に確認し、戻した後は件数、目次の作り直し、検索試験で確認する。daily.py は控えが読めない場合と目次の行数がデータベースと合わない場合に止まり、目次を置き換えない。同時実行はデータベース横のロックファイルで防ぎ、残ったロックは自動で消さず報告する
- 時間付き事実と類似検索の出所は @hAru_mAki_ch の投稿「Ontology SQLite」（部分採用。型付けと推論は取り込んでいない）
- 定期（daily.py）：毎日定時に移行前の控え作成（SQLiteの控え機能、7日分保持。世代削除は再編成功後）、期限切れ（active）とvalid_to経過分の完了移行、期限を過ぎたwaitingの報告、目次の作り直し（一時ファイル経由で置き換え）。将来のvalid_fromを持つ事実は現在の目次と検索に出ない。systemdタイマーの雛形は tools/memory-db/systemd/ にあります（パスは自分の環境に合わせて置き換える）
- ツール自体の動作確認は `python3 tools/memory-db/test_mem.py`。配線の機械判定はキット側から `python3 tools/doctor.py <配置先>`（判定結果の提示だけで、自動では直さない）
- 注意：期限は自動抽出しない。`add` の期限引数か、後から付ける場合は明示して入れる（出来事の日付と混同しない）。状態と出所は `add --status/--source` と `status` コマンドで手で付ける。説明の自動補完はしない
- 時刻：ローカル時刻のISO文字列で統一する。SQLの現在時刻関数はUTCのため使わない（閉じた事実がUTCとの差の分だけ現在の検索に残る）
- 検索試験の語と期待するIDは、ツールと同じフォルダの search_test.tsv に残し、月1回の監査と検索の変更時に測り直す
- 記憶データベース本体と控えは公開リポジトリへ入れない（.gitignore 済み）
- 端の挙動：supersede は旧IDが存在しない、または既に閉じている場合はエラーになり、新しい記憶も関係も作らない。update は閉じた事実を復活させない（新しい事実として add するか、現在も成り立つ事実を supersede する）。将来の日付で閉じる予約（valid_toが未来）の事実は update でき、valid_to はそのまま残る
