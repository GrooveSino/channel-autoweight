# RB8：第二算法核实、上线边界与本轮实施

## 真实源版本与改动
从既有 /workspace/repos/channel-autoweight fetch origin main，并建立隔离工作树 /workspace/rb8-main-v2-20261125、分支 rb8/main-v2-20261125，未覆盖原工作树docs未提交改动。main为88e0646ff79d8b99e27164c6ae6267aa505a234b；第二算法源自90019d6，88e0646修正legacy归一输出前像。不是研究分支8c34637、也不是旧生产v5.01。只在隔离分支改：firstpass.Input可显式WeightScale=50（默认20兼容）；hold/cap按输入scale归一；CheckedRatio拒绝NaN/Inf；新增纯stdin/stdout awfirstpass只读接口及回归测试。原算法判别逻辑不变；旧0–20 runner未动未运行，主站应用/服务/schema未改。

## 第二算法要解决的真正问题
first-pass-v1比较同一预路由任务层/模型/endpoint/输入档/预算/完整同优先级候选池中，随机首选请求在总时限、流式首个可见内容时限内产生协议可用结果的概率，而非累计score加减或把历史最大值当今天健康。固定Demand混合各层，用户簇集中度进入置信半径sqrt[log(2*池数*层数/.05)*sum(user_n²)/(2*n²)]。unknown/cancel按非达标下界、上界允许其可能达标；ok/tool只有耗时与可见首字完整才计达标。empty/truncated/timeout/upstream/rate_limit不达标；不从token=0猜empty。强度为混合达标率相对最佳达标率的连续比值；统计可信并列1.000，不强迫所有轮必须有低分；跨层胜负冲突、稀疏用户、缺时限/缺路由路径或未成熟数据则整块竞争组件弃权。Fixed渠道参与参考不调整。它不包含持久恢复控制器，不会自动解决KRL不可识别基线。

## 诚实的生产接入缺口
源码USAGE.md明确当前旧logs缺少可验证随机首选链、available/成熟时间、协议可用性、完整候选顺序等字段；现场schema列也已保存。不能把当前consume日志伪造为随机首选，更不能臆造固定SLO与任务层。此次正式运行了main第二算法编译后的只读适配器，但eligible events为空，8渠算法target_strength/算法映射均为null、status=abstain。没有把旧score或独立判断伪称新算法分。生产独立层使用真实近1h的同模型/stream/输出长度档共同支撑的首字、校正端到端耗时、端到端速率作描述性建议；这是有混杂局限的独立参考，不是因果firstpass评分。

## 归一化契约
算法输出固定千分位[0,1]，null是弃权不是0，映射floor(50*q+.5)。NaN/Inf显式拒绝；同分经置信判断可同为1；没有每轮min-max拉伸。second的可比性以相同预声明Demand/SLO/层定义为条件，相对最佳变化会改变强度，不能声称跨不同任务混合绝对可比。独立层只在成功≥30、≥3token且最大占比≤50%、共同档样本≥20且至少2项可用时计算：TTFT/匹配耗时/速率默认权重.35/.35/.30，缺项对剩余权重重归一；共同档每渠至少5条，档内和peer比较，缺测不补零。q=conf*组件加权相对质量+(1-conf)*old/50，conf=n/(n+50)，固定常数为当前可调保守策略，不是拟合出的最优值。最多±6抑制描述性波动；unknown或救援证据禁止上升。不可用时保持原值，不因CC低流量3/2/1条造分降权。独立参考不是new algorithm score；assessment分别保存algorithm_normalized、algorithm_mapping、independent_normalized_reference、independent_mapping、final_after_caps，readback另存实际结果。

## 故障与KRL优先覆盖
10分钟≥2次已确认通道故障/有效空回复，或1h有效分母≥20且故障≥2、率≥5%，触发风险上限30；客户端错误单列，不当通道故障；unknown不冒认成功。软上限/禁用优先。KRL保持30，未因好TTFT偷升。旧恢复状态已增长到33窗（02:11运行已结束；本轮取得同round.lock且读到完整STATE），新控制器导入这33窗并持续消费新的完整不重叠30m窗口，写在统一STATE.json中，旧STATE原封保留，单独KRL例程不恢复。缺pairs、事故阶段无可用TTFT基线是不可识别，不是0。新算法不要求相同token的成对样本，但依赖另一套当前同样缺失的随机首选及完整分层证据，不能据此宣称满足旧配对/20%恢复约束。
建议父与用户明确修订后，才能把不存在的事故TTFT相对改善门槛换成：前瞻性两个完整新30m窗，每窗≥50独立去重真实成功、≥3token且最大≤50%、有效首字≥30且p50≤15/p90≤30s、0有效空回复/通道故障/unknown；以同模型/stream/长度档共同支撑的观察性耗时作为辅助，明确非因果、缺测时hold，不再要求不存在的旧基线改善20%。仍每步+2、至少60分钟、最高min(50,有效用户软上限)，异常回30、人工漂移停止。在明确批准修订前本版上升分支保持关闭，而非假装已经恢复。严重故障不擅自禁用或低于30。

## 监测口径
本轮统一REPEATABLE READ READ ONLY监测窗2026-11-25 01:18:57–02:18:57（北京时间UTC+8），两表都用这一小时；额外导出前2h仅供KRL不重叠窗衔接，不混入两表评分。排除显式探测token 0/38/1305/1318，按(channel,request_id,type)去重；缺request_id独立列unknown，不把多次救援当首选成功。type5全部含客户端计错误，分母type2+5；跨type保留错误记录以免被重试成功抹掉，故不是唯一用户请求链成功率。首字仅frt_version=2，原frt为ms除1000为s；只统计非空type2。端到端耗时是非空type2 use_time秒（截断秒数），不是纯生成耗时。平均端到端token/s=mean[completion_tokens/(use_time+.5)]，completion>=50/use_time>=3/排除显式is_stream=false。缺测明示；CC小样本不据此断言优劣。#73这一条type5为unknown，未定性为通道错误；#32另有3 unknown，阻止上升，不假定故障。缓存每实例生效未核验，只保证DB事务及新连接回读；不声称真实流量概率已得到验证。

## 验证与实际生产结果
Go全包测试和vet通过；仓库Python10测试、控制器Python6测试通过；隔离真实Postgres17以bigint表验证新runner builder的0/50写入与精确rollback、旧异权重abilities恢复、额外行不动、前像漂移/额外key/禁用/越界拒绝、rollback对人工漂移拒绝。生产预检schema为int8、无自定义触发器、DB身份匹配、精确8渠71key。02:18:56启动、02:19:00提交回读完成（北京时间）：仅#23 44→38、#73 48→42，2条channels和17条abilities，实际全部非weight字段不变；其余6渠保持。KRL30未动，未触碰#89/DS/Quna。完整前像、apply、条件rollback先0600/fsync保存；同round.lock及表锁内前后像检查；新连接独立完整回读等于expected；UNCERTAIN已清。错误不盲重试、不盲回滚。
#23同档参考首字质量.650/端到端.754/速率.773，独立归一.741→37，±6护栏实际38。#73对应.841/.809/.837，归一.847→42，实际42。#2虽快但用户集中度不足门槛，保持40；#32参考.847→42保持；CC稀疏全部hold，无捏造算法分。

## 下一步调度交接
唯一正式入口 python3 /workspace/ops/rb8-v2-20261125/rb8.py --apply；只读入口--preflight。manifest.json固定完整mainSHA和13个代码/二进制/配置/allowlist哈希，acceptance.json绑定manifest哈希；漂移拒绝。STATE.json保存已回读8渠71key完整像及KRL窗口延续，人工调整必须停止并由父明确审查衔接，不自动覆盖。已续写旧唯一learning/state.json ordinal80（之前79），不是重置。每10轮批量经验边界为80/90/...；历史4轮旧reviews保留，只使用新maintenance.rb8_ten_round_reviews记录新制度。不要调用旧learning_state.py来触发4轮review，不每轮凑commit。未创建、修改或恢复任何routine，由父按routine-prompt-candidate.md保存90分钟任务。

## GPT
|编号及实际渠道名|旧→新权重|首字p50/p90(s)与n|端到端耗时p50/p90(s)|平均端到端token/s与n|错误/总请求(率)|
|---|---|---|---|---|---|
|#2 [SWBS]-GPT-0.16|40→40|2.57/10.89; n=15|8.00/22.00|37.95; n=106|0/121 (0.00%)|
|#23 [BL]-GPT-0.13|44→38|11.55/16.61; n=199|13.00/33.00|21.94; n=333|0/402 (0.00%)|
|#26 [KRL]-GPT-0.13|30→30|7.67/20.75; n=35|11.00/29.80|27.12; n=74|0/80 (0.00%)|
|#32 [SJ]-GPT-0.13|42→42|9.49/14.28; n=350|11.50/21.00|20.41; n=526|0/611 (0.00%)|
|#73 [HL]-GPT-0.13|48→42|7.41/18.33; n=126|10.00/26.10|28.51; n=289|1/304 (0.33%)|
## CC
|编号及实际渠道名|旧→新权重|首字p50/p90(s)与n|端到端耗时p50/p90(s)|平均端到端token/s与n|错误/总请求(率)|
|---|---|---|---|---|---|
|#67 [BL]-CC-1.1|43→43|缺测/缺测; n=0|72.00/77.60|96.98; n=3|0/3 (0.00%)| 小样本
|#68 [HL]-CC-1.1|47→47|缺测/缺测; n=0|29.50/44.30|114.22; n=2|0/2 (0.00%)| 小样本
|#72 [HL]-CC-0.9|50→50|缺测/缺测; n=0|12.00/12.00|111.28; n=1|0/1 (0.00%)| 小样本

## 后续政策修订（不改写上文首轮历史叙述）

2026-11-26 16:44（北京时间 UTC+8，pt79u）：已撤销 [KRL]-GPT-0.13 因配对/事故期 TTFT 基线不可识别而关闭上升分支的特殊锁。KRL 与其他 GPT 走同一独立层：映射 floor(50*q+.5)，单轮最多 ±6，不得一步跳到 50。窗账本仅观测。风险帽不变。

2026-11-26 20:14（北京时间 UTC+8，pt80u）：unknown 不得再单独禁止上调。该修正对全部授权 GPT/CC 渠道一致生效，不造 KRL 专属锁。救援/retry 证据仍只能阻上调。风险帽仍适用：10 分钟确认渠道故障/有效空回复 ≥2，或 1 小时有效分母 ≥20 且故障 ≥2 且率 ≥5%，压到至多 30。正式 runner 在 `/workspace/ops/rb8-v2-20261125/rb8.py`；本仓库此分支只同步安全的控制器逻辑与政策说明，不含生产库身份、配置、授权清单或日志。本次修订未对生产执行 `--apply`。详见 `docs/rb8-unknown-alone-no-longer-blocks-increase-20261126.zh.md` 与 `docs/rb8-controller-snapshot/`。

2026-11-29 16:35（北京时间 UTC+8，t83s542）：官方授权名单由 71 扩至 72，只增加已核实的 [SWBS]-GPT-0.16 / group=default / model=gpt-6.1-terra。`validate()` 仅允许 [HL]-GPT-0.13 / group=default / model=gpt-6.1-terra 为 enabled=False；其他授权键停用或出现名单外键仍失败。生成 SQL 仍只改 weight。正式 runner 在 `/workspace/ops/rb8-v2-20261125/rb8.py`；本仓库此分支只同步安全的控制器逻辑与政策说明，不含生产库身份、配置、授权清单或日志。本次修订未对生产执行 `--apply`。详见 `docs/rb8-allowlist-72-hl-terra-disable-exception-20261129.zh.md` 与 `docs/rb8-controller-snapshot/`。

2026-12-03 13:47（北京时间 UTC+8，t85u）：官方授权名单由 72 收缩为 71，只去掉已有意删除的 [BL]-GPT-0.13 / group=default / model=codex-auto-review。必须保留 [SWBS]-GPT-0.16 / default / gpt-6.1-terra。`validate()` 仍只允许 [HL]-GPT-0.13 / group=default / model=gpt-6.1-terra 为 enabled=False；其他授权键停用或出现名单外键仍失败。生成 SQL 仍只改 weight。正式 runner 在 `/workspace/ops/rb8-v2-20261125/rb8.py`；本仓库此分支只同步安全的控制器逻辑与政策说明，不含生产库身份、配置、授权清单或日志。本次修订未对生产执行 `--apply`。详见 `docs/rb8-allowlist-71-drop-bl-codex-auto-review-20261203.zh.md` 与 `docs/rb8-controller-snapshot/`。

## 2026-12-06

生产删除 `[SJ]-GPT-0.13`（#32）后，授权名单与控制器范围收缩为 7 渠 / 65 键；详见 `docs/rb8-controller-snapshot/ALLOWLIST-65-DROP-SJ-GPT-0.13.md`。正式入口不变；本修订未跑生产 `--apply`。

## 2026-12-07 65→57（t90s698）

因生产已下架 GPT-5.6-sol/terra，正式 allowlist 与控制器断言改为 7 渠 57 键；保留 SWBS terra 与 HL terra 禁用例外；不中途 --apply。详见 `rb8-allowlist-57-drop-gpt-5.6-sol-terra-20261207.zh.md`。
