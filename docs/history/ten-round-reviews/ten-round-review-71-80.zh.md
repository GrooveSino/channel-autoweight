# 第71–80轮迁移专项复盘（非既定十轮整理）

这是旧唯一账本续号，非10轮新版实验：71–79仍旧v5.01时期，80才是本次切换；KRL33次专用只读监测不冒充主任务轮次。

- 71: 20261123-064559+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-064559+0800/status.json
- 72: 20261123-072914+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-072914+0800/status.json
- 73: 20261123-081842+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-081842+0800/status.json
- 74: 20261123-085850+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-085850+0800/status.json
- 75: 20261123-094917+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-094917+0800/status.json
- 76: 20261123-103425+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-103425+0800/status.json
- 77: 20261123-112036+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-112036+0800/status.json
- 78: 20261123-120338+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-120338+0800/status.json
- 79: 20261123-133728+0800 / verified_noop；证据：/workspace/ops/channel-weight-only/runs/20261123-133728+0800/status.json
- 80: rb8-20261125-021856+0800 / verified_write；证据：/workspace/ops/channel-weight-only/runs/rb8-20261125-021856+0800/result.json

结论：旧算法Settle会阻止无故障性能择优，不能仅扩大刻度当修复；新增first-pass-v1的识别条件不同、不是旧score改名。旧日志不足则必须弃权，独立观察性判断需要保留混杂说明。零token不自动空/成功，unknown不可抹掉；KRL事故期无TTFT基线要承认不可识别；CC稀疏不造分。既定十轮整理从基线48延续：49–58、59–68、69–78、79–88；下一第88轮、之后98轮总结，持续优化必须全测试/隔离事务验收后启用，不阻塞每90分钟检查。
未声称本轮上线已证明流量/体验收益：需后续窗口及缓存每实例证据。

验收纠正：本材料完整保留，仅重新标记为本次迁移专项复盘，不算一次既定十轮整理；不删除历史、不增加/重复计轮。原误写80/90边界已撤销，规则始终48+10k。
