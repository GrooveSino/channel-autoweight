# 主站权重｜每日算法复盘与完善记录（2026-12-26）

- **复盘时间**：2026-12-26 11:28–11:36（Asia/Shanghai）
- **隔离分支**：`rb8/main-v2-20261125`（严禁推/合 `main`）
- **生产写入**：无。本轮未执行 `--apply`，未改动生产权重/启停/priority/密钥，未触碰 `UNCERTAIN.json`（当前不存在）。每 90 分钟自动调权例程已于 2026-12-26 01:41 由 Groove 暂停，本轮保持暂停。
- **在役白名单基线（8 渠道 / 66 abilities，2026-12-20 19:37 `STATE.json`）**：
  - GPT（4 渠道）：`#2 [SWBS]-GPT-0.16`、`#23 [BL]-GPT-0.13`、`#73 [HL]-GPT-0.13`、`#108 [BL]-GPT-0.1-6.3A`
  - CC（4 渠道）：`#67 [BL]-CC-1.1`、`#68 [HL]-CC-1.1`、`#72 [HL]-CC-0.9`、`#106 [MDKJ]-CC-0.9`
  - 范围外不碰：`#26 [KRL]-GPT-0.15`（当前线上权重 40，2026-12-20 16:53 移出白名单）、`#113 [WL]-GPT-0.12-6.1T`（权重 15）、`#115 [O10]-GPT-0.07-6.3A`（12-26 新上线，权重 25）。

## 一、过去 24 小时运行与异常盘点（2026-12-25 11:28 至 2026-12-26 11:35 CST）

### 1. 调权运行记录（6 次范围漂移中止，均零写入）
- 2026-12-25 18:06 至 2026-12-26 01:35 共运行 6 轮定时任务（`rb8-20261225-180611+0800`、`192953`、`210659`、`223157`、`rb8-20261226-000134+0800`、`013501`），全部只读导出成功（`fiberstate-reverix` `17/personal` 55432 端口 `newapi`），并在写前校验阶段因线上范围漂移安全中止、零写入、无 `UNCERTAIN.json`：
  - **基线 8 渠道 / 66 abilities vs 线上实况 8 渠道 / 74 abilities**（+9 / -1）：
    - 新增 9 条：`#2 [SWBS]-GPT-0.16` 新增 `gpt-6.3-astra`；`#67 [BL]-CC-1.1`、`#68 [HL]-CC-1.1`、`#72 [HL]-CC-0.9`、`#106 [MDKJ]-CC-0.9` 各自新增 `claude-opus-5-6` 与 `claude-sonnet-5-6`。
    - 移除 1 条：`#73 [HL]-GPT-0.13` 移除 `gpt-6.3-astra`。
    - 渠道级漂移：`#23 [BL]-GPT-0.13` 权重 `30→10`；`#108 [BL]-GPT-0.1-6.3A` 状态 `1→2`（停用）。
- **控制器缺陷暴露**：上述 6 次运行均在保存 `export.json` 后触发裸 `assert len(before['channels'])==8 and len(before['abilities'])==66` 抛出 `AssertionError`，导致 6 个运行目录的 `status.json` 全部永久停留在 `"state": "started"`，缺少失败阶段、脱敏分类、`production_write_attempted: false` 与漂移摘要，审计时难以与中途中断区分。
- 最新导出窗口（`rb8-20261226-013501+0800`，00:35–01:35 CST，去重 3,068 条）内，8 个在管渠道 `unknown` 均为 0；`gpt-6.2-sol` 平均端到端速率：`#2 [SWBS]-GPT-0.16` 56.78 token/s（n=38）、`#73 [HL]-GPT-0.13` 53.23 token/s（n=29）、`#23 [BL]-GPT-0.13` 42.35 token/s（n=24）、`#108 [BL]-GPT-0.1-6.3A` 缺测（status=2）。

### 2. 09:00 体验盲区只读审查发现（`/workspace/reports/ops/logreview/d1226/conclusion.md`，窗口 12-25 09:00–12-26 09:07 CST）
- **高优先 1 — `#73 [HL]-GPT-0.13` 的 `gpt-6.1-terra` 连续 5 天 100% 404**：近 24h 440/440 报错（20 个真实令牌），12-21 起累计 1,090/1,090 全败（`404 model_not_found`），但该渠道 `gpt-6.2-sol` 仅 2/10,440 错（0.02%），渠道汇总指标完全掩盖单模型黑洞。
- **高优先 2 — `#26 [KRL]-GPT-0.15`（当前权重 40，范围外）高峰 ~50s 上游空回复与伪 200 慢失败恶化**：非 `client_gone` 上游空回复 595/56,153（1.06%，84+ 令牌，≥60s 挂死 133 条；20 点高峰 6.43%，23 点 4.51%），另有 224 条伪 200 `Our servers are currently busy`（均耗 45.8–53.9s），`gpt-6.1-terra` 报错率 15.41%（90/584）。
- **高优先 3 — `#2 [SWBS]-GPT-0.16` 短时 503 与大包空回复波峰**：12-25 15 点及 22–23 点出现约 148 条 503 计费/配额故障，12 点出现 123 条 `>=2MB` `gpt-6.2-sol` 空回复（集中在令牌 1744），12-26 早间已回落。
- **观察项**：新上线 `#115 [O10]-GPT-0.07-6.3A`（权重 25，范围外）常规流量 0 错 0 空，仅单令牌 6304 发送 ~49MB 超大包 15/16 在 ~46s 空回复；`#23 [BL]-GPT-0.13`（权重 10）整体稳健，有 31 条 82–144s `connection reset by peer` 500；`#113 [WL]-GPT-0.12-6.1T`（权重 15，范围外）3,420 次 0 错 1 空。
- **说明**：上述单模型 404 告警与上游空回复扣分均属评分侧改动候选，按审查建议在回测与 Groove 确认新基线前不擅自改动评分规则或停用权能。

## 二、今日完善与测试验收

### 1. 代码与单测改进（仅增强写前护栏可审计性，不改评分/范围/SQL/端点）
- 修改前先完整备份核心文件至 `/workspace/ops/rb8-v2-20261125/pre-daily-20261226/`。
- `rb8.py` 新增 `PrewriteGuardError`、`summarize_snapshot_drift()`、`check_prewrite_guards()`、`record_prewrite_guard_failure()`：
  - 将导出后、写入前的全部硬护栏（`scope_cardinality_drift`、`schema_guard_failed`、`manual_or_config_drift`、`operator_config_changed`、`config_drift_before_write`、`concurrent_krl_state_change`、`installed_artifact_drift`、`stale_preimage`）统一纳入结构化记录。
  - 触发写前阻断时，仍保持硬中止（非零退出、零写入、不置 `UNCERTAIN.json`），并原子更新 `status.json` 为 `state="failed"`、`stage="prewrite_guard"`、`failure_category`、`production_write_attempted=false` 与脱敏 `drift_summary`（仅含渠道/权能计数、变更渠道编号与实名/字段名及增删权能元组，绝不输出 `system_identifier`、密钥或 SQL）。
- `test_rb8.py` 新增 `test_prewrite_guard_failure_records_status_and_sanitized_drift`，覆盖 8/74 vs 8/66 真实漂移复现、4 类写前护栏分类、防 `system_identifier` 泄漏及 `status.json` 原子覆盖。

### 2. 验收结果
- `python3 -m unittest -v test_rb8.py`：**17/17 OK**。
- 隔离本地 PG17 `python3 test_weight_sql.py`（`production_access=false`）：**11/11 PASSED**。
- 重新生成 `manifest.json` 与 `acceptance.json`，`rb8.verify_install()` **OK**（`main_sha` 仍锚定 `88e0646ff79d8b99e27164c6ae6267aa505a234b`）。
- 只读 `rb8.py --preflight`（运行目录 `rb8-20261226-113329+0800`）：如期在写前护栏中止（退出码 1），`status.json` 已正确落盘 `state="failed"`、`stage="prewrite_guard"`、`failure_category="scope_cardinality_drift"`、`production_write_attempted=false` 与 8/66 vs 8/74 脱敏 `drift_summary`；`UNCERTAIN.json` 不存在。
- 归档新运行包至 `/workspace/ops/rb8-v2-20261125/runtime-bundle-20261226-daily-review/` 并镜像到 `runtime-bundle-current/`（保留旧 bundle 未删）。
- `manifest.json` SHA256 更新：`e3b2da5aa543c164c2ef6eba1b469777f0b53d43dc9a8fa1b19f1a693c3aaae1` → `41f6a0b8ff17176d580aa9b8226009bd81a34154cdeae28c108186674f78b5be`。
