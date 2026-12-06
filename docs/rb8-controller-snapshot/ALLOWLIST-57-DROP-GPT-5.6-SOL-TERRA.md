# 授权名单由 65 收缩为 57：去掉已下架的 GPT-5.6-sol / gpt-5.6-terra（2026-12-07，北京时间 UTC+8）

- 授权：Groove 于 2026-12-07 04:42（北京时间）答复问题卡 t90s698：「收到 57，按原时刻恢复，不要中途调权」「把名单从65收到57，再按原90分钟时刻恢复，不要中途调权」。
- 先行事实：2026-12-07 04:44:25 只读快照确认：保留范围内生产为 7 渠 57 权能；相对旧 65 键名单正好缺少、也只缺少 8 个 gpt-5.6-sol/terra 键；无额外键。[HL]-GPT-0.13 / default / gpt-6.1-terra 仍为 enabled=False；[SWBS]-GPT-0.16 / default / gpt-6.1-terra 仍在且为 enabled=True。#83 `测试-[SJ]-GPT-0.20` 未碰。已删 [SJ]-GPT-0.13 (#32) 仍不在。
- 新 57 键 = 现行 65 键名单去掉且仅去掉上述 8 个 ability keys。必须保留 SWBS gpt-6.1-terra。旧 65 键 sj-removed 文件保留为历史，不覆写。
- 本次不对生产做 weight/enabled/models 等 UPDATE，不跑 `--apply` / `--preflight`。正式入口仍是 `python3 /workspace/ops/rb8-v2-20261125/rb8.py --apply`。下一轮按原 90 分钟时刻才写入。
- 部署侧修订备份：`/workspace/ops/rb8-v2-20261125/baseline-5.6-removed-57-20261207/`
- 修订前 manifest SHA256：`cc0a7b396965b892ec279716f240b7c51f49d8d999a6d87106b931c7c9ab051f`
- 修订后 manifest SHA256：`3086eef95915bfcfd309fbf416a54ffc87e8525246d7df41fe21a526d23d8524`（已写入 acceptance.json）
- `verify_install()` 的 `main_sha` 仍钉在 `88e0646`（与现场 runner 相同，本次不扩大钉死范围）。

## 规则变更（窄）

1. 官方授权名单由 65 收缩为 57，只去掉四条 GPT 渠道上的 gpt-5.6-sol 与 gpt-5.6-terra。必须保留 [SWBS]-GPT-0.16 / default / gpt-6.1-terra。未知额外键仍失败。
2. 渠道集合仍为 7（ids 2/23/26/67/68/72/73）；`policy.json` 渠道集合不变。
3. `validate()` 仍然仅当渠道名为 [HL]-GPT-0.13、group=default、model=gpt-6.1-terra 时允许 enabled=False。其他授权 abilities 仍须 enabled=True。
4. 生成的 SQL 仍然只 UPDATE weight，不写 enabled、priority、status、group、models 或 name。
5. 控制器入口将完整键数断言改为 7 渠 / 57 键。

## 写后核对

- 控制器 Python 10 项回归通过（含：名单 57 且含 SWBS terra、不含 gpt-5.6-sol/terra、不含 SJ channel 32、不含 BL default codex-auto-review；HL terra 停用且 SWBS terra 启用时 validate 通过且 SQL 只改 weight；停用其他键失败；额外非名单键失败）。
- 隔离 PostgreSQL17 builder 0/50 apply+rollback 通过（production_access false）。
- 未执行生产 `--apply`，未改生产 weight/status/enabled/priority/models。
