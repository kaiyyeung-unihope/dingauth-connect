"""Management token verification (docs/06-management-token.md)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import jwt

from .errors import ConnectorError

TOKEN_TYPE = "dingauth-mgmt+jwt"
MAX_LIFETIME = 60
LEEWAY = 30


@dataclass(frozen=True)
class ConnectorSettings:
    issuer: str
    app_code: str
    audience: str
    jwks_file: str | None = None  # non-production only; the app must refuse to start with it in production

    @property
    def jwks_url(self) -> str:
        return self.issuer.rstrip("/") + "/oauth2/jwks"


@dataclass(frozen=True)
class ManagementPrincipal:
    admin: str
    scopes: frozenset[str]
    token_id: str

    @property
    def audit_actor(self) -> str:
        return f"dingauth:{self.admin}"


class ManagementTokenVerifier:
    def __init__(self, settings: ConnectorSettings) -> None:
        self.settings = settings
        if settings.jwks_file:
            keys = json.loads(Path(settings.jwks_file).read_text(encoding="utf-8"))
            self._local = {k["kid"]: jwt.PyJWK(k) for k in keys["keys"]}
            self._remote = None
        else:
            self._local = None
            self._remote = jwt.PyJWKClient(settings.jwks_url, cache_keys=True, lifespan=300)

    def _key(self, token: str):
        kid = jwt.get_unverified_header(token).get("kid")
        if self._local is not None:
            if kid not in self._local:
                raise ConnectorError(401, "INVALID_TOKEN", "管理令牌无效")
            return self._local[kid].key
        return self._remote.get_signing_key_from_jwt(token).key  # refreshes once on unknown kid

    def verify(self, authorization: str | None, required_scope: str) -> ManagementPrincipal:
        if not authorization or not authorization.startswith("Bearer "):
            raise ConnectorError(401, "INVALID_TOKEN", "缺少管理令牌")
        token = authorization[len("Bearer "):]
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256" or header.get("typ") != TOKEN_TYPE:
                raise ConnectorError(401, "INVALID_TOKEN", "管理令牌类型无效")
            claims = jwt.decode(
                token, self._key(token), algorithms=["RS256"], audience=self.settings.audience,
                issuer=self.settings.issuer, leeway=LEEWAY,
                options={"require": ["iss", "aud", "sub", "exp", "iat", "jti", "scope", "app"]},
            )
        except ConnectorError:
            raise
        except (jwt.PyJWTError, KeyError, ValueError) as error:
            raise ConnectorError(401, "INVALID_TOKEN", "管理令牌无效") from error
        if claims["app"] != self.settings.app_code or claims["exp"] - claims["iat"] > MAX_LIFETIME:
            raise ConnectorError(401, "INVALID_TOKEN", "管理令牌无效")
        if not str(claims["sub"]).startswith("admin:"):
            raise ConnectorError(401, "INVALID_TOKEN", "管理令牌无效")
        scopes = frozenset(str(claims["scope"]).split())
        if required_scope not in scopes:
            raise ConnectorError(403, "INSUFFICIENT_SCOPE", "管理令牌权限不足")
        return ManagementPrincipal(admin=claims["sub"][len("admin:"):], scopes=scopes, token_id=claims["jti"])
