# 授权名单由 72 收缩为 71：去掉已有意删除的 [BL]-GPT-0.13 / default / codex-auto-review

2026-12-03 13:47（北京时间 UTC+8），Groove 以 t85u 授权：该项是有意删除，「因为这玩意儿似乎是废的，因此被我删了。」据此把权能名单和 STATE 基线从 72 收缩为 71，去掉且仅去掉 [BL]-GPT-0.13 / group=default / model=codex-auto-review，随后按原 90 分钟时刻恢复调权。

新 71 键名单等于现行 72 键名单去掉这一把键，必须保留 [SWBS]-GPT-0.16 / default / gpt-6.1-terra。`validate()` 仍只允许 [HL]-GPT-0.13 / default / gpt-6.1-terra 为 enabled=False；其他授权 abilities 仍须启用；未知额外键仍失败；SQL 只 UPDATE weight。`verify_install()` 的 `main_sha` 仍钉在 `88e0646`，本次未改该钉。

正式 runner 仍在 `/workspace/ops/rb8-v2-20261125/rb8.py`。本仓库快照同步控制器断言（8 渠 71 键）、测试与验收说明，故意省略生产库身份、配置、71 键授权清单、STATE 与导出日志。

本次不跑生产 `--apply` / `--preflight`，不改生产 enabled、models、权重或其他非 weight 字段。详情见 `docs/rb8-controller-snapshot/ALLOWLIST-71-DROP-BL-CODEX-AUTO-REVIEW.md`。
