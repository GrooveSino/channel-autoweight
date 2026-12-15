# RB8 本地控制器快照（不含生产密文）

这是 2026-12-06 移除已删除 `[SJ]-GPT-0.13` 后的独立观察层控制器逻辑快照（65 键 / 7 渠），供 `rb8/main-v2-20261125` 分支同步。此前包含 2026-12-03 t85u 的 71 键收缩、2026-11-29 t83s542 的 72 键扩展与 HL terra 停用例外，以及 2026-11-26 pt80u 的 unknown 修订。

- 正式运行入口仍是云电脑上的 `/workspace/ops/rb8-v2-20261125/rb8.py`。该目录的 `weight_sql.py`（含生产库身份）、应用 config、65-key 授权清单、STATE 与 runs/export 日志故意不放入本公共仓库。
- 因此本目录不能单独对生产调权，也不包含可连接生产库的身份校验文件。
- `test_rb8.py` 覆盖 65 键名单含 [SWBS]-GPT-0.16 / default / gpt-6.1-terra、不含已删除的 [SJ]-GPT-0.13（channel 32）、不含 [BL]-GPT-0.13 / default / codex-auto-review、仅 [HL]-GPT-0.13 / default / gpt-6.1-terra 允许停用、其他停用或额外键仍失败、SQL 只改 weight；以及 unknown 不再单独禁升、救援仍只阻上调、风险帽与 ±6。完整隔离 PostgreSQL 验收与 `weight_sql.py` 留在正式部署目录。
- 同步的 `rb8.py` 只含 SSH 主机别名与只读导出 SQL，不含密钥、token 或 system_identifier。

## 2026-12-06 allowlist 71→65

See [ALLOWLIST-65-DROP-SJ-GPT-0.13.md](./ALLOWLIST-65-DROP-SJ-GPT-0.13.md). Production deleted `[SJ]-GPT-0.13` (id 32); official allowlist is now 65 keys / 7 channels. `verify_install()` still pins `main_sha` to `88e0646`. Manifest SHA256 `cc0a7b396965b892ec279716f240b7c51f49d8d999a6d87106b931c7c9ab051f`.

## 2026-12-07 t90s698

Allowlist 65→57: drop only gpt-5.6-sol / gpt-5.6-terra on SWBS/BL/KRL/HL. Keep SWBS gpt-6.1-terra and HL gpt-6.1-terra enabled=False exception. No production --apply. See ALLOWLIST-57-DROP-GPT-5.6-SOL-TERRA.md.

## 2026-12-10 allowlist 55→64

See [../rb8-allowlist-64-restore-cc9-20261210.zh.md](../rb8-allowlist-64-restore-cc9-20261210.zh.md). Production again has the nine CC old-model abilities on #67/#68/#72; official allowlist is now 64 keys / 8 channels. `verify_install()` still pins `main_sha` to `88e0646`.
- 2026-12-12 t101s845: expand expected scope to live 8 channels / 69 abilities (+5 gpt-6.3-astra). No production write. #73 terra local enabled=True still not aligned; #26 gpt-6.3-astra live priority=9 recorded, validate not relaxed.

## 2026-12-14 t106u live71
See ../rb8-allowlist-71-drop26-add106-20261214.zh.md. Controller snapshot synced from /workspace/ops/rb8-v2-20261125 after Python+isolated PG acceptance. No production write.

2026-12-15：期望范围改为 9 渠道 / 79 权能，重新纳入 #26 [KRL]-GPT-0.15。见 docs/rb8-allowlist-79-reinclude-26-20261215.zh.md。
