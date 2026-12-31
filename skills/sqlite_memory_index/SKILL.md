---
name: sqlite_memory_index
description: "記憶の本体をSQLiteへ置き、MEMORY.mdには検索IDと1行の説明だけを残す。常駐文脈を減らしたいときに使う。"
---

# sqlite_memory_index（記憶の目次化）

## 形
- 本体：SQLite 1ファイル（`<memory-db>/memory.db`。id、section、summary、body、created、updated、deadline、status、source、uses、last_used、valid_from、valid_to、recorded_at。全文検索はFTS5 trigram）
- 目次：`MEMORY.md`（IDと1行の説明だけ）
- 道具：`<memory-db>/mem.py`（search / similar / get / show / add / update / supersede / close / asof / index / count / misses / reorg）。定期処理は `<memory-db>/daily.py`

`<memory-db>` は道具を置いたフォルダに置き換える。個人の値や環境固有のパスは指示本体へ入れず、実行時の参照にする。

## 使い方
- 作業開始時、関係しそうな語で `python3 <memory-db>/mem.py search "<語>"` を引き、該当IDの本文を `get <id>` で読む。引いた語と結果を着手時の報告に宣言する
- 新しい記憶は `add` でデータベースへ追加し、目次へIDと1行を足す。本文をMEMORY.mdへ書かない
- 書き換えは `update` を使う（前の版が history 表に残る）
- 毎日定時に重複を再編する。再編で消す前に控えを取り、戻せる形にする（daily.py が控え作成、期限切れの完了移行、目次の作り直しを行う）
- 検索試験：よく引く語で正しい記憶が上位に入るかを定期的に確かめる（`test_mem.py` が道具自体の動作確認）。言い回しを変えた語でも測り、全文検索のみと比べて悪くならないことを確かめる

## 注意
- エージェント側の自動の記憶整理はMEMORY.mdと日次メモリが対象で、データベース内の本文はその整理に乗らない。再編は自分たちの定期処理で担う
- 目次だけになると開き忘れが文脈の欠けになる。検索を作業開始時の手順に入れ、宣言義務とセットにする。引く決まりは、宣言義務とセットでないと守られない
- 移行前のMEMORY.mdは控えを残してから移行する

## 実測例
- 移行前MEMORY.md：51,916バイト、94件
- 目次：約7,000〜9,000バイト（説明の長さで変わる）

## 属性
- deadline：期限。過ぎたら再編で完了へ移し目次から外す。日付の自動抽出は「期限・まで」の近くにあるものだけを拾う（出来事の日付と混同しない）
- status：active／waiting（判断待ち）／done（完了）。目次に出すのはactiveとwaitingだけ
- source：本人／メール等。出所が推測のものは確定として扱わない
- uses・last_used：開かれた回数と日。長く開かれていないものは目次から下げ、よく開くものは常駐側へ上げる判断材料にする

## 検索の空振り・履歴・関連
- search_misses：引いて見つからなかった語を記録し、目次の説明へ足すべき言葉を判断する材料にする
- history：説明や本文を書き換える前に前の版を残す
- relations：同じ案件の記憶同士を結ぶ（a、b、kind）
- 説明は対象＋状態＋期限の形で書く。短い説明は開く判断ができないため補う
- 状態や説明の自動判定・自動補完は誤判定が多いため、手で付けるものだけにする

## 時間付き事実
- valid_from／valid_to：事実が成り立つ期間。valid_toは終了時刻（その時刻からは成り立たない）、NULLは現在も成り立つ
- recorded_at：その版を記録した時刻。valid_fromと分けることで、「時点Tで信じていたこと」（recorded_at<=Tで期間がTを含む版、history内も含む）と「今の真実」を分けて引ける（`mem.py asof <日付> [語]`。日付だけならその日の終わり）
- 古い事実は消さず閉じる：置き換えは `supersede`（旧を閉じ、新とrelationsのsupersedesで結ぶ）、終わりだけなら `close`。閉じた事実は目次と現在の検索から外れ、asofでは引ける
- 書き換え（update）は前の版をhistoryへ閉じて残す（valid_to=書き換え時刻）。列が無い既存データベースでは、valid_from／recorded_atを作成時刻で補う
- 期限（deadline）とvalid_toは別物：deadlineはやることの期限、valid_toは事実が成り立たなくなる時刻。再編（daily.py／reorg）はどちらも過ぎたら完了へ移す

## 類似検索
- 文字n-gram（2〜3文字）TF-IDF＋SVD（64次元、要約を3倍重み付け）。numpyのみでモデル配布は不要。numpyが無ければ全文検索だけに戻る
- searchは全文検索の結果を先に置き、不足分だけ類似検索で補う。全文検索の順位を押し出さないため、既存の検索試験は悪くならない
- 空振り記録は「全文検索で見つからなかった語」を記録する（類似検索で補えた場合も記録する）。言い回しの違いで外れる事例の材料にする
- 型付け（クラス・関係の宣言）と推論は入れていない。relationsは同じ案件の結び付きとsupersedesだけに使う
