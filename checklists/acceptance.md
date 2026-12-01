# 验收清单

标注：🤖 agent 可在本地完成；👤 需要人工或真实环境。

## 认领与交付（一次完成）

- [ ] 🤖 认领令牌只出现在认领请求的 `Authorization` 头里；认领响应存于仓库之外的 600 临时文件并已删除
- [ ] 🤖 认领返回 401 时 agent 停止并请管理员重新生成（未重试、未继续实现）
- [ ] 🤖 `envFile` 只写入被 git 忽略的私有配置；`git check-ignore` 已确认；暂存区与历史中没有密钥原文
- [ ] 🤖 `docs/dingauth-connect.md` 含差异清单（现有 DingAuth/目录配置与认领结果逐项对比，机密不写值）
- [ ] 🤖 `docs/dingauth-connect.md` 含"默认决策与假设"，每个采用的默认都有依据；`privileged=false` 的角色有低风险依据
- [ ] 🤖 提问仅限默认决策表规定的情形，且合并为一条消息
- [ ] 🤖 PR 文本只含环境变量名，不含任何值；部署方式留给人（"发布方式（由人填写）"未被 agent 填写）
- [ ] 👤 管理员审阅 PR、差异清单与默认决策假设
- [ ] 👤 "发布方式（由人填写）"已填写，变量值已配置到部署环境

## 目录订阅

- [ ] 🤖 首次 bootstrap 写入人员、部门与游标原子提交；中途失败不留下半套数据
- [ ] 🤖 增量页游标乱序、`nextCursor` 不匹配、空页游标前进、未知 `kind` 均报错且游标不变
- [ ] 🤖 `employee.remove` 不把人员标记为离职；`status=LEFT` 正确处理
- [ ] 🤖 webhook：正确签名 2xx；错误签名、错误客户端、超出 300 秒时间窗返回 401
- [ ] 🤖 两个消费者并发时只有一个推进游标
- [ ] 🤖 `conformance/check_directory.py check` 通过：正确签名 2xx；错误签名、错误客户端、过期/未来时间戳、缺少签名头均 401
- [ ] 🤖 旧钉钉通讯录同步任务已关闭或默认禁用
- [ ] 👤 部署后 `check_directory.py check --wait 300`：状态自检中 webhook 已配置、无 `lastError`、`lastDeliveredAt` 有值
- [ ] 👤 test 环境：DingAuth `directory_change.delivered_at` 有值，应用游标推进
- [ ] 👤 test 环境：调动一名测试人员，十秒级内应用人员事实更新

## 角色连接器

- [ ] 🤖 无令牌、签名错误、`typ=at+jwt`、错误 audience、过期、`exp-iat>60s` 均返回 401
- [ ] 🤖 只读 scope 调用写接口返回 403
- [ ] 🤖 manifest、roles、assignments、effective 响应符合 OpenAPI
- [ ] 🤖 写接口幂等（必须）：grant 两次（用不同令牌）第二次 `changed=false`；revoke 两次同理
- [ ] 🤖 `jti` 重放防护：已实现（建议项）或在记录中写明未实现的理由；无论哪种，新令牌的重试都被正常处理
- [ ] 🤖 默认来源角色（`DEFAULT`/`DERIVED`）在 `/assignments` 中分页逐人可枚举，并与 `/subjects/effective` 一致
- [ ] 🤖 `privileged` 失败安全：除明确低风险角色外均为 `true`；管理员角色可由中心授予
- [ ] 🤖 过期 `expectedVersion` 且目标未满足返回 409；目标已满足返回 200 `changed=false`
- [ ] 🤖 撤销仅派生/默认来源返回 422 `SOURCE_NOT_EDITABLE`
- [ ] 🤖 违反业务约束返回 422 `BUSINESS_RULE`，消息为可读中文
- [ ] 🤖 `dingUserId` 与 `dingUnionId` 不一致返回 409 `IDENTITY_CONFLICT`；本地不存在返回 404
- [ ] 🤖 授权与审计原子提交；审计操作人为 `dingauth:<管理员>`
- [ ] 🤖 授权变更在下一次业务请求即生效
- [ ] 🤖 可以授予管理员角色
- [ ] 🤖 `conformance/check_connector.py` 只读检查通过（每个请求使用新令牌）；有测试角色与人员时 `--write` 检查通过
- [ ] 🤖 部门授权：`departmentGrants` 与应用现有部门授权概念一致（没有该概念则为 `false`），`includeChildren` 在请求时按本地目录层级计算
- [ ] 👤 状态自检中连接器 `configured=true`、`codeMatches=true`、探测状态健康（应用部署后）
- [ ] 👤 DingAuth 管理中心能读取应用 manifest 与角色（DingAuth P2 上线后）
- [ ] 👤 在中心授予/撤销测试人员角色，应用内立即生效且审计可见

## 登录与准入

- [ ] 🤖 应用自身免登链路不变；准入按 manifest 声明的策略执行
- [ ] 👤 真实钉钉客户端中由员工本人验证免登与准入（自动化不能替代）

## 安全

- [ ] 🤖 仓库无真实密钥或认领令牌；`.env.example` 使用统一变量名
- [ ] 🤖 检查脚本与日志不打印令牌、密钥；密钥只经环境变量传入，不写在命令行
- [ ] 🤖 生产环境设置 `DINGAUTH_CONNECTOR_JWKS_FILE` 时拒绝启动
- [ ] 🤖 日志不含令牌、签名、密钥、目录响应正文
