# 角色连接器（应用作为提供者）

DingAuth 管理中心通过这组接口实时读取和修改应用内的角色授权。机器可读定义见
[spec/connector-v1.openapi.yaml](../spec/connector-v1.openapi.yaml)。

## 约定

- 基础路径固定为 `/api/dingauth/connector/v1`（相对应用 base URL）。已有应用如保留其他路径，由 DingAuth 登记，见 [09](09-claim-and-verify.md)。
- 只接受 HTTPS。每个请求都必须带有效管理令牌，见 [管理令牌](06-management-token.md)。
- DingAuth 每个请求带 `X-DingAuth-Request-Id`（UUID），应用写入日志与审计用于关联。
- 请求和响应为普通 JSON，不使用目录接口的 `status/data` 封装。
- 错误统一为 `{"error": {"code": "<错误码>", "message": "<给管理员看的中文原因>"}}`。
  `message` 会在管理中心原样展示，必须可读、不含内部堆栈或凭据。
- 所有接口 3 秒内响应。列表接口分页。

## 1. `GET /manifest`

需要 `connector.read`。返回应用信息和能力：

```json
{
  "protocolVersion": "1",
  "kitVersion": "1.1.0",
  "application": {"code": "designoa", "name": "DesignOA"},
  "admission": {"policy": "ALL_ACTIVE"},
  "capabilities": {"departmentGrants": true, "directorySubscribed": true}
}
```

- `admission.policy`：`ALL_ACTIVE`（本地有效人员都可进入）或 `ASSIGNED`（至少拥有一个 `grantsAdmission=true` 的角色才可进入）。
- `departmentGrants=false` 时，中心不提供按部门授权。

## 2. `GET /roles`

需要 `connector.read`。

```json
{
  "items": [
    {
      "code": "ADMIN",
      "name": "管理员",
      "description": "系统设置与人员角色管理",
      "privileged": true,
      "grantsAdmission": true,
      "grantable": {"employee": true, "department": true}
    },
    {
      "code": "APPLICANT",
      "name": "发起人",
      "description": "所有有效人员默认拥有",
      "privileged": false,
      "grantsAdmission": true,
      "grantable": {"employee": false, "department": false}
    }
  ]
}
```

- `code` 在本应用内稳定唯一，改名只改 `name`。
- `privileged=true` 时中心授予前要求管理员二次确认，**但仍允许授予**（决策 D2）。**失败安全**：除非明确低风险，一律 `true`，判定规则见 [10 默认决策表](10-default-decisions.md)。
- `grantable` 为 `false` 只允许用于隐式、默认或纯派生角色，不能因为"权限太高"而设为 `false`。

## 3. `GET /assignments?role=<code>&cursor=<c>&limit=<n>`

需要 `connector.read`。`limit` 默认 100，最大 200。返回某个角色的全部授权，包括不可编辑的来源：

```json
{
  "role": "ADMIN",
  "version": "a1b2c3",
  "items": [
    {
      "subject": {"type": "EMPLOYEE", "dingUserId": "0123", "dingUnionId": "abcd", "centerEmployeeId": "6f1c…", "name": "张三"},
      "source": "MANUAL",
      "editable": true
    },
    {
      "subject": {"type": "DEPARTMENT", "centerDepartmentId": "9e2d…", "name": "AI开发部", "includeChildren": false},
      "source": "DEPARTMENT_RULE",
      "editable": true
    },
    {
      "subject": {"type": "EMPLOYEE", "dingUserId": "0456", "dingUnionId": "efgh", "name": "李四"},
      "source": "DERIVED",
      "detail": "视觉创意部主管",
      "editable": false
    }
  ],
  "nextCursor": null
}
```

来源 `source`：

| 值 | 含义 | 可由中心编辑 |
| --- | --- | --- |
| `MANUAL` | 人员直接授权 | 是 |
| `DEPARTMENT_RULE` | 按部门授权（主体为部门） | 是 |
| `DERIVED` | 由组织事实派生（如部门主管） | 否 |
| `DEFAULT` | 全员默认角色 | 否 |

**默认来源角色必须可枚举**：`DEFAULT`（全员默认，如 APPLICANT）和 `DERIVED` 来源的角色，也必须在本接口中分页、逐人列出
（`source` 为 `DEFAULT`/`DERIVED`，`editable=false`，主体为每个满足条件的本地有效人员），不得用"全体"伪记录代替，
并且必须与 `/subjects/effective` 的结果一致（两处用同一段判断逻辑）。

`version` 是该角色可编辑授权的版本号（不透明字符串）。任何来源（中心或应用自己的后台）修改该角色的
`MANUAL` / `DEPARTMENT_RULE` 授权后，版本必须变化。

## 4. `POST /assignments/grant` 与 `POST /assignments/revoke`

需要 `connector.write`。请求体：

```json
{
  "role": "ADMIN",
  "subject": {"type": "EMPLOYEE", "dingUserId": "0123", "dingUnionId": "abcd"},
  "reason": "新任系统管理员",
  "expectedVersion": "a1b2c3"
}
```

部门主体：`{"type": "DEPARTMENT", "centerDepartmentId": "9e2d…", "includeChildren": true}`。

响应：

```json
{"changed": true, "version": "d4e5f6"}
```

语义：

1. **幂等（必须）**：目标状态已满足（已授予 / 已不存在）时返回 `200 {"changed": false}`，即使 `expectedVersion` 不一致。
   这让 DingAuth 在超时后重试是安全的。幂等基于**目标状态**，不基于令牌：重试时 DingAuth 会用新签发的令牌（新 `jti`）重发同一请求。
   令牌 `jti` 的重放防护是建议项而非必须项，见 [06](06-management-token.md)。
2. **并发**：目标状态未满足且 `expectedVersion` 与当前版本不一致时返回 `409 VERSION_CONFLICT`，中心提示刷新。
   未提供 `expectedVersion` 时不做版本检查。
3. **只改可编辑来源**：撤销只删除 `MANUAL` 或 `DEPARTMENT_RULE` 记录。撤销后若人员仍因 `DERIVED`/`DEFAULT` 拥有该角色，
   照常成功，中心会通过 effective 接口展示剩余来源。目标只存在不可编辑来源时返回 `422 SOURCE_NOT_EDITABLE`。
4. **业务约束由应用执行**：例如撤销后会导致待办无人处理、不能撤销默认角色等，返回 `422 BUSINESS_RULE`，
   `message` 写清原因。应用不对中心操作套用"本地操作人可授予角色清单"之类针对本地管理员的限制（决策 D2），
   但所有与操作人无关的业务约束都必须执行。
5. **不创建人员**：本地不存在该人员返回 `404 UNKNOWN_SUBJECT`，提示"应用尚未同步该员工"。
6. **审计**：与授权变更原子提交应用审计，操作人记 `dingauth:<管理员>`（来自令牌 `sub`，去掉 `admin:` 前缀），附 `reason` 与请求 ID；
   审计表放不下时的处理见 [10 默认决策表](10-default-decisions.md)。
7. 授权变更必须在下一次业务请求立即生效，不能依赖用户重新登录。

## 5. `GET /subjects/effective?dingUserId=<id>&dingUnionId=<id>`

需要 `connector.read`。返回某人在本应用的最终结果，用于中心"按人员查看各应用角色"和离职核对：

```json
{
  "subject": {"type": "EMPLOYEE", "dingUserId": "0123", "dingUnionId": "abcd", "name": "张三", "localStatus": "ACTIVE"},
  "admitted": true,
  "admissionReason": "所有有效人员可进入",
  "roles": [
    {"role": "ADMIN", "sources": [{"source": "MANUAL", "editable": true},
                                  {"source": "DEPARTMENT_RULE", "centerDepartmentId": "9e2d…", "editable": true}]},
    {"role": "APPLICANT", "sources": [{"source": "DEFAULT", "editable": false}]}
  ]
}
```

本地没有该人员时返回 `404 UNKNOWN_SUBJECT`。

## 错误码

| HTTP | `code` | 场景 |
| --- | --- | --- |
| 400 | `INVALID_REQUEST` | 参数或请求体格式错误 |
| 401 | `INVALID_TOKEN` | 令牌缺失、签名、类型、issuer、audience、有效期不正确 |
| 403 | `INSUFFICIENT_SCOPE` | 缺少 `connector.read` / `connector.write` |
| 404 | `UNKNOWN_ROLE` | 角色编码不存在 |
| 404 | `UNKNOWN_SUBJECT` | 人员或部门在应用本地不存在 |
| 409 | `VERSION_CONFLICT` | 版本不一致且目标状态未满足 |
| 409 | `IDENTITY_CONFLICT` | `dingUserId` 与 `dingUnionId` 对应不同本地人员或与本地记录不一致 |
| 422 | `SOURCE_NOT_EDITABLE` | 只存在派生或默认来源 |
| 422 | `NOT_GRANTABLE` | 角色不允许对该主体类型授予 |
| 422 | `BUSINESS_RULE` | 违反应用业务约束 |
| 503 | `UNAVAILABLE` | 应用暂时不可用，中心提示稍后重试 |
