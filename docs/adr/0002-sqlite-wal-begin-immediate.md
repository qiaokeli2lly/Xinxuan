# ADR 0002 · SQLite WAL + BEGIN IMMEDIATE（不用分布式数据库）

- 状态：已采纳（2026-12-30 记录）
- 相关：`core/db.py`、`core/tests/test_db_concurrency.py`

## 背景

单机桌宠，零预算。聊天写入、记忆抽取、上下文归档、面板查询会同时读写同一个 SQLite 库。

## 驱动

- 不引入需要运维的数据库；
- 不能因为锁冲突丢写或抛 `SQLITE_BUSY`；
- 要能用一个自测脚本证明并发安全。

## 选项

1. 默认 rollback journal 模式。
2. WAL + `BEGIN IMMEDIATE` 事务 + `busy_timeout`。
3. 引入 Postgres / Redis。

## 决定

采用选项 2：开启 WAL，写事务一律 `BEGIN IMMEDIATE`（写者串行、悲观），`busy_timeout=5000` 毫秒。`memories.version` 列只做变更计数，**不是** CAS 乐观并发控制。

> 更正记录：README 里的 "OCC" 指 Ortony–Clore–Collins 情绪评价模型（`core/services/psyche_engine.py`），与并发控制无关。

## 后果

- 好处：实测 800 次并发读改写全部成功、无 `SQLITE_BUSY_SNAPSHOT`；零运维；单文件备份。
- 代价：写是串行的，不适合高并发写（单机桌宠不需要）；WAL 会产生 `-wal` / `-shm` 副文件，备份必须一起拷贝。
- 风险：把 WAL 当成"可多机共享"是误用——WAL 不支持跨机器共享同一文件。

## 复审触发

出现多机部署需求，或写并发显著上升（单机场景下预计不会发生）。
