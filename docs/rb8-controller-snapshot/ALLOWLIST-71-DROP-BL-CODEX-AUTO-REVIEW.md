# 授权名单由 72 收缩为 71：去掉已有意删除的 BL codex-auto-review（2026-12-03，北京时间 UTC+8）

- 授权：Groove 于 2026-12-03 13:47（北京时间 UTC+8）回答 t85u：「有意删除的，因为这玩意儿似乎是废的，因此被我删了。」据此把 [BL]-GPT-0.13 / group=default / model=codex-auto-review 视为有意删除，将权能名单和 STATE 基线从 72 收缩为 71，完成验收与提交推送后，按原时刻恢复 90 分钟调权。
- 先行事实：自 2026-12-01 21:08 起，正式入口因生产缺这一把键（8 渠 71 权能，对不上已验收的 72 键名单）在写权前停止。2026-12-03 13:50:15 只读快照再次确认：缺的恰是上述键，该渠 models 也不含该项；其余 71 条权能字段与另外 7 条渠道与第 186 轮已验证回读一致；[HL]-GPT-0.13 / default / gpt-6.1-terra 仍为 enabled=False；[SWBS]-GPT-0.16 / default / gpt-6.1-terra 仍在且为 enabled=True。冻结权重未变。
- 新 71 键 = 现行 72 键名单去掉且仅去掉上述 BL 键。不得误用 2026-11-21 那份尚未纳入 SWBS terra 的旧 71 键文件。旧 72 键文件保留为历史，不覆写。
- 本次不对生产做 weight/enabled/models 等 UPDATE，不跑 `--apply` / `--preflight`。正式入口仍是 `python3 /workspace/ops/rb8-v2-20261125/rb8.py --apply`。下一轮按原 90 分钟时刻才写入。
- 部署侧修订备份：`/workspace/ops/rb8-v2-20261125/baseline-bl-codex-review-71-20261203/`
- 修订前 manifest SHA256：`b420d393b7b6f1d33e8117f1cdb77c73176196279ec23795acbc05b65799ace1`
- 修订后 manifest SHA256：`6bcdd351a1ab9142fb5d1350daed7ad60bb3bd978779dce4615809c5b3389674`（已写入 acceptance.json）

## 规则变更（窄）

1. 官方授权名单由 72 收缩为 71，只去掉已有意删除的 [BL]-GPT-0.13 / default / codex-auto-review。必须保留 [SWBS]-GPT-0.16 / default / gpt-6.1-terra。未知额外键仍失败。
2. `validate()` 仍然仅当渠道名为 [HL]-GPT-0.13、group=default、model=gpt-6.1-terra 时允许 enabled=False。其他授权 abilities 仍须 enabled=True。
3. 生成的 SQL 仍然只 UPDATE weight，不写 enabled、priority、status、group、models 或 name。
4. 控制器入口将完整键数断言改回 71。`verify_install()` 的 `main_sha` 仍钉在 `88e0646`（与 2026-11-26 未知项修订后的现场 runner 相同，本次不扩大钉死范围）。

## 写后核对

- 控制器 Python 10 项回归通过（含：名单 71 且含 SWBS terra、不含 BL default codex-auto-review；HL terra 停用且 SWBS terra 启用时 validate 通过且 SQL 只改 weight；停用其他键失败；额外非名单键失败）。
- 隔离 PostgreSQL 17 的 weight-only 0/50 apply+条件回滚通过，未连生产，并覆盖上述名单与例外。
- 未跑生产 `--apply` / `--preflight`。本地 STATE 已按 13:50:15 只读快照去掉该键并对齐该渠 models，保持 HL terra 为 enabled=False；last_run 仍指向第 186 轮已验证回读 `rb8-20261201-193641+0800`。

## 例程

90 分钟例程 45-gpt-cc 保持原时刻，不在本次改例程定义或触发器。候选说明已把 72 键路径改为现行 71 键名单；若线上 routine prompt 仍写死 72 键，需由父 Bot 更新提示文本。单独 KRL 例程保持暂停。
