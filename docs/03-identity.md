# 身份与部门标识

## 人员

DingAuth 与应用之间识别同一个人，使用钉钉企业内稳定标识：

| 字段 | 来源 | 用途 |
| --- | --- | --- |
| `dingUserId` | 钉钉企业 userid | 主匹配键 |
| `dingUnionId` | 钉钉 unionId | 必须同时一致，防止错配 |
| `centerEmployeeId` | DingAuth 员工 ID（目录 DTO 的 `id`） | 可选，应用订阅目录时建议保存，便于排查 |

规则：

1. 应用本地人员记录必须保存 `dingUserId` 和 `dingUnionId`。来源只能是目录订阅（需要 `allow_ding_identifiers`）
   或应用自己钉钉免登的服务端核验结果，不能由前端传入。
2. 连接器收到的人员主体，必须按 `dingUserId` 唯一匹配本地人员，再核对 `dingUnionId`。
   两者冲突返回 `409 IDENTITY_CONFLICT`；本地找不到返回 `404 UNKNOWN_SUBJECT`。
3. **不使用 corpId 匹配。** DingAuth 未配置真实 CorpId 时，其员工企业命名空间是 `app:<中央应用 clientId>`，
   与应用钉钉应用返回的真实 corpId 不同（见决策 D3）。同一企业内 userid 与 unionId 已足够唯一。
4. 不按姓名、手机号、邮箱匹配或合并人员。连接器授权时不得创建本地人员。

## 部门

部门主体使用 DingAuth 中心稳定部门 ID（`centerDepartmentId`，即目录部门 DTO 的 `id`）。
这不是钉钉数值部门 ID。只有订阅了目录、本地保存中心部门 ID 的应用才能支持按部门授权；
否则在 manifest 中声明 `capabilities.departmentGrants=false`。

`includeChildren=true` 表示授权覆盖该部门及全部下级部门，层级以应用本地已同步的目录为准。

## 人员状态

目录人员 `status` 为 `ACTIVE`、`DISABLED`、`LEFT`、`UNKNOWN`。
`employee.remove`（`reason=SCOPE_REMOVED`）表示退出授权范围，**不等于离职**，应用不得据此推断离职。
明确离职只通过人员 `status=LEFT` 传递。应用的准入判断应要求人员在本地为有效状态。
