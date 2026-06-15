# Task 3 实现说明 & 演示截图指南（给团队看的工作笔记）

> 这份文档是写给你们团队（尤其负责 Task 3 的同学）的**理解和演示指南**，不是要交的报告正文。
> 报告正文在 `../Team Assignment - Final update and presentation.md` 的 `## 3.8` 节。
> 读完这份，你就知道：我到底改了什么、点 "Run Multi-Session Replay" 之后发生了什么、演示时要讲什么、该截哪些图。

---

## 0. 一句话总结

原来这个 MAS 辅导系统**每次运行都从零开始、跑完就忘**（`self.memory = {}` 用完即弃）。
我给它加了一个**跨会话的两层记忆**（短期记忆 STM + 长期记忆 LTM）和一个 **MemoryAgent** 来管它，让系统从"一次性诊断"变成"会记住历史、会对比变化、会验证 nudge 有没有用"的**长期辅导老师**。

---

## 1. 原来的系统有什么问题（Why）

打开 `mas/orchestrator.py`，`Orchestrator.__init__` 里就是 `self.memory = {}`。整个 pipeline 跑完，这个字典连同里面的 `student_index / gap_result / nudge_result` 就没了。
`output/` 下的 json 是写了，但**下一次运行从来不会读回来**。

后果（这些都是原来做不到的）：

- 看不出学生**进步了没**（每次都重新算一遍准确率，上一次的算法结果直接丢）。
- **nudge 发了就忘**，从不检查学生到底练没练、准不准——反馈环是断的。
- 看不出**遗忘**（以前会的题，现在忘了，系统没基准可比）。
- `days_since_last_activity` 用 2026 的"今天"去减 2023 的数据，算出 965 天，**毫无意义**。

---

## 2. 我加了什么（What）——文件清单

| 类型 | 文件 | 干什么 |
|---|---|---|
| 新增 | `mas/memory/models.py` | 常量、艾宾浩斯遗忘曲线 `m₀·e^(−λΔt)`、掌握度分级、LTM 空模板 |
| 新增 | `mas/memory/ltm.py` | `LongTermMemory`：加载 / **原子保存**（写临时文件再 rename，防崩溃写坏） |
| 新增 | `mas/memory/stm.py` | `ShortTermMemory`：包住原来的共享字典，再加 会话元信息 / delta / 对话缓存 |
| 新增 | `mas/agents/memory_agent.py` | **MemoryAgent**：两层记忆的唯一管理者，4 个接入时机 + 6 步巩固 |
| 新增 | `session_replay.py` | 多会话回放脚本（"So What" 的证据生成器） |
| 新增 | `input/学习轨迹_followup.json` | **标注过的合成后续数据**（模拟学生下周回来重练） |
| 改 | `config.py` | 加了 `LTM_DIR / MEMORY_ENABLED / DECAY_LAMBDA` 等配置 |
| 改 | `mas/orchestrator.py` | 在 4 个时机调用 MemoryAgent（见第 4 节） |
| 改 | 4 个 agent | 让它们能"看到"历史（delta、轨迹、nudge 效果） |
| 改 | `web_app/` | 新增 `/api/memory`、`/api/replay` 和 "Longitudinal Memory" 标签页 |

**重要设计：原来的 4 个 agent 接口完全没变。** 它们照旧往共享字典里读写；MemoryAgent 只是把那个字典"包"进了 STM，再额外提供历史信息。所以你**关掉记忆**（`MEMORY_ENABLED=false`）时，系统行为和原来一模一样（已验证：只产出 `01~04`，没有 `ltm/`、没有 `05`）。

---

## 3. ★点 "Run Multi-Session Replay" 之后，到底发生了什么

这是你最想懂的部分。一步步说：

**第 1 步：前端** 点按钮 → `POST /api/replay` → 后端用子进程跑 `session_replay.py`（强制 `SIMULATION_MODE=true`，**不需要真实 API key**）。

**第 2 步：`session_replay.py` 准备时间线。**
读两份数据：
- `input/学习轨迹.json` —— 真实数据，里面有 6 个会话 `S_001~S_006`（2023 年 10 月）。
- `input/学习轨迹_followup.json` —— 我造的后续 3 个会话 `S_007~S_009`（10/29、11/5、11/12），模拟学生下周回来**重练之前不会的题（print/return、作用域、递归、默认参数陷阱）并做对了**。

> 为什么要造这份数据？因为真实数据里**每个主题的练习都挤在同一次会话里**（没有哪个主题横跨多次会话），所以光靠真实数据，系统**看不出"进步"**——一个主题要么没出现，要么出现就定格了。造一份"学生回来重练并变好"的后续数据，才能把"进步 + nudge 有效 + 错误被解决"这三件事演示出来。这点在报告 `3.8 So What` 和数据文件开头都**明确标注**了，是诚实的。

**第 3 步：从干净的冷启动开始**（先删掉旧 `ltm/STU_2023001.json`），然后**循环 9 次**，每次 = 一次完整的 `Orchestrator.run()`：

- **累积前缀切分**：第 k 次只看"时间戳 ≤ 第 k 个会话结束时刻"的活动。也就是说第 3 次看到的是前 3 次的**全部**练习（准确率反映累积掌握度，曲线才平滑）。切出来的数据写到 `input/sessions/S_k/`。
- 每次跑 `Orchestrator.run(input_dir=..., session_meta={这次是第几个会话、日期是哪天})`。

**第 4 步：每一次 `run()` 内部（这是核心）。**

| 时机 | 动作 |
|---|---|
| **Phase 0（新增）** | `MemoryAgent.init_session`：加载上一次留下的 LTM，新建一个空的 STM。第 1 次没有 LTM → 冷启动，delta 为空（=和原系统行为一致）。 |
| **Phase 1** | TraceAnalyzer 算出这次的 `student_index`；紧接着 `MemoryAgent.compute_delta` ——**拿这次的 index 和上一次留下的 index 对比**，算出：哪些主题进步≥10pp、哪些退步≥10pp、新增了哪些错误、解决了哪些错误。这个 delta 存进 STM。 |
| **Phase 2** | GapDetector 规则检测**多了 3 条纵向规则**（见下）；模拟 LLM 出 gap 报告。 |
| **Phase 3** | NudgeGenerator 根据 LTM 里"哪种 nudge 对这个学生最有效"做**个性化调整**，并给每条 nudge 打 `calibration` 标记；记录这次发了哪些 nudge。 |
| **Phase 4** | `MemoryAgent.consolidate` —— **巩固**：把这次成果合并进 LTM（见下），然后**原子写回 `ltm/STU_2023001.json`**。 |

**GapDetector 新增的 3 条纵向规则**（确定性，不依赖 LLM）：

- `regression`：某主题准确率比上次**掉了 ≥10pp** → severity high（"退步了"）。
- `stale_improvement`：以前弱、后来练好了、但已经 ≥7 天没再碰 → medium（"可能只是临阵磨枪，没真记住"）。
- `persistent_pattern`：某错误模式在 LTM 里标记为 `persistent`（顽固） → 直接提到 high。

**`consolidate`（巩固）的 6 步**（设计文档 3.4.3 的落地）：

1. **追加掌握轨迹点**：每个练过的主题，把这次的（准确率、掌握度、触发了哪些 flag）作为一个点追加到它的轨迹里。
2. **更新错误模式**：这次的 behavioral_patterns 和 LTM 里的历史比对，命中就 `出现次数+1` 并更新状态（`new → improving → persistent`，连续 2 次不出现就 `resolved`）。
3. **结算 nudge 效果**：上次挂起的 nudge 归因——如果它针对的主题**这次进步 ≥10pp**，就给那种 nudge 类型记一功（标 `unverified`，因为是相关性不是因果）。
4. **艾宾浩斯衰减**：这次**没练**的旧主题，用 `mastery × e^(−0.01 × 天数)` 衰减。如果从"精通(≥70%)"掉到"不精通"，标记 `regression_risk`。
5. **追加会话索引**：这次的整体统计（平均准确率、进步数、退步数等）。
6. **原子写盘**。

**第 5 步：** 跑完 9 次，LTM 里就是这个学生 9 次会话的完整纵向画像。生成 `output/05_memory_demonstration.json`（汇总）。

**第 6 步：** 后端返回成功，前端重新拉 `/api/memory`，画出图表。
你看到的：转圈 → "Replay complete — loading..." → Longitudinal Memory 标签页出现折线图、delta、效果柱、风险列表、会话历史。

---

## 4. 四个接入时机（When / Where）

记忆只在 4 个明确的点介入，不破坏原来的流程：

| 时机 | 在哪 | 调用什么 |
|---|---|---|
| 会话开始 | `orchestrator.py` Phase 0 | `MemoryAgent.init_session`（加载 LTM、建 STM） |
| 算完 index | `trace_analyzer.py` Step 3 后 | `MemoryAgent.compute_delta`（算变化） |
| 各 agent 拼 prompt 时 | 4 个 agent 的 `_build_*_input` | `MemoryAgent.get_context_for(...)`（注入历史） |
| 发完 nudge | `orchestrator.py` Phase 3 后 | `MemoryAgent.record_nudge_types` |
| 会话结束 | `orchestrator.py` Phase 4 | `MemoryAgent.consolidate`（巩固写盘） |

---

## 5. 结果（So What）怎么看 + 关键数字

跑完后看 `output/05_memory_demonstration.json`（或网页标签页）。9 次会话的关键结果：

| 结果 | 观察到的数字 | 证明了什么 |
|---|---|---|
| **能看到进步** | 函数基础、变量作用域、递归：0%→75%；默认参数陷阱：0%→66%。第 7~9 次分别报 `进步 4/3/1 个主题` | 系统能追踪跨会话的进步 |
| **反馈闭环** | nudge 有效率 = **17%**（54 条里有 8 条真的让主题进步≥10pp） | nudge 现在会被验证，不再"发了就忘" |
| **能抓到遗忘** | 变量与基本类型、列表与索引（本来 100% 精通）→ 衰减到 66%，被标记 regression_risk | 艾宾浩斯曲线在起作用 |
| **错误模式演化** | print/return 混淆：`顽固 → 已解决`；逻辑错误类仍是 `顽固` | 能跟踪错误模式的长期变化 |
| **整体趋势** | 平均准确率 75%→16%（下滑）→ 23%→26%（后续练习后回升） | 系统同时看得到退步和回升 |
| **时间基准修正** | `days_since_last_activity` 现在按会话日期算，不再是 965 天 | 时间终于有意义了 |

---

## 6. ★你应该截哪些图（截图清单）

前提：浏览器打开 `http://localhost:5000`，已经点过 **Run Multi-Session Replay** 并跑完（标签页里有数据）。

### 核心 5 张（都在 "Longitudinal Memory" 标签页）

| # | 截什么 | 一句话讲解词（写报告/口述用） |
|---|---|---|
| **图1** ★ | **Mastery Trajectory 折线图**（最大那张） | "原来每次从零算，现在能画出 9 次会话的掌握曲线——函数基础等从 0% 爬到 75%，这就是长期辅导的体现。" **（最重要的一张图）** |
| 图2 | **Latest Session Delta**（左下） | "最新一次会话相对上次的变化：哪些主题进步（绿）、退步（红），解决了哪些错误。" |
| 图3 | **Nudge Effectiveness 柱状图**（右上） | "三种 nudge 的有效率 17%——反馈环闭环了，原来这个数根本不存在。" |
| 图4 | **Regression Risk 列表**（右中） | "本来 100% 精通的变量与基本类型，42 天没碰，衰减到 66%，被自动标记——艾宾浩斯遗忘曲线。" |
| 图5 | **Session History 表格**（右下） | "每次会话的平均准确率：75%→16%→26%，下滑又回升，一次性诊断看不到这条曲线。" |

### 辅助 3~4 张（其他标签页，让故事更完整）

| # | 截什么 | 一句话讲解词 |
|---|---|---|
| 图6 | **MAS Architecture** 标签页的拓扑图 | "粉色的 MemoryAgent 节点——记忆作为一等公民加入了星型 MAS。" |
| 图7 | **MAS Architecture** 标签页右侧的 **Agent Communication Log** | "能看到 `memory_session_init / memory_delta_computed / memory_consolidated` 这些 MemoryAgent 消息——证明记忆在 4 个时机被调用。" |
| 图8 | **Analysis & Results** → **Gap Analysis** 里的 rule-based flags | "能看到新增的 `regression / stale_improvement / persistent_pattern` 这些纵向 flag。" |
| 图9（可选） | 文件 `ltm/STU_2023001.json` 或 `output/05_memory_demonstration.json` 的内容 | "这就是落到磁盘的长期记忆：掌握轨迹、错误模式、nudge 效果。" |

> 最少也要截 **图1 + 图3 + 图4** 这三张，足够撑起"So What"。

---

## 7. 报告 MD 的 "So What" 怎么配图

我已经在报告 `## 3.8` 的 So What 里放了 **3 个图片占位符**，文件里长这样：

```
![Image](REPLACE_WITH_FEISHU_URL_TRAJECTORY_CHART)
![Image](REPLACE_WITH_FEISHU_URL_EFFECTIVENESS_AND_RISK)
![Image](REPLACE_WITH_FEISHU_URL_SESSION_HISTORY)
```

操作（和 Task 1/2 里贴飞书图一样）：

1. 按第 6 节截好图（图1→trajectory；图3+图4 拼一张→effectiveness_and_risk；图5→session_history）。
2. 上传到飞书，拿到图片链接（就是其他章节那种 `https://internal-api-drive-stream.feishu.cn/...` 的 URL）。
3. 把对应占位符替换成真实链接即可。

---

## 8. 怎么运行（环境注意）

- **只跑 pipeline / 回放**（不需要 flask）：直接 `python main.py` 或 `python session_replay.py` 就行（用的是装了 `openai` 的那个 python）。
- **跑网页**：需要同一个 python 里**同时**有 `flask` 和 `openai`。你这台机器 `pip` 指向 Anaconda3.10（有 flask 无 openai），`python` 指向 PyCharm3.9.6（有 openai 无 flask），且 3.9.6 的 pip 有 SSL 报错。你既然已经成功跑起来了，说明你已经解决了这个——继续用你跑通的那个 python 就行。

常用命令（在 `software_modeling_and_analysis/` 目录下）：

```bash
python session_replay.py                 # 9 会话回放，生成 ltm/ + 05_memory_demonstration.json
SIMULATION_MODE=true python main.py      # 单次冷启动会话（记忆开启）
MEMORY_ENABLED=false SIMULATION_MODE=true python main.py   # 关闭记忆 = 原系统行为
# 网页：<你在用的 python> web_app/app.py  → http://localhost:5000
```

---

## 9. 如果被问到的几个"为什么"

- **Q：为什么 nudge 三种类型有效率都是 17%，一模一样？**
  A：因为模拟 LLM 给每个 gap 都同时生成三种 nudge（provocation/practice/reflection），所以"发了"和"起作用"都是按 gap 一起算的。真实系统里不同类型会分化。这是模拟数据的特性，不是 bug。

- **Q：为什么平均准确率从 75% 掉到 16%？是不是系统出错了？**
  A：不是。这是累积切分 + 真实数据的真实表现：早期会话只有几个简单主题（都对），后面越来越多难主题（全错）被加进来，平均自然往下掉。**这恰恰是"系统看得到下滑趋势"的价值**——原系统只看到最后的 16% 快照，看不出曾经 75%。

- **Q：那个 follow-up 数据是不是作弊？**
  A：不是作弊，是**明确标注的演示数据**。真实数据的结构（每主题练习挤在一次会话）天然展示不了"跨会话进步"，所以用一个标注清楚的后续段来演示记忆系统的能力。文件开头和报告里都写明了。

---

需要我针对哪一块再展开，或者帮你把截图占位符换成具体布局说明，随时说。
