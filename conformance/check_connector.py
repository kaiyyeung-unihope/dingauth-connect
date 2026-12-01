#!/usr/bin/env python3
"""DingAuth role connector conformance checker.

Subcommands:
  keygen  create a test RSA key and a public JWKS file for DINGAUTH_CONNECTOR_JWKS_FILE (non-production only)
  check   call a connector and validate it against spec/connector-v1.openapi.yaml and docs/05-role-connector.md

Every request is sent with a freshly minted token (unique jti), like DingAuth does. The checker never reuses
one token, so apps that implement jti replay protection (RECOMMENDED, docs/06) are not penalised; idempotency
(REQUIRED, docs/05) is tested by repeating the same change with new tokens. --probe-replay additionally sends
one token twice and only reports whether the app rejects it.

Never point --write checks at production. Use a dedicated test role and test person.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

import httpx
import jwt
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jsonschema import Draft202012Validator

KIT_ROOT = Path(__file__).resolve().parent.parent
SPEC = yaml.safe_load((KIT_ROOT / "spec" / "connector-v1.openapi.yaml").read_text(encoding="utf-8"))


def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator({"$ref": f"#/components/schemas/{name}", "components": SPEC["components"]})


def inline_validator(path: str, method: str) -> Draft202012Validator:
    schema = SPEC["paths"][path][method]["responses"]["200"]["content"]["application/json"]["schema"]
    return Draft202012Validator({**schema, "components": SPEC["components"]})


def keygen(args: argparse.Namespace) -> int:
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=False)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    kid = f"conformance-{uuid.uuid4().hex[:8]}"
    (out / "private.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (out / "private.pem").chmod(0o600)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    public.update({"kid": kid, "use": "sig", "alg": "RS256"})
    (out / "jwks.json").write_text(json.dumps({"keys": [public]}, indent=2), encoding="utf-8")
    (out / "kid").write_text(kid, encoding="utf-8")
    print(f"wrote {out}/private.pem, {out}/jwks.json, kid={kid}")
    print("Set DINGAUTH_CONNECTOR_JWKS_FILE to jwks.json in a NON-production environment only.")
    return 0


class Checker:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.base = args.base_url.rstrip("/")
        self.client = httpx.Client(timeout=args.timeout, verify=args.ca or True, follow_redirects=False)
        self.key = Path(args.key).read_bytes()
        self.kid = args.kid or (Path(args.key).parent / "kid").read_text().strip()
        self.failures: list[str] = []
        self.passes = 0

    def token(self, scope: str = "connector.read", *, typ: str = "dingauth-mgmt+jwt",
              aud: str | None = None, lifetime: int = 60, app: str | None = None) -> str:
        now = int(time.time())
        claims = {"iss": self.args.issuer, "aud": aud or self.args.audience, "sub": "admin:conformance",
                  "app": app or self.args.app_code, "scope": scope, "iat": now, "exp": now + lifetime,
                  "jti": str(uuid.uuid4())}
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"typ": typ, "kid": self.kid})

    def call(self, method: str, path: str, token, **kwargs) -> httpx.Response:
        """token: a fixed string (negative tests), None, or a callable that mints a fresh token per request."""
        if callable(token):
            token = token()
        headers = {"X-DingAuth-Request-Id": str(uuid.uuid4())}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.client.request(method, self.base + path, headers=headers, **kwargs)

    def expect(self, name: str, condition: bool, detail: str = "") -> bool:
        if condition:
            self.passes += 1
            print(f"PASS {name}")
        else:
            self.failures.append(name)
            print(f"FAIL {name} {detail}")
        return condition

    def expect_error(self, name: str, response: httpx.Response, status: int, code: str) -> None:
        body = _json(response)
        ok = response.status_code == status and validator("Error").is_valid(body) and body["error"]["code"] == code
        self.expect(name, ok, f"got {response.status_code} {response.text[:200]}")

    def expect_schema(self, name: str, response: httpx.Response, schema: Draft202012Validator) -> dict | None:
        body = _json(response)
        errors = [] if body is None else [e.message for e in schema.iter_errors(body)]
        ok = response.status_code == 200 and body is not None and not errors
        self.expect(name, ok, f"status={response.status_code} errors={errors[:3]} body={response.text[:200]}")
        return body if ok else None

    def run(self) -> int:
        read = self.reader  # callable: every request gets a new token and jti
        # Token rejection
        self.expect_error("no token -> 401", self.call("GET", "/manifest", None), 401, "INVALID_TOKEN")
        self.expect_error("typ at+jwt -> 401", self.call("GET", "/manifest", self.token(typ="at+jwt")), 401, "INVALID_TOKEN")
        self.expect_error("wrong audience -> 401",
                          self.call("GET", "/manifest", self.token(aud="urn:dingauth:app:other")), 401, "INVALID_TOKEN")
        self.expect_error("wrong app claim -> 401",
                          self.call("GET", "/manifest", self.token(app="other-app")), 401, "INVALID_TOKEN")
        self.expect_error("lifetime > 60s -> 401",
                          self.call("GET", "/manifest", self.token(lifetime=600)), 401, "INVALID_TOKEN")
        # Read endpoints
        manifest = self.expect_schema("manifest schema", self.call("GET", "/manifest", read), validator("Manifest"))
        if manifest:
            self.expect("manifest application.code", manifest["application"]["code"] == self.args.app_code)
        roles_body = self.expect_schema("roles schema", self.call("GET", "/roles", read), inline_validator("/roles", "get"))
        roles = roles_body["items"] if roles_body else []
        self.expect("roles not empty", bool(roles))
        if manifest and manifest["admission"]["policy"] == "ASSIGNED":
            self.expect("ASSIGNED policy has an admission role", any(r["grantsAdmission"] for r in roles))
        assignment_schema = inline_validator("/assignments", "get")
        for role in roles[:10]:
            self.expect_schema(f"assignments schema [{role['code']}]",
                               self.call("GET", "/assignments", read, params={"role": role["code"], "limit": 50}),
                               assignment_schema)
        self.expect_error("unknown role -> 404",
                          self.call("GET", "/assignments", read, params={"role": f"__missing_{uuid.uuid4().hex[:6]}"}),
                          404, "UNKNOWN_ROLE")
        self.expect_error("read scope cannot write -> 403",
                          self.call("POST", "/assignments/grant", read, json=self._change(roles[0]["code"] if roles else "X")),
                          403, "INSUFFICIENT_SCOPE")
        if self.args.ding_user_id:
            effective = self.expect_schema("effective schema", self.call("GET", "/subjects/effective", read, params={
                "dingUserId": self.args.ding_user_id, "dingUnionId": self.args.ding_union_id}), validator("Effective"))
            if effective:
                self.check_default_roles_enumerable(read, effective)
            self.expect_error("identity conflict -> 409", self.call("GET", "/subjects/effective", read, params={
                "dingUserId": self.args.ding_user_id, "dingUnionId": "mismatch-" + uuid.uuid4().hex}), 409, "IDENTITY_CONFLICT")
        self.expect_error("unknown subject -> 404", self.call("GET", "/subjects/effective", read, params={
            "dingUserId": "missing-" + uuid.uuid4().hex, "dingUnionId": "missing-" + uuid.uuid4().hex}), 404, "UNKNOWN_SUBJECT")
        if self.args.probe_replay:
            self.probe_replay()
        if self.args.write:
            self.write_checks()
        print(f"\n{self.passes} passed, {len(self.failures)} failed")
        for name in self.failures:
            print(f"  - {name}")
        return 1 if self.failures else 0

    def check_default_roles_enumerable(self, read, effective: dict) -> None:
        """DEFAULT/DERIVED roles must be enumerable per person in /assignments and agree with /subjects/effective."""
        for entry in effective["roles"]:
            sources = {s["source"] for s in entry["sources"]}
            for source in sorted(sources & {"DEFAULT", "DERIVED"}):
                found, cursor = False, None
                for _ in range(500):  # paging guard
                    params = {"role": entry["role"], "limit": 200}
                    if cursor:
                        params["cursor"] = cursor
                    body = _json(self.call("GET", "/assignments", read, params=params))
                    if not body or "items" not in body:
                        break
                    found = found or any(
                        i["source"] == source and i["subject"].get("type") == "EMPLOYEE"
                        and i["subject"].get("dingUserId") == self.args.ding_user_id for i in body["items"])
                    cursor = body.get("nextCursor")
                    if found or not cursor:
                        break
                self.expect(f"{source} role [{entry['role']}] enumerable in /assignments (paged) and matches effective", found)

    def reader(self) -> str:
        return self.token()

    def writer(self) -> str:
        return self.token("connector.read connector.write")

    def probe_replay(self) -> None:
        """Informational only: jti replay protection is RECOMMENDED, never required."""
        token = self.token()
        first = self.call("GET", "/manifest", token)
        second = self.call("GET", "/manifest", token)
        if first.status_code != 200:
            print(f"INFO jti replay probe skipped (first call returned {first.status_code})")
        elif second.status_code == 401:
            print("INFO jti replay protection: enforced (recommended)")
        else:
            print("INFO jti replay protection: not enforced (recommended, not required; record the reason in the integration record)")

    def _change(self, role: str, expected: str | None = None) -> dict:
        body = {"role": role, "reason": "conformance check",
                "subject": {"type": "EMPLOYEE", "dingUserId": self.args.ding_user_id or "x",
                            "dingUnionId": self.args.ding_union_id or "x"}}
        if expected is not None:
            body["expectedVersion"] = expected
        return body

    def _manual(self, write) -> tuple[bool, str]:
        body = self.call("GET", "/assignments", write, params={"role": self.args.role, "limit": 200}).json()
        held = any(i["source"] == "MANUAL" and i["subject"].get("dingUserId") == self.args.ding_user_id for i in body["items"])
        return held, body["version"]

    def write_checks(self) -> None:
        if not (self.args.role and self.args.ding_user_id and self.args.ding_union_id):
            raise SystemExit("--write needs --role, --ding-user-id and --ding-union-id")
        write = self.writer  # callable: a new token per request
        result = validator("ChangeResult")
        initially_held, _ = self._manual(write)
        if initially_held:
            self.call("POST", "/assignments/revoke", write, json=self._change(self.args.role))
        try:
            _, v0 = self._manual(write)
            first = self.expect_schema("grant", self.call("POST", "/assignments/grant", write, json=self._change(self.args.role, v0)), result)
            self.expect("grant changed=true", bool(first and first["changed"]))
            second = self.expect_schema("grant again", self.call("POST", "/assignments/grant", write, json=self._change(self.args.role, v0)), result)
            self.expect("grant again changed=false (idempotent despite stale version)", bool(second) and not second["changed"])
            self.expect_error("revoke with stale version -> 409",
                              self.call("POST", "/assignments/revoke", write, json=self._change(self.args.role, v0)),
                              409, "VERSION_CONFLICT")
            held, v1 = self._manual(write)
            self.expect("version changed after grant", v1 != v0)
            revoke = self.expect_schema("revoke", self.call("POST", "/assignments/revoke", write, json=self._change(self.args.role, v1)), result)
            self.expect("revoke changed=true", bool(revoke and revoke["changed"]))
            again = self.expect_schema("revoke again", self.call("POST", "/assignments/revoke", write, json=self._change(self.args.role)), result)
            self.expect("revoke again changed=false", bool(again) and not again["changed"])
            missing = self._change(self.args.role)
            missing["subject"] = {"type": "EMPLOYEE", "dingUserId": "missing-" + uuid.uuid4().hex, "dingUnionId": "missing"}
            self.expect_error("grant unknown subject -> 404",
                              self.call("POST", "/assignments/grant", write, json=missing), 404, "UNKNOWN_SUBJECT")
        finally:
            held, _ = self._manual(write)
            if initially_held and not held:
                self.call("POST", "/assignments/grant", write, json=self._change(self.args.role))
            if not initially_held and held:
                self.call("POST", "/assignments/revoke", write, json=self._change(self.args.role))


def _json(response: httpx.Response):
    try:
        return response.json()
    except ValueError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out-dir", required=True, help="new directory; must not exist")
    c = sub.add_parser("check")
    c.add_argument("--base-url", required=True, help="connector base, e.g. https://app.unihope.test/api/dingauth/connector/v1")
    c.add_argument("--app-code", required=True)
    c.add_argument("--issuer", default="https://auth.unihope.test")
    c.add_argument("--audience", help="default urn:dingauth:app:<app-code>")
    c.add_argument("--key", required=True, help="private.pem from keygen (the app must trust its jwks.json)")
    c.add_argument("--kid", help="defaults to the kid file next to --key")
    c.add_argument("--ca", help="CA bundle for HTTPS verification")
    c.add_argument("--timeout", type=float, default=5)
    c.add_argument("--ding-user-id")
    c.add_argument("--ding-union-id")
    c.add_argument("--probe-replay", action="store_true",
                   help="send one token twice and report (INFO only) whether the app rejects the replay")
    c.add_argument("--write", action="store_true", help="grant/revoke round trip; restores the initial MANUAL state")
    c.add_argument("--role", help="test role code for --write")
    args = parser.parse_args()
    if args.command == "keygen":
        return keygen(args)
    args.audience = args.audience or f"urn:dingauth:app:{args.app_code}"
    return Checker(args).run()


if __name__ == "__main__":
    sys.exit(main())
