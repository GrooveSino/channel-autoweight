# 主站权重｜每日算法复盘与完善记录（2026-12-18）

- **复盘时间**：2026-12-18 11:30–11:36（Asia/Shanghai）
- **隔离分支**：`rb8/main-v2-20261125`（严禁推/合 `main`）
- **生产写入**：无（本轮全程只读核查与 `--preflight` 校验，未执行 `--apply`，未改动生产权重/启停/priority/密钥）
- **在役白名单范围（8 渠道 / 74 abilities）**：
  - GPT：`#2 [SWBS]-GPT-0.16`、`#23 [BL]-GPT-0.13`、`#73 [HL]-GPT-0.13`、`#101 [HL]-GPT-0.16`
  - CC：`#67 [BL]-CC-1.1`、`#68 [HL]-CC-1.1`、`#72 [HL]-CC-0.9`、`#106 [MDKJ]-CC-0.9`
  - 停用/已删渠道不碰：`#26 [KRL]-GPT-0.15`（停用）、`#102`/`#104 [SJ]-GPT-0.15`/`#108`（已移除）。

## 一、过去 24 小时运行与异常盘点

1. **运行总览（2026-12-17 11:30 至 2026-12-18 11:30 CST）**：
   - 昨日下午至夜间因迁移至 `fiberstate-reverix` 原生 PG17 及 `en_US.UTF-8` 排序差异（`01:37` 前像校验回滚，已于 `02:12` 由 `87cd8d2` 添加 `COLLATE "C"` 修复）及 `#104 [SJ]-GPT-0.15` 移除（已于 `02:53` 对齐 8 渠道 / 74 键）产生阻断。
   - `02:12` 恢复正常后连续 7 轮定时调权（`02:12`、`02:59`、`04:35`、`06:02`、`07:31`、`08:59`、`10:29`）均正常完成（6 轮 `verified_write`、1 轮 `06:02` 因单令牌占比超 0.50 触发防混杂保护 `verified_noop`）。
   - 最新 10:29 轮次在役 GPT 权重：`#2 [SWBS]-GPT-0.16`=49、`#23 [BL]-GPT-0.13`=39（34→39）、`#73 [HL]-GPT-0.13`=36（39→36）、`#101 [HL]-GPT-0.16`=41；`gpt-6.2-sol` TPS 均正常展示（`#2` 35.72 / `#23` 38.16 / `#73` 28.39 / `#101` 39.89）；CC 4 渠道均因小样本按规则保持原权重。
   - 09:00 体验盲区只读审查结论：在役 4 个 GPT 渠道整体平稳，挂死空回复（≥60s）继续回落至 12-18 仅 5 条，截断为 0；`#2 [SWBS]-GPT-0.16` 昨日 48 条 `gpt-6.1-terra` 错误确认为单令牌敏感词拦截，非渠道故障。

2. **发现的两项真实分类盲区（基于 7 轮 `export.json` 与 `newapi` 只读日志证据）**：
   - **盲区 A：`type=5` 脱敏错误分类失明**
     - 生产日志升级为 `[ReverixAI] Model service ...` 脱敏错误模板后，旧 `rb8.py` `export_sql()` 仅匹配 `Model service temporarily limited` 等旧字样，漏掉了占比最高的上游 5xx/连接故障模板：
       - `Model service temporarily unavailable`（近 48h 在役渠道 122 条，含 `#2 [SWBS]-GPT-0.16`、`#23 [BL]-GPT-0.13`、`#72 [HL]-CC-0.9`、`#101 [HL]-GPT-0.16`、`#106 [MDKJ]-CC-0.9`）
       - `Upstream request failed`（8 条）、`Model service access failed`（2 条）、`Upstream access forbidden`（2 条）
     - 近 24h 在役 8 渠道共 127 条 `type=5` 错误中，旧逻辑仅识别出 8 条 `channel`（仅 `#2`），其余 119 条几乎全部落入 `unknown`。同时，明确的客户端 4xx 参数/安全拦截（`Unknown parameter:`、`Unsupported parameter:`、`Tool result is missing call_id`、`客户端发来的请求格式有误` 等 36 条）也未与 `unknown` 区分。
   - **盲区 B：`type=2, ct=0` 流式上游中断未入故障统计**
     - 过去 24h 在役 8 渠道存在 **112 条**真实上游流式中断（`#2 [SWBS]-GPT-0.16` 27 条、`#23 [BL]-GPT-0.13` 53 条、`#73 [HL]-GPT-0.13` 18 条、`#101 [HL]-GPT-0.16` 14 条），表现为 `type=2, ct=0, pt=0`、`stream_status.status='error'`、`end_reason` 为 `handler_stop` / `eof` / `done`，`end_error` 明确记录 `Upstream HTTP/2 stream failed`、`Upstream service temporarily unavailable`、`Our servers are currently overloaded`、`Upstream response stream was interrupted`、`Response interrupted` 等（含 44s–550s 长耗时零 token 挂死）。
     - 因旧 `export_sql()` 未解析 `stream_status.end_error`，且旧 `classify()` 仅对 `pt>0` 且 `end_reason in ('eof','complete','stop','')` 判 `explicit_empty`，上述 112 条上游流式故障 100% 落入 `unknown`，无法在故障爆发期触发 `channel_fault` / `cap30` 保护。

## 二、今日算法与护栏完善

1. **`rb8.py` 改动（隐私不变、仅导出枚举）**：
   - 扩展 `export_sql()` 中 `type=5` 的 `error_class` 规则：补齐 `[ReverixAI]` 脱敏上游故障模板为 `'channel'`，补齐明确客户端 4xx/参数/安全拦截模板为 `'client'`。
   - 新增 `safe` CTE 枚举字段 `stream_error_class`（仅 `'channel' | 'client' | 'unknown' | NULL`，绝不向生产外导出原始 `content` 或 `end_error` 文本）：仅针对 `type=2 AND ct=0 AND stream_status.status='error'` 且排除客户端断开（`client_gone/client_cancel/cancelled/canceled`）的记录分类。
   - `classify()` 在保留 `client_gone` 优先判 `'client'` 之后，将 `stream_error_class='channel'` 判为 `'channel_fault'`、`'client'` 判为 `'client'`，`'unknown'` 保持 `'unknown'`。
   - 同步修正 `rb8.py` 头部注释为 `8/74`。
2. **历史窗口回放防误伤核验**：
   - 以今日 02:12–10:29 共 7 个真实运行截止点回放 `newapi` 只读日志：所有在役健康 GPT 渠道 10 分钟内故障数均 ≤1、1 小时故障率均 ≤2.22%（低于 5% 阈值），**0 次误触发 `cap30`**；同时在真实上游故障突增时可立即识别并触发降权保护。
3. **测试与验收结果**：
   - 写前备份：`/workspace/ops/rb8-v2-20261125/pre-daily-20261218/`
   - 单元测试：`test_rb8.py` 新增 `test_sanitized_fault_and_stream_error_classification`，**11/11 OK**（验证 SQL 覆盖、不导出原始文本隐私不变式、`classify()` 边界、以及 `stream_error_class='channel'` 触发 `cap30` / `'client'` 不误触发）。
   - 隔离本地 PG17 回归：`test_weight_sql.py`（`production_access=false`）**11/11 PASSED**（含 `en_US.UTF-8` `COLLATE "C"` 校验）。
   - 安装与只读预检：已重算 `manifest.json`（新 SHA256：`15a1b49264e57db1cdbdeb4aed3157b46ad245074305ad25f96be1887d34cf80`）与 `acceptance.json`，`rb8.verify_install()` 通过，`rb8.py --preflight`（只读 `applied=false`）通过。
   - 运行包归档：已归档至 `/workspace/ops/rb8-v2-20261125/runtime-bundle-20261218-daily-sanitized-fault-cls/` 并镜像至 `runtime-bundle-current/`（保留全部旧 bundle）。
