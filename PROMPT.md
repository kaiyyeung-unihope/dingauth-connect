# 接入提示词模板

这是 DingAuth 管理中心"创建应用接入"时为管理员**自动填好**的提示词模板。管理员把填好的内容整段粘贴给在业务应用仓库里运行的 agent，
不需要自己填写或修改。提示词只说明接入目标，不指定编程语言、框架或库；实现方式由 agent 按应用现有技术栈决定。

> **认领令牌是机密。** 它单次有效、24 小时过期，持有它就能一次性取得应用的目录客户端密钥和 webhook 密钥。
> 只粘贴给要执行接入的 agent；不要发到群聊、工单或提交到仓库。用过或过期后不能再用，需要时在 DingAuth 重新生成。

---

```text
接入 DingAuth（一次完成，尽量不提问）。

套件：<kit-url>，版本 <kit-version>。先读套件的 AGENTS.md，并严格按它执行；决策按 docs/10-default-decisions.md。
issuer：<issuer>
应用编码：<app-code>
连接器基础路径：<connector-base-path>      （新应用为 /api/dingauth/connector/v1）
webhook 路径：<webhook-path>               （新应用为 /api/dingauth/webhook）

认领令牌（机密，单次有效，24 小时；只放在认领请求的 Authorization: Bearer 头里，不写入任何文件、日志、文档或 PR）：
<claim-token>

目标：应用继续用自己的钉钉免登；通讯录改为订阅 DingAuth；角色仍由应用存储和执行，并提供连接器接口。
用应用现有的技术栈和规范实现。不部署、不推送；最后给出 PR 文本（只写环境变量名）。
```

---

占位符说明（均由 DingAuth 填写）：

| 占位符 | 含义 |
| --- | --- |
| `<kit-url>`、`<kit-version>` | 套件地址与版本（与认领结果中的 `kitUrl`、`kitVersion` 一致） |
| `<issuer>` | DingAuth 地址，例如 test `https://auth.unihope.test`、生产 `https://auth.unihope.com` |
| `<app-code>` | 应用编码 |
| `<connector-base-path>`、`<webhook-path>` | 新应用为固定路径；已有应用保留的其他路径由 DingAuth 记录并填入 |
| `<claim-token>` | 单次认领令牌，**机密** |

其余信息（应用名称、目录客户端 ID、两个密钥、audience、webhook 与连接器完整地址、`envFile`）由 agent 调用认领接口取得，
不在提示词里。
