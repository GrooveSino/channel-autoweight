# 主站 90 分钟调权期望名单：64 → 69（纳入 gpt-6.3-astra）

- 授权：Groove 1:1 选择卡 t101s845，2026-12-12 14:05（北京时间），原文「纳入这 5 个 gpt-6.3-astra 权能，期望名单从 64 改成 69」。
- 动作：只扩本地 allowlist / 控制器断言 / STATE 快照；不写生产；不跑 apply / preflight。
- 新键：#2/#23/#26/#73/#101 的 default / gpt-6.3-astra。
- 新名单：/workspace/ops/channel-weight-only/authorization/20261212-1405+0800-live69-include-gpt63-astra-ability-keys.json
- SHA256：0bdae812ddafafb691010978928545b1019c1b1a678085b7df5fea5076a9535c
- 旧 64 键文件保留不改写。
- 未决：#73 gpt-6.1-terra 本地仍 enabled=True（生产 False）；#26 新权能生产 priority=9（validate 仍要求 10）。
