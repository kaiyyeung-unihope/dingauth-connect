# dingauth-connect

把业务应用接入 DingAuth 统一管理中心的接入套件：规范、模板、提示词和一致性检查工具。

接入后：应用**继续用自己的钉钉应用免登**；**通讯录订阅 DingAuth**；**角色仍由应用自己存储和执行**，
DingAuth 管理中心通过应用提供的连接器接口统一查看和授予角色。

套件只规定 HTTP 协议和行为，**不限定编程语言、框架或库**，各应用用自己现有的技术栈实现。
当前版本见 [VERSION](VERSION)。

## 使用方式

**1. 申请接入**：应用负责人填写 [templates/app.dingauth.yaml](templates/app.dingauth.yaml)，交给 DingAuth 管理员。

**2. 分配凭据**：管理员按 [docs/02-onboarding.md](docs/02-onboarding.md) 分配应用编码、目录客户端和 webhook 密钥。
密钥只写入应用部署环境的私有配置，不放进提示词或仓库。

**3. 让 agent 改造应用**：在业务应用仓库中启动 agent，提供本仓库，并发送填好的 [PROMPT.md](PROMPT.md)：

```text
接入套件：https://github.com/kaiyyeung-unihope/dingauth-connect （版本 1.0.0）
应用编码：<app-code>
…（其余按 PROMPT.md 填写）
```

agent 会按 [AGENTS.md](AGENTS.md) 先调查应用并写出映射方案，等你确认后再实现和测试。

**4. 自测**：用一致性检查脚本验证连接器（外部工具，需要 Python，适用于任何技术栈的实现）：

```sh
pip install -r conformance/requirements.txt
python conformance/check_connector.py keygen --out-dir /tmp/dingauth-test-key
# 在非生产环境让应用信任 /tmp/dingauth-test-key/jwks.json（DINGAUTH_CONNECTOR_JWKS_FILE）
python conformance/check_connector.py check \
  --base-url https://<app>.unihope.test/api/dingauth/connector/v1 \
  --app-code <app-code> --key /tmp/dingauth-test-key/private.pem
```

**5. 验收上线**：按 [checklists/acceptance.md](checklists/acceptance.md) 完成联调，管理员在管理中心登记连接器地址。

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

[examples/](examples/) 中的 FastAPI 与 Node 代码是非规范性参考，不要求照搬。

## DingAuth 侧状态（2026-11-30）

- 目录订阅：已上线。
- 应用登记与凭据管理界面：待实现，之前由运维按 [02](docs/02-onboarding.md) 手工配置。
- 管理令牌签发与管理中心角色页面：待实现，应用可先按规范实现并用一致性检查自测。
