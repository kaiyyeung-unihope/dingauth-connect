# 认领与自检（一次接入的主流程）

本节描述一次接入如何开始、如何拿到凭据、如何确认接好了。机器可读定义见
[spec/onboarding-v1.openapi.yaml](../spec/onboarding-v1.openapi.yaml)。这两个接口由 DingAuth 提供，
应用不实现它们。

## 流程总览

```
管理员在 DingAuth 管理中心执行一次「创建应用接入」
   └─ DingAuth 生成提示词（含单次认领令牌，24 小时有效）
管理员把提示词粘贴给应用仓库里的 agent
   ├─ 1 调查应用现状（只读，不需要凭据）
   ├─ 2 认领：POST <issuer>/api/onboarding/claim   → 一次性拿到凭据与 envFile
   ├─ 3 写差异清单；把 envFile 写入应用私有配置
   ├─ 4 实现目录订阅 + 连接器；写测试
   ├─ 5 运行一致性检查（连接器、目录）和状态自检，直到健康或指出阻塞项
   └─ 6 交付 PR 文本（只含环境变量名）；部署由人完成
管理员审阅 PR；人部署；再运行一次自检确认
```

管理员只做创建动作和审阅 PR；其余由 agent 一次完成。agent 的完整规则见 [AGENTS.md](../AGENTS.md)，
没有明确规定的决策见 [10 默认决策表](10-default-decisions.md)。

## 固定路径

相对应用基础地址（base URL）：

| 项目 | 路径 |
| --- | --- |
| 角色连接器 | `/api/dingauth/connector/v1` |
| 目录 webhook | `/api/dingauth/webhook` |

已有应用如果现有路由不方便采用固定路径，可以保留自己的路径（例如已有 `/api/directory-events/dingauth`），
DingAuth 会登记实际路径；agent 在差异清单中写明，并把最终路径放进 PR 文本，由管理员在 DingAuth 中核对。
新接入的应用一律使用固定路径，不再询问。

## 认领接口

```
POST <DINGAUTH_ISSUER>/api/onboarding/claim
Authorization: Bearer <认领令牌>
```

- 令牌**只**放在 `Authorization` 头里，不放查询串、不放请求体、不写入任何文件。
- 令牌是**机密**，等同密码：单次有效、24 小时过期。不要写入仓库、文档、日志、PR 文本或工单。
- 成功返回一次 JSON（HTTP 200），字段：`appCode`、`appName`、`issuer`、`directoryClientId`、
  `directoryClientSecret`、`webhookSecret`、`webhookUrl`、`connectorBaseUrl`、`connectorAudience`、
  `existing`（含可选 `oidcClientId`）、`kitUrl`、`kitVersion`、`envFile`。
- 第二次使用、已过期或令牌错误：一律 `401`，不再有更多信息。

### 处理响应的规则

1. **立即保存**：把响应体直接写入仓库之外、权限 600 的临时文件（例如系统临时目录下新建的私有目录），
   再从该文件读取字段。响应只返回一次，丢失就必须重新生成。不要先打印再保存。
2. `envFile` 是现成的 `KEY=VALUE` 文本，包含以下变量名：
   `DINGAUTH_ISSUER`、`DINGAUTH_APP_CODE`、`DINGAUTH_DIRECTORY_EVENTS_ENABLED`、
   `DINGAUTH_DIRECTORY_CLIENT_ID`、`DINGAUTH_DIRECTORY_CLIENT_SECRET`、`DINGAUTH_DIRECTORY_WEBHOOK_SECRET`、
   `DINGAUTH_CONNECTOR_ENABLED`、`DINGAUTH_CONNECTOR_AUDIENCE`。
3. 写入位置**沿用应用现有的密钥处理方式**：
   - 应用本来就用 git 忽略的本地环境文件（如 `.env`）→ 写入该文件，并先用 `git check-ignore` 确认被忽略；
   - 应用的部署配置由密钥管理系统、编排平台或运维私有仓库提供 → **不要**把密钥写进应用仓库的任何跟踪文件。
     只为本地测试在一个被 git 忽略的本地文件里写入，并在 PR 文本中列出变量**名**，让人配置到部署环境；
   - 不确定时按后一种处理。
4. 不提交、不打印、不记录日志、不回显到文档或 PR 文本。提交前用本地比对确认暂存区不含密钥原文（不要打印比对内容）。
5. 完成后删除临时文件。

### 失败处理

| 现象 | 处理 |
| --- | --- |
| `401` | **立即停止**，不要重试、不要猜测、不要继续实现。告诉管理员"认领令牌已被使用、已过期或错误，请在 DingAuth 重新生成提示词"，并说明已完成的只读调查结果保存在哪里。令牌单次有效，重试没有意义 |
| 网络错误、超时、证书错误 | 令牌可能尚未被消耗，也可能已被消耗。先修复网络（用 issuer 的 HTTPS 证书校验，不得关闭校验）后**重试一次**；仍是 `401` 则按上一行处理 |
| `5xx` | 同上，最多重试一次，仍失败则停止并报告 |
| 响应缺字段或 `appCode` 与提示词不一致 | 不使用该响应，停止并报告管理员；不要自行补值 |
| `kitVersion` 的主版本与手头套件不同 | 停止并询问（见默认决策表） |

重试只针对"没有拿到响应"的情形；已经拿到 200 响应后不再调用认领接口。

## 自检接口（无需管理员权限）

```
GET <DINGAUTH_ISSUER>/api/directory/v1/onboarding/status
Authorization: Bearer <目录客户端的 client_credentials 令牌，scope=directory.read>
```

令牌换取方式见 [04 目录订阅](04-directory-consumer.md)。返回（目录接口族可能带 `status/data` 封装，客户端应兼容）：

```json
{
  "appCode": "demo",
  "webhook":   {"configured": true, "url": "https://…/api/dingauth/webhook", "state": "…",
                "lastDeliveredAt": "2026-12-01T03:00:00Z", "lastError": null},
  "connector": {"configured": true, "status": "…", "latencyMs": 42, "kitVersion": "1.1.0", "codeMatches": true},
  "directory": {}
}
```

`state` 与 `status` 是 DingAuth 给出的状态标签，按原样显示，不要对未知取值做业务判断。

### 判定"健康"

由 `conformance/check_directory.py` 统一判定（见下节），规则如下：

| 项目 | 通过 | 警告 | 失败 |
| --- | --- | --- | --- |
| `appCode` | 与认领结果一致 | | 不一致 |
| webhook | `configured=true`、`lastError` 为空、`lastDeliveredAt` 有值 | `lastDeliveredAt` 为空（还没有目录变更被投递，等待或调动一名测试人员） | `configured=false`，或 `lastError` 非空，或 `state` 明确表示失败 |
| 连接器 | `configured=true`、`codeMatches=true`，探测状态不是失败 | `kitVersion` 低于本套件版本 | `configured=false`、`codeMatches=false`，或探测状态表示失败 |

**应用尚未部署时**，webhook 和连接器不可能健康（DingAuth 访问不到）。这不是 agent 的失败：
agent 用本地或 test 实例跑完检查后，把"等待人部署后重跑自检"作为**命名的阻塞项**写进交付说明，附上重跑命令。

## 一致性检查（外部黑盒，适用任何技术栈）

需要 Python 3.10+，安装 `conformance/requirements.txt`。所有密钥通过环境变量传入，工具不会打印它们。

```sh
# 目录：令牌、签名 webhook、错误签名、过期时间戳、状态自检
export DINGAUTH_ISSUER=… DINGAUTH_DIRECTORY_CLIENT_ID=… \
       DINGAUTH_DIRECTORY_CLIENT_SECRET=… DINGAUTH_DIRECTORY_WEBHOOK_SECRET=…   # 来自私有配置，不写进命令行
python conformance/check_directory.py check \
  --webhook-url http://127.0.0.1:<端口>/api/dingauth/webhook --app-code <app-code>
# 部署后：等待至多 300 秒直到 webhook 与连接器健康
python conformance/check_directory.py check --webhook-url https://<应用>/api/dingauth/webhook \
  --app-code <app-code> --wait 300

# 连接器：见 README 与 conformance/check_connector.py
python conformance/check_connector.py check --base-url <…/api/dingauth/connector/v1> …
```

`check_directory.py` 向应用 webhook 发送的测试通知只是"唤醒"（游标为 `0`），按协议应用只记录"需要补收"，
不会改变任何数据，也不会推进游标。它还有 `selftest` 子命令，不连任何外部系统即可验证签名逻辑与检查流程本身。

## 一次完成后的人工部分

1. 管理员审阅 PR（变量名、差异清单、默认决策的假设、测试记录）。
2. 人把变量**值**配置到部署环境（来源：管理员持有的认领结果，或在 DingAuth 重新生成），按"发布方式"部署；
   部署方式由人填写在 `docs/dingauth-connect.md` 的"发布方式（由人填写）"一节，agent 不决定。
3. 部署后重跑自检直到健康，勾选 [checklists/acceptance.md](../checklists/acceptance.md) 中的 👤 项。
