# dingauth-connect

把业务应用接入 DingAuth 统一管理中心的接入套件：规范、模板、提示词和一致性检查工具。

接入后：应用**继续用自己的钉钉应用免登**；**通讯录订阅 DingAuth**；**角色仍由应用自己存储和执行**，
DingAuth 管理中心通过应用提供的连接器接口统一查看和授予角色。

套件只规定 HTTP 协议和行为，**不限定编程语言、框架或库**，各应用用自己现有的技术栈实现。
当前版本见 [VERSION](VERSION)。

## 使用方式（管理员一个动作，其余由 agent 一次完成）

**1. 管理员在 DingAuth 管理中心执行一次"创建应用接入"。** DingAuth 生成一段填好的提示词
（模板见 [PROMPT.md](PROMPT.md)），其中含一次性**认领令牌**（24 小时有效，机密）。

**2. 把提示词粘贴给应用仓库里的 agent。** agent 按 [AGENTS.md](AGENTS.md) 一次做完：
调查现状 → 认领凭据 → 写差异清单 → 用应用自己的技术栈实现目录订阅与角色连接器 → 跑一致性检查与状态自检 → 交付 PR 文本。
需要决策时按 [默认决策表](docs/10-default-decisions.md) 自行决定，只有表中列出的少数情形才会向你提问
（认领 401、身份冲突、破坏性迁移等）。令牌用过、过期或错误时会停下，请在 DingAuth 重新生成。

**3. 审阅 PR。** 看变量名、差异清单、"默认决策与假设"、测试与检查记录。PR 里只有环境变量**名**，没有密钥。

**4. 人来部署。** 怎么发布由人决定并填入接入记录的"发布方式（由人填写）"；部署后重跑自检直到 webhook 与连接器健康：

```sh
pip install -r conformance/requirements.txt        # 外部检查工具需要 Python 3.10+，与应用技术栈无关
# 密钥来自私有配置的环境变量，不写在命令行里
python conformance/check_directory.py check --webhook-url https://<应用>/api/dingauth/webhook --app-code <app-code> --wait 300
python conformance/check_connector.py check --base-url https://<应用>/api/dingauth/connector/v1 --app-code <app-code> --key <测试私钥>
```

连接器检查需要应用在非生产环境信任测试 JWKS，见 [examples/README.md](examples/README.md) 与
[docs/06](docs/06-management-token.md)；`python conformance/check_directory.py selftest` 可验证检查工具自身。
最后按 [checklists/acceptance.md](checklists/acceptance.md) 勾掉 👤 项。

认领与自检的细节见 [docs/09](docs/09-claim-and-verify.md)。DingAuth 管理中心还不能创建接入时，
仍可按 [docs/02](docs/02-onboarding.md) 的手工后备流程分配凭据。

## 文档

| 文档 | 内容 |
| --- | --- |
| [01 架构与决策](docs/01-architecture.md) | 分工原则与已定决策 |
| [02 接入分配](docs/02-onboarding.md) | 分配什么、怎么配置、上线顺序 |
| [03 身份标识](docs/03-identity.md) | 人员与部门如何对应 |
| [04 目录订阅](docs/04-directory-consumer.md) | 拉取、游标、webhook 验签 |
| [05 角色连接器](docs/05-role-connector.md) | 5 个接口的语义与错误码，OpenAPI 见 [spec/](spec/connector-v1.openapi.yaml) |
| [06 管理令牌](docs/06-management-token.md) | DingAuth 调用应用时的令牌校验 |
| [07 安全要求](docs/07-security.md) | 凭据、网络、日志、授权边界 |
| [08 实现指南](docs/08-implementation-guide.md) | 与技术栈无关的落地要点 |
| [09 认领与自检](docs/09-claim-and-verify.md) | 认领令牌、固定路径、失败处理、状态自检 |
| [10 默认决策表](docs/10-default-decisions.md) | agent 无需提问的默认决策，以及必须询问的情形 |

机器可读规范：[连接器](spec/connector-v1.openapi.yaml)、[认领与自检](spec/onboarding-v1.openapi.yaml)。
变更记录见 [CHANGELOG.md](CHANGELOG.md)。

[examples/](examples/) 中的 FastAPI 与 Node 代码是非规范性参考，不要求照搬。

## DingAuth 侧状态（2026-12-01）

- 目录订阅：已上线。
- 一键接入（管理中心创建动作、`/api/onboarding/claim`、`/api/directory/v1/onboarding/status`）：DingAuth 侧开发中，
  以 DingAuth 发布说明为准；上线前按 [docs/02](docs/02-onboarding.md) 手工分配凭据。
- 管理令牌签发与管理中心角色页面：待实现，应用可先按规范实现并用一致性检查自测。
