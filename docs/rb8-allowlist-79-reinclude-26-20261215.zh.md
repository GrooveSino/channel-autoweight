# 90 分钟期望范围改为 9 渠道 / 79 权能

2026-12-15 15:21（北京时间），Groove 在主站总领群点名本 Bot：「我们既然KRL加入来了，自动权重机就得把他包含进去」。

#26 已重新启用，当前名称 `[KRL]-GPT-0.15`，status=1，权重 45，8 个 abilities 均启用、priority=10，包含 `default/gpt-6.3-astra`。

本次只改本地期望名单、控制器范围和 STATE 基线，没有写生产，也没有中途 `--apply`。#26 权重保持 45，从下一轮原 90 分钟时刻起按与其他 GPT 相同的独立层调整。

新名单：`/workspace/ops/channel-weight-only/authorization/20261215-1521+0800-live79-reinclude-26-ability-keys.json`
SHA256：`9aae9bfe0a375862e40ef2afd821012e69e9491b73e2b72aedbcf78b02d90e53`

渠道：#2 [SWBS]-GPT-0.16、#23 [BL]-GPT-0.13、#26 [KRL]-GPT-0.15、#73 [HL]-GPT-0.13、#101 [HL]-GPT-0.16、#67 [BL]-CC-1.1、#68 [HL]-CC-1.1、#72 [HL]-CC-0.9、#106 [MDKJ]-CC-0.9。

#23/#73/#101 已关闭的 `gpt-6.3-astra` 继续排除。旧 71 键文件保留不改写。
