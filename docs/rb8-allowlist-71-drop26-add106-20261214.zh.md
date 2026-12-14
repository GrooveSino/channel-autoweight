# RB8 期望名单：71 键（移出 #26，纳入 #106）

- 授权：Groove 1:1 2026-12-14 11:16（北京时间）t106u / pt106u
- 决定：以现在的为准；移出已停用 #26 [KRL]-GPT-0.16；移出 #23/#73/#101 已关闭 gpt-6.3-astra；#106 [MDKJ]-CC-0.9 已接入则第一时间纳入（不改其权重 2）
- 新名单：\`/workspace/ops/channel-weight-only/authorization/20261214-1116+0800-live71-drop26-add106-ability-keys.json\`
- SHA256：\`0834c7e2091f729d44b55e2ca138f2a21e53734fdddc69b3a9b07254ad8a23e5\`
- 旧 69 键文件保留不改写
- 渠道（8）：#2 [SWBS]-GPT-0.16、#23 [BL]-GPT-0.13、#73 [HL]-GPT-0.13、#101 [HL]-GPT-0.16、#67 [BL]-CC-1.1、#68 [HL]-CC-1.1、#72 [HL]-CC-0.9、#106 [MDKJ]-CC-0.9
- GPT ids：2,23,73,101；CC ids：67,68,72,106（priority 7）
- QUERY 过滤 #23/#73/#101 上已关闭 default/gpt-6.3-astra，管理像 71 键；生产那些行保持关闭不删
- STATE 已对齐生产（含 #73 terra enabled=False）
- 本变更未写生产；未运行 \`rb8.py --apply\`
- 备份与回滚：\`/workspace/ops/rb8-v2-20261125/baseline-drop26-add106-71-20261214/\`
