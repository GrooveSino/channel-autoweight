# 授权名单扩至 72 键，并为 [HL]-GPT-0.13 的 gpt-6.1-terra 停用开窄例外

2026-11-29 16:35（北京时间 UTC+8），Groove 以 t83s542 授权：把 [SWBS]-GPT-0.16 / group=default / model=gpt-6.1-terra 纳入权能名单，并调整校验，使 [HL]-GPT-0.13 / group=default / model=gpt-6.1-terra 停用不再导致失败，随后按原 90 分钟时刻恢复调权。

正式 runner 仍在 `/workspace/ops/rb8-v2-20261125/rb8.py`。本仓库快照同步控制器断言（8 渠 72 键）、测试与验收说明，故意省略生产库身份、配置、72 键授权清单、STATE 与导出日志。

规则是窄的：只增加这一把已核实新键；只允许上述 HL terra 键为 enabled=False；其他授权 abilities 仍须启用；未知额外键仍失败；SQL 只 UPDATE weight。`verify_install()` 的 `main_sha` 仍钉在 `88e0646`，与 2026-11-26 之后的现场 runner 一致。

本次不跑生产 `--apply`，不改生产 enabled、models、权重或其他非 weight 字段。详情见 `docs/rb8-controller-snapshot/ALLOWLIST-72-HL-TERRA-EXCEPTION.md`。
