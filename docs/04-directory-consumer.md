# 目录订阅（应用作为消费者）

本节描述 DingAuth 已上线的接口，与应用技术栈无关。DesignOA（Python）是现有的一个实现，可对照参考，
不要求照搬（`Backend/app/modules/directory_events/application.py`、`Backend/app/modules/identity/providers/directory_service.py`）。

## 获取令牌

```
POST {DINGAUTH_ISSUER}/oauth2/token
Authorization: Basic base64(<目录客户端 ID>:<密钥>)
Content-Type: application/x-www-form-urlencoded

grant_type=client_credentials&scope=directory.read
```

令牌有效期约 5 分钟，按到期时间缓存复用，不要每次请求都换取。

## 响应封装

目录接口返回统一封装，`status` 必须为 `success`，数据在 `data` 中：

```json
{"status": "success", "code": 200, "info": "请求成功", "data": { ... }}
```

## 基线与增量

| 接口 | 说明 |
| --- | --- |
| `GET /api/directory/v1/changes/bootstrap` | 当前授权范围内一致的 `departments`、`employees`、`snapshotId`、`cursor`。首次消费保存为基线 |
| `GET /api/directory/v1/changes?after=<cursor>&limit=100` | 按递增游标返回 `items`、`nextCursor`、`hasMore`；每项含 `eventId`、`snapshotId`、`cursor`、`changes` |

变更种类：

| `kind` | 内容 |
| --- | --- |
| `department.upsert` | `value` 为完整部门 DTO |
| `employee.upsert` | `value` 为完整授权人员 DTO |
| `department.remove` | `id`，`reason=SCOPE_REMOVED` |
| `employee.remove` | `id`，`reason=SCOPE_REMOVED`（退出范围，**不是离职**） |

遇到未知 `kind` 必须失败并保留游标，不得跳过。

### 消费规则（必须）

1. 本地持久保存消费状态：`bootstrapped`、`cursor`。
2. 事实变更与新游标**原子提交**（关系型数据库用同一事务；其他存储见实现指南的等效机制）；失败整体回滚，下次从原游标重试。
3. 每页内 `cursor` 必须严格递增；处理完一页后 `nextCursor` 必须等于最后一项的 `cursor`，否则报错。
4. 空页时 `nextCursor` 必须等于请求的 `after`，否则报错。
5. 游标是全局序列，允许跳号。不得把 webhook 通知中的游标直接当作已消费进度。
6. 不得手工推进游标。故障修复后持续补收。
7. 同一应用多实例部署时，保证同时只有一个消费者推进游标（如数据库锁、行锁或应用已有的分布式锁）。
8. 定时兜底：没有收到 webhook 时，每 30 秒检查一次增量。

## 人员与部门 DTO

人员基础字段：`id`、`name`、`status`、`title`、`visibility`、`observedAt`。
开启 `allow_ding_identifiers` 的客户端另有：`dingUserId`、`dingUnionId`、`avatar`、`jobNumber`、`activated`、
`hiredAt`、`exclusiveAccount`、`fieldPresence`、`departments[]`（`departmentId/order/leader`）、
`positions[]`（`departmentId/main/title/managerUserId`）、`managerUserId`。

部门：`id`、`name`、`parentId`、`visibility`、`order`、`managerUserIds`；
标识授权客户端另有 `dingDeptId`、`parentDingDeptId`、`code`、`sourceIdentifier`。

- `status` 是中心访问状态；`activated` 仅表示钉钉是否激活，两者不能互相替代。
- 主管引用只在目标主管也在授权范围内时返回，否则为 `null`。
- `fieldPresence` 区分来源缺失、空值与已返回。不要把缺失字段当作清空。

完整定义以 DingAuth 仓库 `docs/directory-service-profile-contract.md` 为准。

## Webhook 唤醒

DingAuth 在有新变更时向应用登记的 HTTPS 地址发送：

```
POST <应用 webhook 地址>
Content-Type: application/json
X-DingAuth-Client: <目录客户端 ID>
X-DingAuth-Timestamp: <Unix 秒>
X-DingAuth-Signature: <hex(HMAC-SHA256(secret, timestamp + "." + 原始正文字节))>

{"eventId":"<UUID>","cursor":"123"}
```

应用必须：

1. 读取**原始请求体字节**计算签名，用常量时间比较。
2. 校验 `X-DingAuth-Client` 等于本应用目录客户端 ID。
3. 时间戳与本机相差超过 300 秒则拒绝。保持主机时钟同步。
4. 验签通过后只记录"需要补收"并尽快返回 2xx，补收在后台 worker 中执行。不在 webhook 请求内处理目录。
5. 验签失败返回 401，不记录请求体内容。

DingAuth 收到 2xx 才标记送达；否则退避重试，最长每 5 分钟一次。同一客户端只保留最新一次通知。

## 验证

`conformance/check_directory.py` 按本节规则对应用 webhook 做黑盒检查（正确签名、错误签名、错误客户端、过期时间戳），
并读取 DingAuth 的自检接口，见 [09](09-claim-and-verify.md)。

## 删除旧的通讯录同步

接入后，应用原有直接调用钉钉通讯录接口的同步任务、钉钉 Stream 订阅必须关闭或删除，
不能与目录订阅同时写入人员事实。应用自己的钉钉应用仍可用于免登、消息、待办等非通讯录能力。
