# 验收清单

标注：🤖 agent 可在本地完成；👤 需要人工或真实环境。

## 目录订阅

- [ ] 🤖 首次 bootstrap 写入人员、部门与游标原子提交；中途失败不留下半套数据
- [ ] 🤖 增量页游标乱序、`nextCursor` 不匹配、空页游标前进、未知 `kind` 均报错且游标不变
- [ ] 🤖 `employee.remove` 不把人员标记为离职；`status=LEFT` 正确处理
- [ ] 🤖 webhook：正确签名 2xx；错误签名、错误客户端、超出 300 秒时间窗返回 401
- [ ] 🤖 两个消费者并发时只有一个推进游标
- [ ] 🤖 旧钉钉通讯录同步任务已关闭或默认禁用
- [ ] 👤 test 环境：DingAuth `directory_change.delivered_at` 有值，应用游标推进
- [ ] 👤 test 环境：调动一名测试人员，十秒级内应用人员事实更新

## 角色连接器

- [ ] 🤖 无令牌、签名错误、`typ=at+jwt`、错误 audience、过期、`exp-iat>60s` 均返回 401
- [ ] 🤖 只读 scope 调用写接口返回 403
- [ ] 🤖 manifest、roles、assignments、effective 响应符合 OpenAPI
- [ ] 🤖 grant 两次：第二次 `changed=false`；revoke 两次同理
- [ ] 🤖 过期 `expectedVersion` 且目标未满足返回 409；目标已满足返回 200 `changed=false`
- [ ] 🤖 撤销仅派生/默认来源返回 422 `SOURCE_NOT_EDITABLE`
- [ ] 🤖 违反业务约束返回 422 `BUSINESS_RULE`，消息为可读中文
- [ ] 🤖 `dingUserId` 与 `dingUnionId` 不一致返回 409 `IDENTITY_CONFLICT`；本地不存在返回 404
- [ ] 🤖 授权与审计原子提交；审计操作人为 `dingauth:<管理员>`
- [ ] 🤖 授权变更在下一次业务请求即生效
- [ ] 🤖 可以授予管理员角色
- [ ] 🤖 `conformance/check_connector.py` 只读检查通过
- [ ] 👤 DingAuth 管理中心能读取应用 manifest 与角色（DingAuth P2 上线后）
- [ ] 👤 在中心授予/撤销测试人员角色，应用内立即生效且审计可见

## 登录与准入

- [ ] 🤖 应用自身免登链路不变；准入按 manifest 声明的策略执行
- [ ] 👤 真实钉钉客户端中由员工本人验证免登与准入（自动化不能替代）

## 安全

- [ ] 🤖 仓库无真实密钥；`.env.example` 使用统一变量名
- [ ] 🤖 生产环境设置 `DINGAUTH_CONNECTOR_JWKS_FILE` 时拒绝启动
- [ ] 🤖 日志不含令牌、签名、密钥、目录响应正文
