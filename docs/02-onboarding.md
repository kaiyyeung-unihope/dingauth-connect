# 接入分配

## 主流程：管理员一个创建动作

DingAuth 管理中心提供"创建应用接入"：管理员执行一次，得到一段含**单次认领令牌**（24 小时）的提示词，
粘贴给应用仓库里的 agent。凭据分配、固定路径、webhook 与连接器登记都由 DingAuth 在创建时完成，
agent 通过认领接口一次拿到全部凭据并完成改造。完整流程、失败处理、自检见 [09 认领与自检](09-claim-and-verify.md)。

管理员不需要再填写本页的申请清单、手工分配目录客户端或 webhook 密钥。下面各节保留规则说明，
以及在认领流程不可用时的**手工后备流程**。

## 应用负责人提供（手工后备流程）

填写 [templates/app.dingauth.yaml](../templates/app.dingauth.yaml)：应用名称、负责人、test/dev 域名、
webhook 地址、连接器地址、需要的目录范围、是否需要钉钉标识、预计角色清单。

## DingAuth 管理员分配（认领流程由 DingAuth 自动完成，规则相同）

| 项目 | 规则 | 是否机密 | 写入位置 |
| --- | --- | --- | --- |
| 应用编码 `APP_CODE` | `^[a-z][a-z0-9-]{1,49}$`，全局唯一，分配后不改 | 否 | 应用配置、DingAuth 应用登记 |
| 目录客户端 ID | `<APP_CODE>-directory` | 否 | `DINGAUTH_DIRECTORY_CLIENT_ID` |
| 目录客户端密钥 | 随机 ≥ 32 字符，仅显示一次 | **是** | `DINGAUTH_DIRECTORY_CLIENT_SECRET`（应用私有配置） |
| 目录 webhook 密钥 | 随机 ≥ 32 字符 | **是** | 应用 `DINGAUTH_DIRECTORY_WEBHOOK_SECRET` 与 DingAuth webhook 配置，两边一致 |
| 连接器 audience | `urn:dingauth:app:<APP_CODE>` | 否 | `DINGAUTH_CONNECTOR_AUDIENCE` |
| 目录读取范围 | 员工/部门范围；需要身份匹配时开启 `allow_ding_identifiers` | 否 | DingAuth 后台「应用准入 → 服务目录读取」 |

每个部署环境（test、dev/生产）分别分配目录客户端和密钥，不共用。
应用编码和 audience 在各环境保持相同。

不分配的内容：

- 钉钉应用的 AppKey/AppSecret：应用自己的钉钉应用，由应用负责人在钉钉开放平台管理。
- DingAuth OIDC 登录客户端：本规范的应用自己免登，不需要。

## 在 DingAuth P1 上线前的手工步骤（运维）

1. 在 DingAuth 私有 `clients.yml` 中登记目录客户端（`client_credentials`、`directory.read`），重启导入。
2. 在后台「应用准入 → 服务目录读取」为该客户端配置范围，按需开启钉钉身份标识。
3. 在私有配置中追加 webhook：

```yaml
auth:
  directory:
    events:
      webhooks:
        - client-id: <APP_CODE>-directory
          url: https://<应用域名>/<webhook 路径>
          secret: <目录 webhook 密钥>
```

4. 确认 DingAuth 所有实例信任应用 HTTPS 证书（内部 CA 需导入 Java truststore）。
5. 通过安全渠道把密钥交给应用部署负责人，不经过聊天或提示词。

## 上线顺序

1. 应用在 test 环境完成接入并通过一致性检查。
2. 目录：应用先完成 bootstrap 基线，确认游标推进且 webhook 送达（DingAuth `directory_change.delivered_at` 不为空）。
3. 连接器：DingAuth 管理员登记连接器地址，在中心读取 manifest 和角色列表。
4. 关闭应用原有的钉钉通讯录同步任务，确认不会与目录订阅同时写入人员事实。
5. 生产环境重复上述步骤，使用生产环境的独立凭据。
