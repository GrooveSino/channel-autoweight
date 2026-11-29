# 授权名单扩至 72 键，并为 HL terra 停用开窄例外（2026-11-29，北京时间 UTC+8）

- 授权：Groove 于 2026-11-29 16:35（北京时间 UTC+8）回答 t83s542，把 [SWBS]-GPT-0.16 / group=default / model=gpt-6.1-terra 纳入权能名单，并调整校验，使 [HL]-GPT-0.13 / group=default / model=gpt-6.1-terra 的 enabled=False 不再导致失败，然后按原时刻恢复 90 分钟调权。
- 先行事实：15:04 Groove 确认 HL terra 停用是其旨意；15:07 只更新了本地 STATE 快照。16:30:33 正式入口因 abilities 为 72 而非 71，在测算与写库前停止。新键在 16:30 只读导出中为 enabled=True、weight=46，与该渠当前权重相同。渠 models 字段仍不含该模型；本次未获权修改 models。
- 本次不对生产做 weight/enabled/models 等 UPDATE，不跑 `--apply`。正式入口仍是 `python3 /workspace/ops/rb8-v2-20261125/rb8.py --apply`。下一轮按原 90 分钟时刻才写入。
- 部署侧修订备份：`/workspace/ops/rb8-v2-20261125/baseline-swbs-terra-72-20261129/`
- 修订前 manifest SHA256：`d2f0c23dfade8d796ca524a703fc86db49714c5e703dd637dbb9a7da124abdd3`
- 修订后 manifest SHA256：`b420d393b7b6f1d33e8117f1cdb77c73176196279ec23795acbc05b65799ace1`（已写入 acceptance.json）

## 规则变更（窄）

1. 官方授权名单由 71 扩至 72，只增加已核实的 [SWBS]-GPT-0.16 / default / gpt-6.1-terra。旧 71 键文件保留为历史，不覆写。未知额外键仍失败。
2. `validate()` 仅当渠道名为 [HL]-GPT-0.13、group=default、model=gpt-6.1-terra 时允许 enabled=False。其他授权 abilities 仍须 enabled=True。意外停用其他键仍失败。
3. 生成的 SQL 仍然只 UPDATE weight，不写 enabled、priority、status、group、models 或 name。
4. 控制器入口将完整键数断言改为 72。`verify_install()` 的 `main_sha` 仍钉在 `88e0646`（与 2026-11-26 未知项修订后的现场 runner 相同，本次不扩大钉死范围）。

## 写后核对

- 控制器 Python 10 项回归通过（含：名单 72 且含 SWBS terra；HL terra 停用且 SWBS terra 启用时 validate 通过且 SQL 只改 weight；停用其他键失败；额外非名单键失败）。
- 隔离 PostgreSQL 17 的 weight-only 0/50 apply+条件回滚通过，未连生产，并覆盖上述名单与例外。
- 未跑生产 `--apply` / `--preflight`。本地 STATE 已按 16:41:26 只读快照（与 16:30 导出 canon 相同）补上新键，并保持 HL terra 为 enabled=False；last_run 仍指向第 152 轮已验证回读 `rb8-20261129-132946+0800`。

## 例程

90 分钟例程 45-gpt-cc 保持原时刻，不在本次改例程定义。候选说明已把 71 键路径改为 72 键现行名单。
