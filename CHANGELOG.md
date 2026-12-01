# 变更记录

版本号遵循语义化版本：协议不兼容的改动才升主版本。

## 1.1.0 - 2026-12-01

向后兼容：协议、接口、字段、错误码均未改变，按 1.0.0 实现的应用无需改动即可继续工作。下列"必须"项是对 1.0.0 已有语义的澄清（1.0.0 已要求 `/assignments` 返回包括不可编辑来源在内的全部授权），新一致性检查会把遗漏报为失败。

### 新增

- **一步接入流程**：管理员在 DingAuth 管理中心做一次创建动作，agent 在应用仓库中一次完成其余全部工作。
  - [docs/09-claim-and-verify.md](docs/09-claim-and-verify.md)：认领令牌流程、固定路径、失败处理（401 即停止并请管理员重新生成）、状态自检与"健康"判定。
  - [spec/onboarding-v1.openapi.yaml](spec/onboarding-v1.openapi.yaml)：`POST /api/onboarding/claim` 与 `GET /api/directory/v1/onboarding/status`。
  - 固定路径：连接器 `/api/dingauth/connector/v1`，webhook `/api/dingauth/webhook`（已有应用可保留其他路径，由 DingAuth 登记）。
- [docs/10-default-decisions.md](docs/10-default-decisions.md)：默认决策表与"必须询问"的明确条件（身份冲突、破坏性迁移、表外事项等）。
- `conformance/check_directory.py`：目录黑盒检查（令牌、正确签名、错误签名、过期/未来时间戳、状态自检，密钥只经环境变量、不打印）与 `selftest` 自测模式。

### 变更

- **默认来源角色必须可枚举（澄清）**：`DEFAULT`/`DERIVED` 来源的角色必须在 `/assignments`（分页、逐人）中列出，并与 `/subjects/effective` 一致。
- **幂等是必须，`jti` 重放防护是建议**：明确幂等基于目标状态而非令牌；`conformance/check_connector.py` 对每个请求签发新令牌（此前复用同一令牌，与重放防护冲突），新增 `--probe-replay` 仅作信息提示，并新增默认角色可枚举检查。
- **`privileged` 失败安全**：除非明确低风险，一律为 `true`（仍可由中心授予）。
- AGENTS.md、PROMPT.md 围绕"一次完成"重写：先调查现状并写差异清单 → 认领 → 实现 → 验证 → 交付；PROMPT.md 成为由 DingAuth 填值的短模板，令牌标注为机密。
- 接入记录模板新增"差异清单""默认决策与假设""发布方式（由人填写）"；验收清单新增认领与交付、目录检查、默认角色枚举等项。
- 示例中的 `kitVersion` 更新为 1.1.0。

## 1.0.0 - 2026-11-30

首个版本：架构与决策、目录订阅规范、角色连接器规范（OpenAPI）、管理令牌、安全要求、实现指南、一致性检查（连接器）、示例与模板。
