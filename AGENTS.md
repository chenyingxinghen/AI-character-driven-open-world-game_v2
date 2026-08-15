python项目。项目环境：./.venv



&#x20; 
核心架构



&#x20; 当前设计可以概括为一句话：



&#x20; > 玩家回合和世界自转是两条并列管线，但都只产出结构化 effects，最终统一交给 EffectApplier 写入状态和事件日志。



&#x20; 玩家输入

&#x20;  -> TurnPipeline

&#x20;  -> Agent / GameAction / WorldTurn

&#x20;  -> effects

&#x20;  -> EffectApplier

&#x20;  -> DB / EventLog / WorldState / CharacterState



&#x20; 时间推进 / heartbeat / reconnect

&#x20;  -> SimulationPipeline

&#x20;  -> SessionClock / NPCPlanner / Causality

&#x20;  -> effects

&#x20;  -> EffectApplier

&#x20;  -> DB / EventLog / WorldState / CharacterState



&#x20; 1. 玩家事务管线



&#x20; TurnPipeline 负责处理玩家输入。它先推进到期的模拟 tick，然后再执行玩家回合。



&#x20; 职责包括：



&#x20; - 触发 SimulationPipeline.advance\_due\_ticks(trigger="player\_turn")

&#x20; - 调用 agent 或确定性 GameActionService

&#x20; - 调用 WorldTurnService 分析本回合社会因果

&#x20; - 渲染玩家可见反馈

&#x20; - 收集所有 effects

&#x20; - 交给 EffectApplier 统一提交



&#x20; 这让玩家行动不再是唯一的世界驱动力，而只是世界中的一个输入源。

&#x20; 注意：只有走确定性 GameActionService 的对话回合才会进入 WorldTurnService 的社会因果层；
&#x20; 走 agent 的回合不会产生 claim / contradiction / belief。意图置信度需达到 80 才会短路到确定性分支，
&#x20; 因此"点名说话"必须能被识别。`intent.py` 在 compound/interaction 分支之前先跑两条规则：
&#x20; `_match_direct_address`（"伊恩，你偷了钥匙吗？" — 开头的角色名加称呼分隔符，最长名优先，
&#x20; 简称只在唯一匹配时接受）和 `_character_from_seek_target`（"去找伊恩" — 目的地是人而不是地点）。



&#x20; 2. 世界自转管线



&#x20; SimulationPipeline 负责玩家不行动时的世界推进。



&#x20; 核心组成：



&#x20; - SessionClock：会话级逻辑时钟

&#x20; - NPCPlanner：NPC 自主行动规划器

&#x20; - CausalityService：持久因果状态

&#x20; - advance\_world\_time effect：推进世界时间

&#x20; - record\_world\_change effect：记录离屏事件

&#x20; - save\_character\_state / store\_memory / update\_character\_location：修改 NPC 状态



&#x20; 触发来源包括：



&#x20; - 玩家回合前补算

&#x20; - 前端 heartbeat

&#x20; - session reconnect

&#x20; - 手动 tick（advance\_tick 消息，trigger 记为 manual\_tick）



&#x20; 所以世界时间已经从 move\_player() 中抽离出来，不再依赖玩家移动。



&#x20; 3. 单一写入边界



&#x20; EffectApplier 是整个系统最关键的稳定点。



&#x20; 所有模块都不应该直接改数据库，而是产出类似这样的结构化效果：



&#x20; {"type": "advance\_world\_time", "minutes": 15}

&#x20; {"type": "update\_character\_location", "character\_id": "npc\_a", "target\_location\_id": "market"}

&#x20; {"type": "store\_memory", "character\_id": "npc\_a", "content": "..."}

&#x20; {"type": "record\_world\_change", "description": "...", "source": "npc\_a"}

&#x20; {"type": "update\_session\_metadata", "updates": {...}}

&#x20; {"type": "apply\_character\_decay", "character\_id": "npc\_a", "emotional\_rate": 0.1}



&#x20; 好处是：



&#x20; - 状态变更路径统一

&#x20; - 事件日志可追踪

&#x20; - 玩家回合和模拟 tick 可以共享同一套写入逻辑

&#x20; - 后续扩展新的自主行为，只需要新增 effect 类型或 effect 生产器



&#x20; 4. 因果状态层



&#x20; CausalityService 把过去散在 world\_turn.py 里的轻量因果抽成结构化状态：



&#x20; Fact      真实发生的事

&#x20; Claim     某人声称的事

&#x20; Belief    某角色相信的事

&#x20; Incident  正在发酵的事件

&#x20; Debt      人情、承诺、仇恨、债务

&#x20; Agenda    NPC 或主线目标推进状态



&#x20; 目前真正运行较多的是：



&#x20; - claims

&#x20; - help debts

&#x20; - facts

&#x20; - mainline agenda



&#x20; Belief 和 Incident 现在也接上了生产者，能跨 tick 发酵：

&#x20; - NPC 听到玩家 claim 时生成 belief，用 source\_claim\_id 指回来源

&#x20; - 当事人当面否认时，该 belief 的 confidence 下降并转为 doubted，同时开一个 incident

&#x20; - incident 带 involved\_character\_ids 和 location\_id，后续 tick 由 NPCPlanner 的 incident 策略推进

&#x20; 写入之外还有读回：`app/services/causal_digest.py` 的 `CausalDigestService` 把这些结构化状态渲染成提示词文本，
&#x20; 让持有 belief 的角色真的能照着它说话。`character_digest` 只取该角色自己的 belief / help debt / 牵连到它的 incident，
&#x20; 把 confidence 映射成自然语言档位，并把 doubted 的 belief 标成"开始动摇"；`session_digest` 给旁白列出未决 incident。
&#x20; `ContextBuilderService` 在 `build_dialogue_context` 注入前者（字段 `causal_digest`，再传给 `get_character_response_prompt`），
&#x20; 在 `build_agent_context` 注入后者。它只复述结构化状态已经承认的内容，不发明世界事实；
&#x20; 读取因果状态失败时退化成空文本，不会让一个回合中断。



&#x20; 5. NPC 自主层



&#x20; NPCPlanner 当前是规则优先，不依赖每 tick 调 LLM。



&#x20; 它大致做：



&#x20; 选出本 tick 行动 NPC

&#x20;  -> 读取 current\_goals / location / causality\_state

&#x20;  -> 判断行动倾向

&#x20;  -> 生成 npc\_move / npc\_pursue\_goal 等 effect

&#x20;  -> 记录 last\_action、memory、world\_change



&#x20; 每个 tick 还会先让当轮行动 NPC 的情绪回落基线、记忆重要度衰减（apply\_character\_decay effect），
&#x20; 衰减排在行动之前，避免本轮刚产生的情绪立刻被自己的衰减抹平。



&#x20; 当前按优先级短路的四条策略：



&#x20; - 调查 claim

&#x20; - 跟进 help debt（含还债）

&#x20; - 推进 incident

&#x20; - 推进个人目标（含寻找角色、避开玩家）



&#x20; 后续还可以扩展为：



&#x20; - 传播 rumor

&#x20; - 报复玩家

&#x20; - 推进势力目标



&#x20; 6. WebSocket 推送层



&#x20; 前端每 25 秒发送 ping。后端收到带 sessionId 的 ping 后，会触发：



&#x20; advance\_simulation\_and\_push(trigger="heartbeat")

&#x20;  -> advance\_due\_ticks

&#x20;  -> commit effects

&#x20;  -> 推送 world\_event

&#x20;  -> 推送 scene\_update



&#x20; 这就是“玩家停在页面上不输入，世界仍然可能变化”的最小闭环。



&#x20; 最终设计原则



&#x20; 这个架构的核心原则是：



&#x20; > 世界真相由结构化状态和 effect 决定，LLM 主要负责表达、局部推理和叙事润色。



&#x20; 也就是说：



&#x20; Simulation decides what happens.

&#x20; EffectApplier commits what changed.

&#x20; EventLog remembers what happened.

&#x20; Renderer/LLM explains it to the player.

&#x20; Director adjusts pacing, but不应掌控世界真相。



