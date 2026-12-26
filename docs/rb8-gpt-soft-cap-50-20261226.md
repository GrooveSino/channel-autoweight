# GPT 渠道常规权重软上限统一改为 50（2026-12-26）

- 授权：Groove 2026-12-26 23:52（北京时间）：「gpt权重数值最高全都改为50即可。」
- 变更：操作员软上限配置中 GPT 渠道 #2 [SWBS]-GPT-0.16、#23 [BL]-GPT-0.13、#73 [HL]-GPT-0.13、#108 [BL]-GPT-0.1-6.3A（已停用、不在受管范围）的 soft_caps 由 30 改为 50。
- 不变：故障上限 fault.cap_weight=30、严重上游空回复上限 30、单轮步长 ±6、黑洞/高故障快速降权、CC 上限 50；#78 的 cap 0 与 #26 已停用的 cap 20 不动。
- 同步：STATE.json 的 config_sha256 更新为两份操作员配置拼接后的 SHA256；manifest.json / acceptance.json 重新生成。
- 只读 preflight（23:53 北京时间）通过，#2 的 gpt-6.2-sol / gpt-6.3-astra 建议 30→36，#73 的 gpt-6.2-sol 建议 30→31，说明 30 上限已解除；未执行 --apply。
