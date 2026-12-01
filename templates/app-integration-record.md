# DingAuth 接入记录

> 放在业务应用仓库 `docs/dingauth-connect.md`。**不要写入任何密钥、认领令牌或其值**，只写变量名。
> 前 5 节由 agent 填写；"发布方式（由人填写）"由人填写，agent 不决定。

- 套件版本（实际遵循的 `VERSION`）：`<VERSION>`；认领结果 `kitVersion`：`<kitVersion>`
- 应用编码：`<app-code>`
- DingAuth issuer：`<issuer>`
- 连接器基础路径：`<path>`（固定默认 `/api/dingauth/connector/v1`）
- webhook 路径：`<path>`（固定默认 `/api/dingauth/webhook`）

## 现状调查

| 项目 | 现状 | 位置（文件/表） |
| --- | --- | --- |
| 技术栈（语言/框架/存储/后台任务/测试） | | |
| 令牌校验、HMAC、HTTP 调用所用依赖（已有或新增及理由） | | |
| 登录方式 | | |
| 钉钉 userid / unionId 存储 | | |
| 通讯录来源 | | |
| 需关闭的旧同步任务 | | |
| 角色定义 | | |
| 人员授权 | | |
| 部门授权 | | |
| 派生 / 默认角色 | | |
| 授权审计 | | |

## 差异清单（现有 DingAuth/目录配置 与 认领结果）

在认领后立即填写。机密项只写"有值/无值、一致/不同"，**不写值**。处理方式按 `docs/10-default-decisions.md`。

| 项目 | 应用现状（变量名/配置键/位置） | 认领结果 | 结论（一致/不同/缺失） | 处理 |
| --- | --- | --- | --- | --- |
| issuer | | | | |
| 应用编码 | | | | |
| 目录客户端 ID | | | | |
| 目录客户端密钥（只写有无与是否一致） | | | | |
| webhook 密钥（只写有无与是否一致） | | | | |
| webhook 路径 / URL | | | | |
| 连接器路径 / audience | | | | |
| 环境变量名（旧名 → 统一名） | | | | |
| `existing.oidcClientId` 与应用现有 OIDC 配置 | | | | |
| 套件版本 | | | | |

## 角色映射

| 角色 code | 名称 | privileged | grantsAdmission | 人员可授予 | 部门可授予 | 可能来源 |
| --- | --- | --- | --- | --- | --- | --- |

准入策略：`ALL_ACTIVE` / `ASSIGNED`，依据：

## 默认决策与假设

逐条写出采用了 `docs/10-default-decisions.md` 的哪一条、依据是什么。管理员在 PR 中审阅。

| 默认决策表条目 | 采用的结论 | 依据（代码位置或事实） |
| --- | --- | --- |
| 1 准入策略 | | |
| 2 默认来源角色可枚举 | | |
| 3 幂等 / jti 重放防护（未实现时写理由） | | |
| 4 `privileged`（每个设为 false 的角色写依据） | | |
| 6 审计操作人写入方式 | | |
| 7 部门授权范围 | | |
| 其他 | | |

## 业务约束（返回 422 BUSINESS_RULE）

-

## 待确认问题（仅限默认决策表规定必须询问的情形）

-

## 验证记录

| 检查 | 命令（不含密钥值） | 结果 | 日期 |
| --- | --- | --- | --- |
| 应用自身测试 | | | |
| `check_connector.py` | | | |
| `check_directory.py check` | | | |
| 状态自检（webhook / 连接器） | | | |

阻塞项（命名；例如"等待人部署后重跑 `check_directory.py check --wait 300`"）：

-

## 发布方式（由人填写）

> agent 不填写、不决定本节。可预先列出需要配置的变量**名**；值由人从 DingAuth 认领结果（或重新生成）取得。

| 项目 | 内容 |
| --- | --- |
| 部署环境（test / dev / 生产）与顺序 | |
| 谁部署、何时部署 | |
| 部署方式（流水线、手工、编排平台） | |
| 变量值配置到哪里（密钥管理、部署私有配置） | |
| 需要配置的变量名 | `DINGAUTH_ISSUER` `DINGAUTH_APP_CODE` `DINGAUTH_DIRECTORY_EVENTS_ENABLED` `DINGAUTH_DIRECTORY_CLIENT_ID` `DINGAUTH_DIRECTORY_CLIENT_SECRET` `DINGAUTH_DIRECTORY_WEBHOOK_SECRET` `DINGAUTH_CONNECTOR_ENABLED` `DINGAUTH_CONNECTOR_AUDIENCE` |
| 部署后验证命令 | `python conformance/check_directory.py check --webhook-url <…> --app-code <…> --wait 300` |
| 回滚方式 | |
| 旧通讯录同步的停用时间与确认人 | |
| 旧凭据的停用安排（如有） | |
