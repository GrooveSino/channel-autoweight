# 主站权重｜每日算法复盘与完善记录（2026-12-19）

- **复盘时间**：2026-12-19 11:31–11:38（Asia/Shanghai）
- **隔离分支**：`rb8/main-v2-20261125`（严禁推/合 `main`）
- **生产写入**：无（本轮全程只读核查、只读 `newapi` 取证与 `--preflight` 校验，未执行 `--apply`，未改动生产权重/启停/priority/密钥）
- **在役白名单范围（9 渠道 / 74 abilities）**：
  - GPT（5 渠道）：`#2 [SWBS]-GPT-0.16`、`#23 [BL]-GPT-0.13`、`#26 [KRL]-GPT-0.15`、`#73 [HL]-GPT-0.13`、`#108 [BL]-GPT-0.1-6.3A`
  - CC（4 渠道）：`#67 [BL]-CC-1.1`、`#68 [HL]-CC-1.1`、`#72 [HL]-CC-0.9`、`#106 [MDKJ]-CC-0.9`
  - 范围外/排空渠道不碰：`#101 [HL]-GPT-0.16`（排空 weight=0，已移出白名单）。

## 一、过去 24 小时运行与异常盘点（2026-12-18 11:30 至 2026-12-19 11:30 CST）

1. **运行总览**：
   - 过去 24h 共产生 25 个运行目录，其中 **11 轮正式定时调权（`mode=run, applied=true`）** 均顺利完成前像校验与写后回读，无 `UNCERTAIN.json` 闩锁残留：
     - 12-18 午后至晚间 6 轮：`12:00`、`14:58`、`16:30`、`18:06`、`19:37`、`21:02`
     - 12-19 清晨至上午 5 轮：`05:59`、`06:13`、`07:31`、`09:06`、`10:33`
   - **5 次未完成/中止运行均属预期护栏生效，无误写**：
     - `2026-12-18 13:36`：SSH 连接 `fiberstate-reverix` 超时，未进入写入阶段。
     - `2026-12-18 22:32`、`23:59` 与 `2026-12-19 01:35`、`03:05`：因 `#26 [KRL]-GPT-0.15` 被人工停用（`status=2`，8 个 abilities `enabled=false`），触发 `STATE.json` 基线漂移保护（`manual/config/key drift: stop`），安全中止、零写入。
   - **今日在役拓扑与策略变更核对**：
     - `04:14–04:15`：经 Groove 授权恢复 `#26 [KRL]-GPT-0.15` 上线（初始权重 48），并同步基线。
     - `05:46`：同步 9 渠道 / 74 键新基线（新增 `#108 [BL]-GPT-0.1-6.3A`，`#2 [SWBS]-GPT-0.16` 移除 `gpt-6.3-astra`，`#101 [HL]-GPT-0.16` 已于昨日移出）。
     - `06:12`（commit `b0fcd04`，`pt117u`）：按 Groove 要求对 GPT 渠道将单令牌集中度（`tokens>=3, top_share<=0.5`）改为仅观测记录、不阻断参评；CC 保持原集中度门控。
   - **最新 10:33 正式轮次表现与 `gpt-6.2-sol` TPS**：
     - `#2 [SWBS]-GPT-0.16`：`47→47`（`ok=91`，但因移除 `gpt-6.3-astra` 后该窗 `gpt-6.2-sol` 仅 15 条、跨输出分桶公共支撑 `mm_n=9 < 20`，小样本护栏合理保持原权重；`gpt-6.2-sol` TPS 38.5）
     - `#23 [BL]-GPT-0.13`：`39→35`（`ok=200, ttft=0.33, matched_e2e=0.78, e2e_tps=0.81`，`gpt-6.2-sol` TPS 18.9）
     - `#26 [KRL]-GPT-0.15`：`48→46`（`ok=260, ttft=0.80, matched_e2e=0.94, e2e_tps=0.94`，`gpt-6.2-sol` TPS 34.3）
     - `#73 [HL]-GPT-0.13`：`42→44`（`ok=274, ch=2, ttft=0.85, matched_e2e=0.88, e2e_tps=0.89`，`gpt-6.2-sol` TPS 35.2）
     - `#108 [BL]-GPT-0.1-6.3A`：`47→41`（`ok=233, ch=1, ttft=0.43, matched_e2e=0.84, e2e_tps=0.82`，`raw=38` 受单轮最大步长 `±6` 限制降至 41；无 `gpt-6.2-sol` 键）
     - CC 4 渠道（`#67 [BL]-CC-1.1`=46、`#68 [HL]-CC-1.1`=30、`#72 [HL]-CC-0.9`=42、`#106 [MDKJ]-CC-0.9`=50）均因小样本（`ok=5–9`）按规则保持。

2. **通过 `newapi` 只读取证发现的两项真实分类盲区（近 24h 在役 9 渠道）**：
   昨日 `0c46d2a` 上线后已捕获绝大多数脱敏 `type=5`（76 条）与 `type=2 ct=0`（267 条）上游故障，但近 24h 仍有 **71 条**（`type=5` 49 条 + `type=2 ct=0 stream_status.status='error'` 22 条）落入 `unknown`，经只读聚合核查确认其中 **39 条（55%）** 具备明确归类证据：
   - **盲区 A：21 条真实上游中断 / 500 故障仍落入 `unknown`**
     - `type=5`（7 条，全部位于 `#26 [KRL]-GPT-0.15`）：`[ReverixAI] Model connection interrupted: The model connection ended before a complete response was received...`，旧规则未包含 `Model connection interrupted`。
     - `type=2, ct=0, stream_status.status='error', end_reason='scanner_error'`（4 条，位于 `#26 [KRL]-GPT-0.15`，平均耗时 32.8s，最长 **97s**）：`[ReverixAI] Stream read interrupted: The response stream could not be read to completion...`，旧 `stream_error_class` 正则漏掉了 `stream read interrupted`。
     - `type=2, ct=0, stream_status.status='error', end_reason='handler_stop'`（10 条，位于 `#2 [SWBS]-GPT-0.16` 与 `#23 [BL]-GPT-0.13`，平均耗时 35.3s，最长 **59s**）：`An error occurred while processing your request. You can retry your request...`（典型上游 500 `server_error`），旧规则未识别。
   - **盲区 B：18 条明确客户端 4xx / 内容安全拦截仍污染 `unknown`**
     - `type=5`（11 条，涉及 `#23 [BL]-GPT-0.13`、`#26 [KRL]-GPT-0.15`、`#67 [BL]-CC-1.1`、`#73 [HL]-GPT-0.13`、`#106 [MDKJ]-CC-0.9`）：`Model safety restriction`（1）、`Please check the request parameters` / `Invalid parameters.`（3）、`No tool call found for function call output`（2）、`unsupported image format`（2）、`Invalid \`signature\` in \`thinking\` block`（1）、`does not support reasoning effort`（1）、`does not support this model; version`（1）。
     - `type=2, ct=0, stream_status.status='error'`（7 条，位于 `#26 [KRL]-GPT-0.15`，6 条 `handler_stop` + 1 条 `eof`）：`This content was flagged for possible cybersecurity risk`（上游内容安全策略拒答，非渠道故障）。
   - **审慎留白验证（不误杀）**：`#73 [HL]-GPT-0.13` 昨日 16:15–18:38 出现的 31 条 `这次请求没有被接受，请新开对话后重试` 经核查全部来自 **单个 `token_id`**（`distinct_toks=1`），属单用户会话异常而非渠道级故障，继续保留在 `unknown`，不纳入 `channel_fault`。

## 二、今日实施的改进与验证结果

1. **代码与单测改进**：
   - **修改前备份**：`/workspace/ops/rb8-v2-20261125/pre-daily-20261219/`（完整备份修改前 7 个核心文件）。
   - **`rb8.py` `export_sql()`**：
     - `type=5` `error_class='channel'` 补充：`Model connection interrupted`、`Stream read interrupted`、`Response interrupted`、`An error occurred while processing your request`。
     - `type=5` `error_class='client'` 补充：`Model safety restriction`、`flagged for possible cybersecurity risk`、`Please check the request parameters`、`Invalid parameters.`、`No tool call found for function call output`、`unsupported image format`、`Invalid \`signature\` in \`thinking\` block`、`does not support reasoning effort`、`does not support this model; version`。
     - `type=2, ct=0` `stream_error_class` 同步补齐上述 `channel`（含 `scanner_error` 对应的 `stream read interrupted`、`model connection interrupted`、`an error occurred while processing your request`）与 `client`（含 `flagged for possible cybersecurity risk`、`model safety restriction` 等）正则，并保持脱敏不变量（绝不导出原始 `content` 或 `end_error`）。
   - **`test_rb8.py`**：扩充 `test_sanitized_fault_and_stream_error_classification` 关键词覆盖，并新增 `test_scanner_error_and_safety_refusal_classification`（共 13 项单测）。
   - **`manifest.json` & `acceptance.json`**：重新生成哈希清单与验收文件，并将 `acceptance.json` 的 `allowlist` 路径对齐至当前 9 渠道 / 74 键授权文件。

2. **测试与只读验收结果**：
   - `python3 -W error -m unittest -v test_rb8.py`：**13/13 OK**（零 Warning）。
   - 隔离本地 PG17 `python3 test_weight_sql.py`：**passed=true，`production_access=false`**（全部 11 项 PG17 SQL/前像/排序/回滚/漂移护栏测试通过）。
   - `rb8.verify_install()`：**OK**。
   - 只读 `python3 rb8.py --preflight`：**`state=verified, mode=check-only, applied=false`**（`run_dir=/workspace/ops/channel-weight-only/runs/rb8-20261219-113700+0800`，0 变更，9 渠道 / 74 键快照与 SQL 执行零报错）。

3. **Runtime Bundle 与 `manifest.json` SHA256**：
   - 新归档目录：`/workspace/ops/rb8-v2-20261125/runtime-bundle-20261219-daily-review/`（并已镜像至 `/workspace/ops/rb8-v2-20261125/runtime-bundle-current/`，旧 bundle 均保留）。
   - 修改前 `manifest.json` SHA256：`5e5e287938b7defab6d151766361257d937e4b0f8bb024daed64b76a9ea96d1e`
   - 修改后 `manifest.json` SHA256：`825fb6163eb5609e3166bf6a2d9b294143eecc661395131c6f2c032f7b9882e1`
