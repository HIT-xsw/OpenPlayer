# OpenPlayer 进程协议 1.0

适用于 [Host](../openplayer/host.py)、[Python SDK](../openplayer/sdk.py)、[Node Agent](../templates/node-agent.js) 和 [Node 游戏桥接](../games/minecraft-java/main.js)。每个受控席位使用一个游戏进程和一个 Agent 进程。它们通过宿主交换消息，彼此没有直接的控制通道。CLI 和控制台在同一宿主内调用相同的 Room.control。

## 清单和传输

```json
{
  "kind": "agent",
  "id": "me.example",
  "version": "0.1.0",
  "protocol": "1.0",
  "entry": ["python", "main.py"],
  "requires": ["coop.squad@1"]
}
```

从插件目录运行入口 argv，按 UTF-8 JSON Lines 双向收发。每行一个对象并及时 flush，stdout 仅用于协议，stderr 用于诊断。Host 有 1 MiB 行上限。`python` 入口使用当前解释器，其他程序从 PATH 或插件相对路径解析。插件可用 `env` 声明额外环境变量名，不能在清单内放密钥。

- game 需要 `clock`（external 或 turn）、`provides`、`actions`。动作 ID 建议用命名空间和版本，如 `coop.follow@1`。参数校验支持 type、enum、required、properties、additionalProperties=false、items、minimum、maximum、minLength、maxLength、pattern。其余 JSON Schema 关键字没有执行保证。`config_schema`、`seat_schema` 可以内联或引用插件目录内的 JSON 文件。
- agent 使用 `requires` 和可选的 `optional`，后者是提示。必需能力按版本精确匹配。动作 `requires` 中的能力必须全部存在。Host 在创建房间时预检，游戏 ready 后再按实际能力和 allow 过滤。失去任意一个协作基础动作将撤下 `coop.squad@1`。新增权限通过重连生效。
- 清单协议固定为 1.0。插件协议字段不兼容时拒绝，缺少共享能力则返回 INCOMPATIBLE。清单摘要涵盖清单与输入 Schema，不涵盖完整源代码或环境。请单独锁定游戏依赖。

## 游戏侧消息

| 方向 | type | 核心字段和规则 |
| --- | --- | --- |
| Host → 游戏 | init | protocol、match_id、session_id、epoch、config、seat。不得用 Agent 配置代替游戏授权 |
| 游戏 → Host | ready | provides 和 control_rev，初始控制版本通常为 0 |
| 游戏 → Host | observation | 递增 obs_seq、tick、view。默认全量。可选 base_seq 表示按第一层 key 替换完整分区 |
| 游戏 → Host | window / window_closed | 回合制任务使用唯一 window_id、可选 choices 和 budget_ms。只有行动席能收到窗口 |
| Host → 游戏 | command | command_id、control_rev、action、args、source、based_on_seq、window_id、expected_active_id、start_within_ms、run_timeout_ms |
| 游戏 → Host | ack | command_id，ACCEPTED 表示已受理，REJECTED 带原因。受理不保证任务成功 |
| 游戏 → Host | result | command_id、status、reason、evidence。只影响匹配中的活动任务 |
| Host → 游戏 | renew | 带当前任务 ID 和控制版本。默认每 800 ms 一次，租约 3 秒 |
| Host → 游戏 | interrupt | request_id、expected_task_id、expected_rev、stop。停下并确认释放后才可接新任务 |
| 游戏 → Host | released | 相同 request_id、更新后的 control_rev、active=null。未获确认时 Host 拒绝覆盖并断开席位 |
| 双向 | resync / observation | 增量依赖缺失时暂停提交，申请全量快照。5 秒后仍未恢复则断开，急停锁不因同步解除 |
| 游戏 → Host | event / ended / error | 原生事件、终局比分与原因、不可继续的异常 |
| Host → 游戏 | close | 结束本进程，停止输入并清理回调。读到 EOF 时也要释放 |

连接身份由本席位专属进程通道与 session_id、epoch 共同确定。Host 发出的游戏命令均带会话字段。Game SDK 消息会回显，独占进程的桥接可由 Host 从当前通道补齐缺省标识。过时的显式标识直接丢弃。重连换新 session 和 epoch，旧任务不会重放。

## Agent 侧消息

初始化时 Host 发送 init，包含当前席位最小元数据、agent_config 对应的 config、可见动作 Schema 和已协商能力。Agent 返回 ready。之后每次决策都要回显 session_id、epoch、control_rev、window_id，并将 obs_seq 写入 based_on_seq。以下省略了游戏专属观测。

```json
{"type":"decision_request","session_id":"s","epoch":1,"control_rev":0,"window_id":"w1","obs_seq":7,"view":{"coop.squad@1":{"contact":"visible","leader_ref":"p2","in_range":false}},"choices":null,"allowed":["coop.follow@1","coop.rally@1","coop.hold@1"],"active":null,"budget_ms":2500}
{"type":"proposal","session_id":"s","epoch":1,"control_rev":0,"window_id":"w1","based_on_seq":7,"action":"coop.follow@1","args":{"target":"p2"}}
```

不行动时省略 action 和 args，填写 `"abstain":true`。Agent 还可能收到 ack、progress、result 与 close。宿主只在席位空闲且没有玩家接管时请求决策，每席一个在途请求，等待中只保留最新快照。旧版本、旧窗口、失效或越权提议不能落到游戏。耗时超过决策预算时，Host 丢弃该提议并重启 Agent。

## 时间和可靠性

- 动作的启动年龄按游戏进程本地记录的观测时间计算，默认窗口 3 秒。命令受理后另计运行时限，动作可在清单里设置 timeout_ms。执行器应在首次实际写入前再检查启动期限。Python 回调必须可取消，不能用同步长等待堵塞事件循环。
- 每席同一时间只有一个控制任务。玩家改令要先等旧任务 released。普通中断核对版本与目标任务，急停可撤掉当前任务并锁定席位。等待后的继续会对可恢复的玩家跟随或集合重新核对目标，其他情况重新调用策略。不会自动补做采集。
- Python SDK 缓存近期 1024 条命令和 256 条中断。相同 ID 相同消息返回先前回执，内容不同则报 ID_CONFLICT。终态包括 SUCCEEDED、FAILED、CANCELLED 和 UNKNOWN。写后断线视为 UNKNOWN，不能据此自动重发。去重是进程内有限缓存，跨进程的不可逆操作仍需游戏侧自己的幂等约束。
- `coop.squad@1` 由 contact、leader_ref、in_range 和可选 distance 描述。p2 只在本席当前会话内有意义。Minecraft 以水平距离不超过三格、坦克以曼哈顿距离一到两格为近邻。集合需要两个连续有效观测，随后等待玩家继续。非协作游戏不需要这套字段。

## 控制面和记录

HTTP 仅监听回环地址。每局随机凭证由启动 URL 换成 HttpOnly cookie，写入请求还需会话头、同源校验和 JSON 类型。CLI 从本机访问目录读取当前端口的凭证。不要分享含 join 参数的 URL。同一操作系统账户下的可信进程可访问该文件。本机插件也以当前用户权限执行。

`manifest.lock.json` 保存场景和版本摘要，新记录另存首次握手结果。`events.jsonl` 是按 Host 收件顺序追加的脱敏投影，`summary.json` 保存终态与事件 SHA-256。回放先核对摘要，按席位索引观测，用相邻事件推断活动任务。回放统计项是整局汇总，位置来自相应时刻的最近观测，不模拟未记录的游戏状态。旧版记录可能没有首次握手字段。
