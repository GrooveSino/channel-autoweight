# 主站权重｜每日算法复盘与完善记录（2026-12-20）

- **复盘时间**：2026-12-20 11:36–11:45（Asia/Shanghai）
- **隔离分支**：`rb8/main-v2-20261125`（严禁推/合 `main`）
- **生产写入**：无。本轮未执行 `--apply`，未改动生产权重/启停/priority/密钥，未触碰 `UNCERTAIN.json`（当前不存在）。
- **在役白名单范围（8 渠道 / 66 abilities，2026-12-19 19:38 pt118u 起）**：
  - GPT（4 渠道）：`#2 [SWBS]-GPT-0.16`、`#23 [BL]-GPT-0.13`、`#73 [HL]-GPT-0.13`、`#108 [BL]-GPT-0.1-6.3A`
  - CC（4 渠道）：`#67 [BL]-CC-1.1`、`#68 [HL]-CC-1.1`、`#72 [HL]-CC-0.9`、`#106 [MDKJ]-CC-0.9`
  - 范围外不碰：`#26 [KRL]-GPT-0.15`（2026-12-19 19:23 后停用 status=2、权重 40，已移出白名单）；`#101 [HL]-GPT-0.16`（已不存在）。

## 一、过去 24 小时运行与异常盘点（2026-12-19 11:30 至 2026-12-20 11:35 CST）

### 1. 运行总览
- `runs/` 下本窗口共 19 个 `rb8-*` 运行目录（截至 11:41 另有本复盘产生的 2 个只读 preflight 目录）：
  - **11 轮正式定时调权（`mode=run, applied=true`，经验账本 ordinal 357–367）** 全部 `verified`，写后回读一致，无 `UNCERTAIN.json` 残留：
    12-19 `12:01`、`13:36`、`15:03`、`16:29`、`18:02`、`19:40`、`20:58`、`22:34`；12-20 `00:04`、`01:29`、`02:59`。
  - 只读 check-only 4 次：12-19 `11:36`、`11:37`（昨日复盘验收）、`20:58`、`22:33`。
  - **2 次中止，均零写入**：
    - 12-19 `19:34` `rb8-20261219-193456+0800`：`#26 [KRL]-GPT-0.15` 被人工停用（status 1→2，8 个 abilities disabled），触发 `manual/config/key drift: stop`，安全中止；19:38 按 pt118u 移出白名单后 `19:40` 恢复正常写入。
    - 12-20 `04:35` `rb8-20261220-043510+0800`：导出阶段失败，`export.stderr.txt` 为 `connection to server on socket "/var/run/postgresql/.s.PGSQL.5432" failed: FATAL: database "newapi" is not currently accepting connections`，目录仅有 export.sql/stderr/status.json，`status.json` 停留在 `state=started`。
- **04:35 之后自动调权停摆**：`04:35` 之后 `runs/` 与 `apply-logs/` 再无正式轮次（`06:0x`、`07:3x`、`09:0x`、`10:3x` 均缺失），经验账本停在 367。另有 3 个目录 `/workspace/ops/rb8-v2-20261125/round-readonly-20261220-{0733,0901,1030}-55432/` 以只读方式从 55432 端口取数并生成 `tables.md`，全部渠道“旧→新”相同。
- 本复盘 11:40 只读 `rb8.py --preflight` 复现同一错误（`rb8-20261220-114005+0800`）；按任务指定的只读命令 `ssh ... 'sudo -n -u postgres psql -X -d newapi ...'` 执行 `BEGIN ... READ ONLY` 同样被拒绝。因此**本轮无法直接对 `newapi` 做补充 SQL 取证**，下文证据均来自本地保存的 `export.json`（最后一份为 10:31 的只读导出）。
- 09:00 体验盲区审查（`/workspace/reports/ops/logreview/d1220/conclusion.md`，取数 09:07）记载：主站 `newapi` 已迁移至 `17/personal` 集群（port 55432），原 5432 上的 `newapi` 已拒绝连接。**控制器 `rb8.py` 的 `SSH` 仍连默认 5432，因此无法取数。是否、何时把控制器切到新端点需要 Groove 决定；本轮没有改连接端点。**
- 权重漂移核查：3 份 55432 只读导出（07:33、09:01、10:31）的 channels/abilities 快照与 `STATE.json` 基线（02:59 写入后）**完全一致**（8 渠道 / 66 键），停摆期间没有人工改权重。当前权重：`#2 [SWBS]-GPT-0.16`=47、`#23 [BL]-GPT-0.13`=40、`#73 [HL]-GPT-0.13`=44、`#108 [BL]-GPT-0.1-6.3A`=43、`#67 [BL]-CC-1.1`=46、`#68 [HL]-CC-1.1`=30、`#72 [HL]-CC-0.9`=47、`#106 [MDKJ]-CC-0.9`=48。

### 2. 调权行为（已完成的 11 轮）
- 故障降权与恢复节奏符合设计：
  - `#73 [HL]-GPT-0.13` 16:29 最近 10 分钟 4 次 type=2 流式 channel 类错误，`39→30`（cap30）；随后 `30→36→40→43` 按 ±6 逐轮恢复。
  - `#2 [SWBS]-GPT-0.16` 22:34 最近 10 分钟 4 次通道故障（22:25:44–22:25:55），`43→30`；随后 `30→36→42→47`（00:04 独立映射 47，受 +6 限制）。
- `#2 [SWBS]-GPT-0.16` 19:40 `46→40`：首字分量 ttft=0.399（该窗首字 p50 10.42s），属性能评分结果，非故障帽。
- CC 四渠全天基本因匹配样本不足或 CC 令牌集中度门控保持不变（仅 16:29 `#72 [HL]-CC-0.9` `42→47`、`#106 [MDKJ]-CC-0.9` `50→48`）。
- 最新正式轮 02:59 `gpt-6.2-sol` 平均端到端 token/s：`#2 [SWBS]-GPT-0.16` 40.2（n=149）、`#23 [BL]-GPT-0.13` 25.4（n=56）、`#73 [HL]-GPT-0.13` 23.0（n=65）；`#108 [BL]-GPT-0.1-6.3A` 无 gpt-6.2-sol 键，缺测。

### 3. `unknown` 归类与长耗时零 token
- 窗口内（日志覆盖至 10:31）去重后共 31 条 `unknown`：`#26 [KRL]-GPT-0.15` 13 条（停用前，已出范围），在管 8 渠道 18 条：`#108 [BL]-GPT-0.1-6.3A` 7、`#23 [BL]-GPT-0.13` 4、`#72 [HL]-CC-0.9` 3、`#106 [MDKJ]-CC-0.9` 2、`#68 [HL]-CC-1.1` 1、`#73 [HL]-GPT-0.13` 1。相对各渠道 1.5 万–1.8 万条请求占比极低。
- 在管渠道中长耗时（≥30s）零 token 且落 `unknown` 的只有 `#23 [BL]-GPT-0.13` 2 条 type=5：12-20 02:00:57（72s）、02:03:54（33s），同一令牌；同令牌 02:13:51 在 `#73 [HL]-GPT-0.13` 另有 1 条 1s 的 type=5 `unknown`。
- `#26 [KRL]-GPT-0.15`（停用前）：4 条 `type=2, ct=0, end_reason=eof, timing_measured=false`、pt>0、46–78s 的长耗时零输出落 `unknown`（13:20、14:14、14:45、15:51）；另有 6 条非流式 type=5、155–465s 的 `unknown`（18:00–19:03）。这些特征在 12-02 至 12-18 的历史导出中也反复出现在 `#26 [KRL]-GPT-0.15`。
- `claude-fable-5-2` 在 12-20 09:46:19–09:46:58 由同一令牌在 `#68 [HL]-CC-1.1`、`#72 [HL]-CC-0.9`、`#106 [MDKJ]-CC-0.9` 连续 4 条 type=5 `unknown`（耗时 0–1s），形态像客户端/模型可用性问题，但未能定性。
- **因无法读取 `newapi` 原始报错文本，上述 `unknown` 均无法核实真实错误特征，本轮不改分类规则，避免误判。**

### 4. `gpt-6.2-sol` TPS 观察项
- 10:31 只读表中 `#73 [HL]-GPT-0.13` 的 `gpt-6.2-sol` 平均端到端 token/s 为 **150.96（n=16）**，而该渠道全部模型平均为 27.88。16 条中 14 条来自同一令牌，其中多条 `content_chunks` 仅 2–3 却记录 2,262–9,063 completion tokens（最高 442 token/s），疑似用量计数或缓冲输出异常。
- 该数值只用于报表展示；评分使用分模型/输出分桶的匹配比较。离线复算 10:31 窗口：`#73 [HL]-GPT-0.13` e2e_tps 分量 0.825、目标 `44→43`，未被该异常抬高。暂列为观察项，不改算法。

### 5. 09 点体验盲区审查结论
- 在役 GPT 渠道无新问题或明显恶化：`#73 [HL]-GPT-0.13` 上游空回复回落；`#2 [SWBS]-GPT-0.16` 报错多为单令牌内容/敏感词拦截；截断为 0；`channel_id=0` 报错为已知客户端端点误用。

## 二、今日实施的改进与验证结果

1. **改进：只读导出失败时记录明确失败状态（护栏/可观测性，不改评分与分类）**
   - 证据：`04:35` 正式轮与 11:40 preflight 都在只读导出阶段因数据库拒绝连接而失败，但 `status.json` 停留在 `state=started`，事后无法区分“仍在运行”“中途崩溃”和“导出前失败、零写入”。
   - `rb8.py`：新增 `DatabaseOperationError`（仍是 `RuntimeError` 子类，原错误文本不变）与 `db_failure_category()`，把失败归为 `database_not_accepting_connections` / `database_connection_failed` / `ssh_transport_failed` / `ssh_or_psql_timeout` / `sql_or_server_error` / `unknown_database_failure`，只写类别、不写原始 stderr；新增 `record_export_failure()`，导出失败时把 `status.json` 改写为 `state=failed, stage=export_readonly, failure_category, production_write_attempted=false, uncertain_latch_set`，然后照原样抛出异常。导出是第一次数据库访问且为 READ ONLY，`UNCERTAIN.json` 只在写入前创建，所以此处失败必然零写入。
   - 未改：评分、分类、范围、SQL、数据库连接端点、`policy.json`、`weight_sql.py`。
   - `test_rb8.py`：新增 `test_export_failure_marks_run_failed_without_write`。
   - 修改前备份：`/workspace/ops/rb8-v2-20261125/pre-daily-20261220/`（7 个核心文件 + STATE.json）。

2. **测试与验收**
   - `python3 -W error -m unittest -v test_rb8.py`：**14/14 OK**。
   - 隔离本地 PG17 `python3 test_weight_sql.py`：**passed=true，production_access=false**（11 项）。
   - 离线回放：18 份保存的导出（12-19 11:36 起的运行目录 + 3 份 55432 只读导出），新旧代码的分类计数与目标权重**完全一致**。
   - `rb8.verify_install()`：**OK**。
   - 只读 `python3 rb8.py --preflight`：**未能完成**，默认端点仍拒绝 `newapi` 连接（`rb8-20261220-114108+0800`）；新逻辑已把该目录 `status.json` 记为 `state=failed, failure_category=database_not_accepting_connections, production_write_attempted=false, uncertain_latch_set=false`。`STATE.json` 哈希前后不变，无 `UNCERTAIN.json`。
   - 替代校验：10:31 只读导出（55432）的 live 快照与 `STATE.json` 快照一致（8 渠道 / 66 键）。

3. **Runtime bundle 与 manifest.json SHA256**
   - 新归档：`/workspace/ops/rb8-v2-20261125/runtime-bundle-20261220-daily-review/`，已镜像到 `runtime-bundle-current/`，旧 bundle 保留。
   - 修改前 `manifest.json` SHA256：`443441439192adc767aad9d7528879b4bfb1ddcf98abc87e237645be8f8c257c`
   - 修改后 `manifest.json` SHA256：`b2efc596d3a5e1d5bb303954c252b8bcb62ba72db15051c8f3bb7e9ce619bdcd`（**已变化**）

## 三、待 Groove 决定
- 控制器连接端点：默认 5432 的 `newapi` 自 04:35 起拒绝连接，自动调权已停摆约 7 小时。是否切换到 55432（`17/personal`）需要明确授权；切换前应先做只读 preflight 并核对 8 渠道 / 66 键与 `STATE.json` 一致。
- `unknown` 样本的原始报错特征需在可读到 `newapi` 日志后再核实。
