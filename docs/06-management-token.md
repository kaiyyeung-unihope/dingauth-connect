# 管理令牌（DingAuth → 应用）

DingAuth 调用连接器时，在 `Authorization: Bearer <token>` 中携带自己签发的短期 JWT。
签名密钥与 DingAuth OIDC 相同，公钥在 `{DINGAUTH_ISSUER}/oauth2/jwks`。

> DingAuth 侧签发功能属于 P2，尚未上线。应用先按本节实现校验，用
> [conformance/check_connector.py](../conformance/check_connector.py) 生成的测试密钥自测。

## 格式

Header：

```json
{"alg": "RS256", "typ": "dingauth-mgmt+jwt", "kid": "<key id>"}
```

Claims：

| Claim | 值 |
| --- | --- |
| `iss` | `DINGAUTH_ISSUER`，如 `https://auth.unihope.com` |
| `aud` | `urn:dingauth:app:<APP_CODE>` |
| `sub` | `admin:<管理员用户名>` |
| `app` | `<APP_CODE>` |
| `scope` | 空格分隔：`connector.read`，写操作另含 `connector.write` |
| `iat`、`exp` | `exp - iat` ≤ 60 秒 |
| `jti` | 唯一 ID |

## 应用必须校验

1. `alg` 只接受 `RS256`；按 `kid` 从 JWKS 取公钥，JWKS 可缓存，遇到未知 `kid` 时刷新一次。
2. `typ` 必须是 `dingauth-mgmt+jwt`。**拒绝 `at+jwt`**，防止把 OIDC 访问令牌当成管理令牌。
3. `iss` 等于配置的 `DINGAUTH_ISSUER`，`aud` 等于配置的 `DINGAUTH_CONNECTOR_AUDIENCE`，`app` 等于 `DINGAUTH_APP_CODE`。
4. `exp` 未过期、`iat` 不在未来，时钟容差不超过 30 秒；`exp - iat` 超过 60 秒则拒绝。
5. 按接口检查 `scope`。
6. 审计操作人取 `sub` 中的管理员用户名，记为 `dingauth:<用户名>`。

### 重放防护（建议）与幂等（必须）

- **建议**（RECOMMENDED）：在令牌有效期内（≤ 60 秒）记住写请求的 `jti`，拒绝同一令牌的第二次使用。有现成缓存或存储时实现；
  不实现不算不合规，在接入记录里写明理由。
- **必须**（REQUIRED）：写接口幂等（见 [05](05-role-connector.md)）。幂等基于目标状态，与 `jti` 无关：
  DingAuth 超时重试时签发新令牌（新 `jti`），请求会被正常处理并返回 `changed=false`。
- 因此一致性检查（`conformance/check_connector.py`）对**每个请求**签发新令牌，不会复用同一令牌；
  加 `--probe-replay` 时额外把同一令牌发两次，只**报告**应用是否拒绝重放，不影响通过与否。
- 重放缓存若会拒绝"同一 `jti` 的第二次请求"，不得因此破坏幂等：新令牌的重试永远应被处理。

## 测试环境密钥覆盖

为在 DingAuth P2 上线前自测，应用可支持 `DINGAUTH_CONNECTOR_JWKS_FILE`，从本地文件读取 JWKS 代替远程 JWKS。
**生产环境配置了该变量时，应用必须拒绝启动。** 判断生产环境的方式沿用应用现有配置（如 `APP_ENV=production`）。
