# 授权名单由 71 收缩为 65：去掉已删除的 [SJ]-GPT-0.13（2026-12-06，北京时间 UTC+8）

- 授权：Groove 于 2026-12-06 在❤️🧠主站总领要求今晚 23:59（北京时间）前删除 GPT 的 SJ-0.13 渠道；主站删除渠道 #32 后，Leader 只读确认 channels/abilities 均为 0，并要求权重侧移出调权清单、提交推送、不中途 `--apply`。
- 先行事实：2026-12-06 19:16:42 只读快照确认：`id=32` 或 name=`[SJ]-GPT-0.13` 行数 0；`abilities.channel_id=32` 行数 0；#2/#23/#26/#73 仍启用；#83 `测试-[SJ]-GPT-0.20` 未碰。保留范围内生产为 7 渠 65 权能，键集与旧 71 键名单去掉 SJ 的 6 键后完全一致；[HL]-GPT-0.13 / default / gpt-6.1-terra 仍为 enabled=False；[SWBS]-GPT-0.16 / default / gpt-6.1-terra 仍在且为 enabled=True。
- 新 65 键 = 现行 71 键名单去掉且仅去掉渠道 #32 `[SJ]-GPT-0.13` 的全部 6 个 ability keys。不得误用 2026-11-21 那份尚未纳入 SWBS terra 的旧 71 键文件。旧 t85u 71 键文件保留为历史，不覆写。今晚 23:59 才下架的 GPT-5.6-sol / gpt-5.6-terra 等名称本次不移出清单。
- 本次不对生产做 weight/enabled/models 等 UPDATE，不跑 `--apply` / `--preflight`。正式入口仍是 `python3 /workspace/ops/rb8-v2-20261125/rb8.py --apply`。下一轮按原 90 分钟时刻才写入。
- 部署侧修订备份：`/workspace/ops/rb8-v2-20261125/baseline-sj-removed-65-20261206/`
- 修订前 manifest SHA256：`6bcdd351a1ab9142fb5d1350daed7ad60bb3bd978779dce4615809c5b3389674`
- 修订后 manifest SHA256：`cc0a7b396965b892ec279716f240b7c51f49d8d999a6d87106b931c7c9ab051f`（已写入 acceptance.json）

## 规则变更（窄）

1. 官方授权名单由 71 收缩为 65，只去掉已删除的 [SJ]-GPT-0.13（channel id 32）及其 6 个 abilities。必须保留 [SWBS]-GPT-0.16 / default / gpt-6.1-terra。未知额外键仍失败。
2. `policy.json` / 控制器日志范围与 GPT profile 去掉 id 32；CC 不变。
3. `validate()` 仍然仅当渠道名为 [HL]-GPT-0.13、group=default、model=gpt-6.1-terra 时允许 enabled=False。其他授权 abilities 仍须 enabled=True。
4. 生成的 SQL 仍然只 UPDATE weight，不写 enabled、priority、status、group、models 或 name。
5. 控制器入口将完整键数断言改为 7 渠 / 65 键。`verify_install()` 的 `main_sha` 仍钉在 `88e0646`（与现场 runner 相同，本次不扩大钉死范围）。

## 写后核对

- 控制器 Python 10 项回归通过（含：名单 65 且含 SWBS terra、不含 SJ channel 32、不含 BL default codex-auto-review；HL terra 停用且 SWBS terra 启用时 validate 通过且 SQL 只改 weight；停用其他键失败；额外非名单键失败）。
- 隔离 PostgreSQL17 builder 0/50 apply+rollback 通过（production_access false）。
- 未执行生产 `--apply`，未改生产 weight/status/enabled/priority/models。
