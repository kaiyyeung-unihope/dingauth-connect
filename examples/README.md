# 参考实现（非规范性）

这里的代码只用于对照理解协议行为，**不是接入要求**。应用用自己现有的技术栈实现，
不需要、也不应该为了接入而引入 FastAPI、Express 或这里用到的库。协议以 `docs/` 和 `spec/` 为准，
技术栈无关的落地要点见 [实现指南](../docs/08-implementation-guide.md)。

| 目录 | 内容 | 验证 |
| --- | --- | --- |
| `fastapi/` | Python 示例：管理令牌校验、连接器路由、webhook 验签，以及演示来源、幂等、版本冲突、不可编辑来源、业务约束、审计的内存存储 | 一致性检查 30/30 |
| `node/connector.ts` | TypeScript 示例：同等的 HTTP 层 | `tsc --strict` 通过；一致性检查 27/27（演示存储） |

示例只覆盖 HTTP 层与协议校验。真正的存储适配必须复用应用自己的角色服务，授权变更与审计原子提交。

目录订阅可对照 DesignOA（Python）的实现：
`Backend/app/modules/directory_events/application.py`（游标事务）与
`Backend/app/modules/identity/providers/directory_service.py`（令牌与接口调用）。

## 运行演示与一致性检查

一致性检查脚本是外部黑盒工具，对任何技术栈实现的连接器都适用，运行它需要 Python 3.10+。

```sh
python3 -m venv .venv
.venv/bin/pip install -r conformance/requirements.txt -r examples/fastapi/requirements.txt
.venv/bin/python conformance/check_connector.py keygen --out-dir /tmp/dingauth-test-key

DINGAUTH_ISSUER=https://auth.unihope.test DINGAUTH_APP_CODE=demo \
DINGAUTH_CONNECTOR_AUDIENCE=urn:dingauth:app:demo \
DINGAUTH_CONNECTOR_JWKS_FILE=/tmp/dingauth-test-key/jwks.json \
.venv/bin/uvicorn demo_app:app --app-dir examples/fastapi --port 9010 &

.venv/bin/python conformance/check_connector.py check \
  --base-url http://127.0.0.1:9010/api/dingauth/connector/v1 --app-code demo \
  --key /tmp/dingauth-test-key/private.pem \
  --ding-user-id u-alice --ding-union-id n-alice --write --role ADMIN
```

一致性检查不覆盖 `SOURCE_NOT_EDITABLE`、`BUSINESS_RULE` 和部门授权，这些依赖应用数据，由应用自己的测试覆盖
（见 `checklists/acceptance.md`）。
