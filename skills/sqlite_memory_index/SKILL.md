---
name: sqlite_memory_index
description: "記憶の本体をSQLiteへ置き、MEMORY.mdには検索IDと1行の説明だけを残す。常駐文脈を減らしたいときに使う。"
---

# sqlite_memory_index（記憶の目次化）

## 形
- 本体：SQLite 1ファイル（`<memory-db>/memory.db`。id、section、summary、body、created、updated、deadline、status、source、uses、last_used。全文検索はFTS5 trigram）
- 目次：`MEMORY.md`（IDと1行の説明だけ）
- 道具：`<memory-db>/mem.py`（search / get / add / update / index / count / misses / reorg）。定期処理は `<memory-db>/daily.py`

`<memory-db>` は道具を置いたフォルダに置き換える。個人の値や環境固有のパスは指示本体へ入れず、実行時の参照にする。

## 使い方
- 作業開始時、関係しそうな語で `python3 <memory-db>/mem.py search "<語>"` を引き、該当IDの本文を `get <id>` で読む。引いた語と結果を着手時の報告に宣言する
- 新しい記憶は `add` でデータベースへ追加し、目次へIDと1行を足す。本文をMEMORY.mdへ書かない
- 書き換えは `update` を使う（前の版が history 表に残る）
- 毎日定時に重複を再編する。再編で消す前に控えを取り、戻せる形にする（daily.py が控え作成、期限切れの完了移行、目次の作り直しを行う）
- 検索試験：よく引く語で正しい記憶が上位に入るかを定期的に確かめる（`test_mem.py` が道具自体の動作確認）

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
