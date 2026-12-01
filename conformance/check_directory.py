#!/usr/bin/env python3
"""DingAuth directory subscription conformance checker (black box, any tech stack).

Subcommands:
  check     request a directory token, send signed and bad test webhooks to the app, read DingAuth's onboarding status
  selftest  verify this tool's own signing logic and check flow against local fakes; touches no external system

Secrets are read ONLY from environment variables and are never printed:
  DINGAUTH_ISSUER                      e.g. https://auth.unihope.test   (or --issuer)
  DINGAUTH_DIRECTORY_CLIENT_ID         (or --client-id)
  DINGAUTH_DIRECTORY_CLIENT_SECRET
  DINGAUTH_DIRECTORY_WEBHOOK_SECRET    (not needed with --skip-webhook)
  DINGAUTH_APP_CODE                    optional; compared with the status endpoint (or --app-code)
  DINGAUTH_WEBHOOK_URL                 the app's webhook URL (or --webhook-url)

The test notification is only a wake-up ({"eventId": <uuid>, "cursor": "0"}); a correct app records "catch-up
needed" and does not change data or advance its cursor (docs/04-directory-consumer.md). Run it against a local or
test instance of the app. Exit code: 0 all checks pass (warnings allowed), 1 a check failed, 2 usage/config error.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import io
import json
import os
import re
import sys
import threading
import time
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml
from jsonschema import Draft202012Validator

KIT_ROOT = Path(__file__).resolve().parent.parent
MAX_SKEW_SECONDS = 300
SCOPE = "directory.read"
FAILURE_WORDS = {"FAIL", "FAILED", "FAILING", "FAILURE", "ERROR", "UNREACHABLE", "DOWN", "UNHEALTHY",
                 "TIMEOUT", "REJECTED"}


# ---------------------------------------------------------------- signing (docs/04-directory-consumer.md)

def sign(secret: str, timestamp: str | int, body: bytes) -> str:
    """hex(HMAC-SHA256(secret, timestamp + "." + raw body bytes))"""
    return hmac.new(secret.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256).hexdigest()


def notification_headers(client_id: str, secret: str, body: bytes, timestamp: int | None = None) -> dict[str, str]:
    ts = int(time.time()) if timestamp is None else int(timestamp)
    return {"Content-Type": "application/json", "X-DingAuth-Client": client_id,
            "X-DingAuth-Timestamp": str(ts), "X-DingAuth-Signature": sign(secret, ts, body)}


def test_body() -> bytes:
    return json.dumps({"eventId": str(uuid.uuid4()), "cursor": "0"}, separators=(",", ":")).encode()


def reference_verify(body: bytes, headers: dict[str, str], *, expected_client: str, secret: str,
                     now: float | None = None) -> bool:
    """Reference receiver rules from docs/04. Used by selftest; apps implement their own in their own stack."""
    lower = {k.lower(): v for k, v in headers.items()}
    client, ts, signature = (lower.get("x-dingauth-client", ""), lower.get("x-dingauth-timestamp", ""),
                             lower.get("x-dingauth-signature", ""))
    if not secret or not hmac.compare_digest(client.encode(), expected_client.encode()):
        return False
    try:
        sent = int(ts)
    except ValueError:
        return False
    if abs((time.time() if now is None else now) - sent) > MAX_SKEW_SECONDS:
        return False
    return hmac.compare_digest(sign(secret, ts, body), signature.lower())


# ---------------------------------------------------------------- status evaluation (docs/09-claim-and-verify.md)

def unwrap(body):
    """The directory API family may wrap bodies as {"status":"success","data":{...}}; accept both."""
    if isinstance(body, dict) and "appCode" not in body and body.get("status") == "success" and "data" in body:
        return body["data"]
    return body


def _looks_failed(label) -> bool:
    return any(tok in FAILURE_WORDS for tok in re.split(r"[^A-Za-z0-9]+", str(label or "").upper()))


def _version_tuple(text) -> tuple[int, ...] | None:
    try:
        return tuple(int(p) for p in str(text).split("."))
    except ValueError:
        return None


def evaluate_status(status: dict, *, app_code: str | None, kit_version: str | None,
                    require_delivered: bool = False) -> list[tuple[str, str, str]]:
    """Return (level, name, detail) with level in PASS / WARN / FAIL."""
    out: list[tuple[str, str, str]] = []

    def add(level, name, detail=""):
        out.append((level, name, detail))

    if app_code is not None:
        add("PASS" if status.get("appCode") == app_code else "FAIL", "status appCode matches",
            "" if status.get("appCode") == app_code else f"expected {app_code!r}, got {status.get('appCode')!r}")
    webhook = status.get("webhook") or {}
    if not webhook.get("configured"):
        add("FAIL", "webhook configured in DingAuth", "configured=false")
    else:
        add("PASS", "webhook configured in DingAuth")
        error = (webhook.get("lastError") or "").strip()
        if error:
            add("FAIL", "webhook has no delivery error", f"lastError={error[:200]}")
        elif _looks_failed(webhook.get("state")):
            add("FAIL", "webhook state is healthy", f"state={webhook.get('state')}")
        else:
            add("PASS", "webhook has no delivery error", f"state={webhook.get('state')}")
        if webhook.get("lastDeliveredAt"):
            add("PASS", "webhook delivered at least once", f"lastDeliveredAt={webhook['lastDeliveredAt']}")
        else:
            add("FAIL" if require_delivered else "WARN", "webhook delivered at least once",
                "no delivery recorded yet; wait for or cause a directory change (e.g. move a test person)")
    connector = status.get("connector") or {}
    if not connector.get("configured"):
        add("FAIL", "connector registered in DingAuth", "configured=false")
    else:
        add("PASS", "connector registered in DingAuth")
        if connector.get("codeMatches") is True:
            add("PASS", "connector manifest code matches appCode")
        else:
            add("FAIL", "connector manifest code matches appCode", f"codeMatches={connector.get('codeMatches')}")
        if _looks_failed(connector.get("status")):
            add("FAIL", "connector probe is healthy", f"status={connector.get('status')} latencyMs={connector.get('latencyMs')}")
        else:
            add("PASS", "connector probe is healthy", f"status={connector.get('status')} latencyMs={connector.get('latencyMs')}")
        remote, local = _version_tuple(connector.get("kitVersion")), _version_tuple(kit_version)
        if remote is not None and local is not None and remote < local:
            add("WARN", "connector kitVersion is current", f"app reports {connector.get('kitVersion')}, kit is {kit_version}")
    return out


def redact(text: str, secrets) -> str:
    for secret in secrets:
        if secret and len(secret) >= 4:
            text = text.replace(secret, "***")
    return text


def load_status_validator() -> Draft202012Validator:
    spec = yaml.safe_load((KIT_ROOT / "spec" / "onboarding-v1.openapi.yaml").read_text(encoding="utf-8"))
    return Draft202012Validator({"$ref": "#/components/schemas/OnboardingStatus", "components": spec["components"]})


def kit_version() -> str:
    try:
        return (KIT_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# ---------------------------------------------------------------- checker

class Checker:
    def __init__(self, args, secrets: dict[str, str]) -> None:
        self.args = args
        self.client_id = args.client_id
        self.client_secret = secrets["client_secret"]
        self.webhook_secret = secrets.get("webhook_secret", "")
        self.issuer = args.issuer.rstrip("/")
        self.secrets = [self.client_secret, self.webhook_secret]
        self.http = httpx.Client(timeout=args.timeout, verify=args.ca or True, follow_redirects=False)
        self.counts = {"PASS": 0, "FAIL": 0, "WARN": 0, "SKIP": 0}
        self.failures: list[str] = []
        self.token: str | None = None
        self.status_validator = load_status_validator()

    # -- output
    def emit(self, level: str, name: str, detail: str = "") -> None:
        self.counts[level] += 1
        if level == "FAIL":
            self.failures.append(name)
        line = f"{level} {name}" + (f" - {detail}" if detail else "")
        print(redact(line, self.secrets + ([self.token] if self.token else [])))

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.emit("PASS" if ok else "FAIL", name, "" if ok else detail)
        return ok

    # -- steps
    def get_token(self) -> bool:
        try:
            r = self.http.post(f"{self.issuer}/oauth2/token", auth=(self.client_id, self.client_secret),
                               data={"grant_type": "client_credentials", "scope": SCOPE})
        except httpx.HTTPError as exc:
            return self.check("directory token", False, f"{type(exc).__name__} (HTTPS certificate, network or issuer URL)")
        body = _json(r)
        token = body.get("access_token") if isinstance(body, dict) else None
        ok = r.status_code == 200 and isinstance(token, str) and bool(token)
        if not self.check("directory token (client_credentials, directory.read)", ok,
                          f"HTTP {r.status_code}; check the directory client id/secret and that the client has scope {SCOPE}"):
            return False
        granted = body.get("scope")
        if granted is not None and SCOPE not in str(granted).split():
            self.emit("WARN", "token scope", f"granted scope {granted!r} does not list {SCOPE}")
        self.token = token
        return True

    def fetch_status(self) -> dict | None:
        try:
            r = self.http.get(f"{self.issuer}/api/directory/v1/onboarding/status",
                              headers={"Authorization": f"Bearer {self.token}"})
        except httpx.HTTPError as exc:
            self.check("onboarding status reachable", False, type(exc).__name__)
            return None
        if r.status_code != 200:
            self.check("onboarding status reachable", False, f"HTTP {r.status_code}")
            return None
        status = unwrap(_json(r))
        errors = [e.message for e in self.status_validator.iter_errors(status)] if isinstance(status, dict) else ["not an object"]
        if not self.check("onboarding status schema", not errors, "; ".join(errors[:3])):
            return None
        return status

    def webhook_tests(self) -> None:
        url = self.args.webhook_url
        parts = urlsplit(url)
        loopback = parts.hostname in ("127.0.0.1", "localhost", "::1")
        if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
            self.check("webhook URL uses HTTPS", False, "only https:// (or http:// on loopback for local runs) is allowed")
            return
        now = int(time.time())

        def post(name: str, body: bytes, headers: dict[str, str], expect: str) -> None:
            try:
                r = self.http.post(url, content=body, headers=headers)
            except httpx.HTTPError as exc:
                self.check(name, False, type(exc).__name__)
                return
            ok = (200 <= r.status_code < 300) if expect == "2xx" else r.status_code == 401
            self.check(name, ok, f"expected {'2xx' if expect == '2xx' else '401'}, got HTTP {r.status_code}")

        body = test_body()
        good = notification_headers(self.client_id, self.webhook_secret, body, now)
        post("webhook: correct signature -> 2xx", body, good, "2xx")
        post("webhook: 200s-old timestamp (inside 300s window) -> 2xx", body,
             notification_headers(self.client_id, self.webhook_secret, body, now - 200), "2xx")
        bad_sig = dict(good, **{"X-DingAuth-Signature": "0" * 64})
        post("webhook: bad signature -> 401", body, bad_sig, "401")
        other = test_body()
        post("webhook: signature of a different body -> 401", other, good, "401")
        post("webhook: wrong client id -> 401", body, dict(good, **{"X-DingAuth-Client": self.client_id + "-other"}), "401")
        post("webhook: stale timestamp (-600s, correctly signed) -> 401", body,
             notification_headers(self.client_id, self.webhook_secret, body, now - 600), "401")
        post("webhook: future timestamp (+600s, correctly signed) -> 401", body,
             notification_headers(self.client_id, self.webhook_secret, body, now + 600), "401")
        post("webhook: missing signature headers -> 401", body, {"Content-Type": "application/json"}, "401")

    def report_status(self, results) -> int:
        for level, name, detail in results:
            self.emit(level, name, detail)
        return sum(1 for r in results if r[0] == "FAIL")

    def run(self) -> int:
        if not self.get_token():
            return self.finish()
        if self.args.skip_webhook:
            self.emit("SKIP", "webhook tests", "--skip-webhook")
        else:
            self.webhook_tests()
        deadline = time.monotonic() + max(0, self.args.wait)
        local_kit = kit_version()
        while True:
            status = self.fetch_status()
            if status is None:
                break
            results = evaluate_status(status, app_code=self.args.app_code, kit_version=local_kit,
                                      require_delivered=self.args.require_delivered)
            if not any(r[0] == "FAIL" for r in results) or time.monotonic() >= deadline:
                self.report_status(results)
                break
            remaining = int(deadline - time.monotonic())
            print(f"... status not healthy yet ({sum(1 for r in results if r[0] == 'FAIL')} failing); "
                  f"retrying, {remaining}s left")
            time.sleep(min(self.args.poll_interval, max(1, remaining)))
        return self.finish()

    def finish(self) -> int:
        c = self.counts
        print(f"\n{c['PASS']} passed, {c['FAIL']} failed, {c['WARN']} warnings, {c['SKIP']} skipped")
        for name in self.failures:
            print(f"  - {name}")
        return 1 if self.failures else 0


def _json(response: httpx.Response):
    try:
        return response.json()
    except ValueError:
        return None


# ---------------------------------------------------------------- selftest

class _Server:
    """Tiny local HTTP server on an ephemeral loopback port, for selftest only."""

    def __init__(self, handler_factory) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_factory)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


FAKE_CLIENT, FAKE_CLIENT_SECRET, FAKE_WEBHOOK_SECRET = "selftest-directory", "selftest-client-secret-not-real", "selftest-webhook-secret-not-real"
FAKE_TOKEN = "selftest-access-token-not-real"


def _fake_issuer(status_body: dict, wrap: bool):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, code, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            import base64
            length = int(self.headers.get("Content-Length", 0))
            form = self.rfile.read(length).decode()
            expected = "Basic " + base64.b64encode(f"{FAKE_CLIENT}:{FAKE_CLIENT_SECRET}".encode()).decode()
            if self.path == "/oauth2/token" and self.headers.get("Authorization") == expected and "directory.read" in form:
                self._send(200, {"access_token": FAKE_TOKEN, "token_type": "Bearer", "expires_in": 300, "scope": "directory.read"})
            else:
                self._send(401, {"error": "invalid_client"})

        def do_GET(self):
            if self.path == "/api/directory/v1/onboarding/status" and self.headers.get("Authorization") == f"Bearer {FAKE_TOKEN}":
                self._send(200, {"status": "success", "code": 200, "data": status_body} if wrap else status_body)
            else:
                self._send(401, {"error": "invalid_token"})

    return _Server(Handler)


def _fake_app(mode: str):
    """mode: good | accept-all (never verifies) | ignore-time (verifies HMAC but not the timestamp)."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            headers = dict(self.headers.items())
            if mode == "accept-all":
                ok = True
            elif mode == "ignore-time":
                client = headers.get("X-DingAuth-Client", "")
                ts = headers.get("X-DingAuth-Timestamp", "")
                ok = (client == FAKE_CLIENT and hmac.compare_digest(
                    sign(FAKE_WEBHOOK_SECRET, ts, body), headers.get("X-DingAuth-Signature", "").lower()))
            else:
                ok = reference_verify(body, headers, expected_client=FAKE_CLIENT, secret=FAKE_WEBHOOK_SECRET)
            self.send_response(204 if ok else 401)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return _Server(Handler)


HEALTHY_STATUS = {
    "appCode": "selftest",
    "webhook": {"configured": True, "url": "https://app.example.invalid/api/dingauth/webhook", "state": "HEALTHY",
                "lastDeliveredAt": "2026-12-01T00:00:00Z", "lastError": None},
    "connector": {"configured": True, "status": "HEALTHY", "latencyMs": 12, "kitVersion": kit_version() or "1.1.0",
                  "codeMatches": True},
    "directory": {},
}


def _run_check(app_url: str, issuer_url: str, **overrides) -> tuple[int, str]:
    args = argparse.Namespace(issuer=issuer_url, client_id=FAKE_CLIENT, app_code="selftest",
                              webhook_url=app_url + "/api/dingauth/webhook", ca=None, timeout=5, wait=0,
                              poll_interval=1, require_delivered=False, skip_webhook=False)
    for k, v in overrides.items():
        setattr(args, k, v)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = Checker(args, {"client_secret": FAKE_CLIENT_SECRET, "webhook_secret": FAKE_WEBHOOK_SECRET}).run()
    return code, out.getvalue()


class SelfTest(unittest.TestCase):
    # Known-answer vector, computed independently with: printf '%s' '<ts>.<body>' | openssl dgst -sha256 -hmac '<secret>'
    KAT_SECRET = "kat-secret-not-real"
    KAT_TS = "1700000000"
    KAT_BODY = b'{"eventId":"00000000-0000-4000-8000-000000000000","cursor":"123"}'
    KAT_SIG = "620e27c1bcfebb418ac98b190fbba96b7a8b3a7f0ec150cd572879c85b0fda49"

    def test_known_answer_vector(self):
        self.assertEqual(sign(self.KAT_SECRET, self.KAT_TS, self.KAT_BODY), self.KAT_SIG)

    def test_signature_binds_body_timestamp_and_secret(self):
        base = sign("s", 1, b"{}")
        self.assertNotEqual(base, sign("s", 2, b"{}"))
        self.assertNotEqual(base, sign("t", 1, b"{}"))
        self.assertNotEqual(base, sign("s", 1, b"{} "))  # raw bytes, whitespace matters
        self.assertEqual(len(base), 64)

    def test_headers(self):
        h = notification_headers("c", "s", b"{}", 5)
        self.assertEqual(h["X-DingAuth-Timestamp"], "5")
        self.assertEqual(h["X-DingAuth-Signature"], sign("s", 5, b"{}"))
        self.assertEqual(h["X-DingAuth-Client"], "c")

    def test_reference_verifier(self):
        now = 1_700_000_000
        body = b'{"cursor":"1"}'
        ok = notification_headers("c", "s", body, now)
        self.assertTrue(reference_verify(body, ok, expected_client="c", secret="s", now=now))
        self.assertFalse(reference_verify(body, dict(ok, **{"X-DingAuth-Signature": "0" * 64}), expected_client="c", secret="s", now=now))
        self.assertFalse(reference_verify(body, ok, expected_client="other", secret="s", now=now))
        self.assertFalse(reference_verify(b'{"cursor":"2"}', ok, expected_client="c", secret="s", now=now))
        self.assertTrue(reference_verify(body, ok, expected_client="c", secret="s", now=now + 300))
        self.assertFalse(reference_verify(body, ok, expected_client="c", secret="s", now=now + 301))
        self.assertFalse(reference_verify(body, ok, expected_client="c", secret="s", now=now - 301))
        self.assertFalse(reference_verify(body, {}, expected_client="c", secret="s", now=now))

    def test_unwrap_accepts_both_forms(self):
        self.assertEqual(unwrap({"appCode": "a"}), {"appCode": "a"})
        self.assertEqual(unwrap({"status": "success", "code": 200, "data": {"appCode": "a"}}), {"appCode": "a"})

    def test_evaluate_status(self):
        levels = lambda s, **kw: {n: l for l, n, _ in evaluate_status(s, app_code="selftest", kit_version="1.1.0", **kw)}
        healthy = levels(HEALTHY_STATUS)
        self.assertNotIn("FAIL", healthy.values())
        pending = json.loads(json.dumps(HEALTHY_STATUS)); pending["webhook"]["lastDeliveredAt"] = None
        self.assertEqual(levels(pending)["webhook delivered at least once"], "WARN")
        self.assertEqual(levels(pending, require_delivered=True)["webhook delivered at least once"], "FAIL")
        broken = json.loads(json.dumps(HEALTHY_STATUS)); broken["webhook"]["lastError"] = "HTTP 401"
        broken["connector"].update(configured=True, codeMatches=False, status="UNREACHABLE")
        result = levels(broken)
        self.assertEqual(result["webhook has no delivery error"], "FAIL")
        self.assertEqual(result["connector manifest code matches appCode"], "FAIL")
        self.assertEqual(result["connector probe is healthy"], "FAIL")
        missing = {"appCode": "other", "webhook": {"configured": False}, "connector": {"configured": False}, "directory": {}}
        self.assertEqual(sum(1 for v in levels(missing).values() if v == "FAIL"), 3)

    def test_redact(self):
        self.assertEqual(redact("a secret-value b", ["secret-value"]), "a *** b")

    def test_end_to_end_good_app(self):
        issuer, app = _fake_issuer(HEALTHY_STATUS, wrap=False), _fake_app("good")
        try:
            code, out = _run_check(app.url, issuer.url)
        finally:
            issuer.close(); app.close()
        self.assertEqual(code, 0, out)
        self.assertIn("PASS webhook: bad signature -> 401", out)
        for secret in (FAKE_CLIENT_SECRET, FAKE_WEBHOOK_SECRET, FAKE_TOKEN):
            self.assertNotIn(secret, out)

    def test_end_to_end_wrapped_status(self):
        issuer, app = _fake_issuer(HEALTHY_STATUS, wrap=True), _fake_app("good")
        try:
            code, out = _run_check(app.url, issuer.url)
        finally:
            issuer.close(); app.close()
        self.assertEqual(code, 0, out)

    def test_end_to_end_app_that_never_verifies_fails(self):
        issuer, app = _fake_issuer(HEALTHY_STATUS, wrap=False), _fake_app("accept-all")
        try:
            code, out = _run_check(app.url, issuer.url)
        finally:
            issuer.close(); app.close()
        self.assertEqual(code, 1)
        for name in ("bad signature", "wrong client id", "stale timestamp", "missing signature headers"):
            self.assertRegex(out, rf"FAIL webhook: .*{name}")

    def test_end_to_end_app_that_ignores_timestamp_fails(self):
        issuer, app = _fake_issuer(HEALTHY_STATUS, wrap=False), _fake_app("ignore-time")
        try:
            code, out = _run_check(app.url, issuer.url)
        finally:
            issuer.close(); app.close()
        self.assertEqual(code, 1)
        self.assertIn("FAIL webhook: stale timestamp", out)
        self.assertIn("FAIL webhook: future timestamp", out)
        self.assertNotIn("FAIL webhook: bad signature", out)

    def test_end_to_end_wrong_client_secret_and_unhealthy_status(self):
        issuer, app = _fake_issuer(HEALTHY_STATUS, wrap=False), _fake_app("good")
        try:
            args = argparse.Namespace(issuer=issuer.url, client_id=FAKE_CLIENT, app_code="selftest",
                                      webhook_url=app.url + "/x", ca=None, timeout=5, wait=0, poll_interval=1,
                                      require_delivered=False, skip_webhook=False)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = Checker(args, {"client_secret": "wrong-secret-xyz", "webhook_secret": FAKE_WEBHOOK_SECRET}).run()
            self.assertEqual(code, 1)
            self.assertIn("FAIL directory token", out.getvalue())
            self.assertNotIn("wrong-secret-xyz", out.getvalue())
        finally:
            issuer.close(); app.close()
        sick = json.loads(json.dumps(HEALTHY_STATUS)); sick["webhook"]["lastError"] = "connection refused"
        issuer, app = _fake_issuer(sick, wrap=False), _fake_app("good")
        try:
            code, out = _run_check(app.url, issuer.url)
        finally:
            issuer.close(); app.close()
        self.assertEqual(code, 1)
        self.assertIn("FAIL webhook has no delivery error", out)

    def test_wait_polls_then_gives_up_with_failure(self):
        sick = json.loads(json.dumps(HEALTHY_STATUS)); sick["connector"]["codeMatches"] = False
        issuer, app = _fake_issuer(sick, wrap=False), _fake_app("good")
        try:
            code, out = _run_check(app.url, issuer.url, wait=2, poll_interval=1, skip_webhook=True)
        finally:
            issuer.close(); app.close()
        self.assertEqual(code, 1)
        self.assertIn("status not healthy yet", out)
        self.assertIn("FAIL connector manifest code matches appCode", out)

    def test_plain_http_to_non_loopback_is_refused(self):
        issuer = _fake_issuer(HEALTHY_STATUS, wrap=False)
        try:
            code, out = _run_check("http://app.example.invalid", issuer.url,
                                   webhook_url="http://app.example.invalid/api/dingauth/webhook")
        finally:
            issuer.close()
        self.assertEqual(code, 1)
        self.assertIn("FAIL webhook URL uses HTTPS", out)


def selftest() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SelfTest)
    result = unittest.TextTestRunner(verbosity=1, stream=sys.stdout).run(suite)
    print("selftest PASS" if result.wasSuccessful() else "selftest FAIL")
    return 0 if result.wasSuccessful() else 1


# ---------------------------------------------------------------- CLI

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("selftest", help="verify this tool against local fakes (no external access)")
    c = sub.add_parser("check")
    c.add_argument("--issuer", default=os.environ.get("DINGAUTH_ISSUER"))
    c.add_argument("--client-id", default=os.environ.get("DINGAUTH_DIRECTORY_CLIENT_ID"))
    c.add_argument("--app-code", default=os.environ.get("DINGAUTH_APP_CODE"), help="expected appCode in the status")
    c.add_argument("--webhook-url", default=os.environ.get("DINGAUTH_WEBHOOK_URL"), help="the app's webhook URL")
    c.add_argument("--skip-webhook", action="store_true", help="only token and status (app not reachable from here)")
    c.add_argument("--wait", type=int, default=0, metavar="SECONDS",
                   help="poll the status up to this long until nothing fails (e.g. after a deploy)")
    c.add_argument("--poll-interval", type=int, default=10)
    c.add_argument("--require-delivered", action="store_true",
                   help="treat 'no delivery recorded yet' as a failure instead of a warning")
    c.add_argument("--ca", help="CA bundle for HTTPS verification (never disable verification)")
    c.add_argument("--timeout", type=float, default=5)
    args = parser.parse_args()
    if args.command == "selftest":
        return selftest()
    secrets = {"client_secret": os.environ.get("DINGAUTH_DIRECTORY_CLIENT_SECRET", ""),
               "webhook_secret": os.environ.get("DINGAUTH_DIRECTORY_WEBHOOK_SECRET", "")}
    missing = [name for name, value in [("DINGAUTH_ISSUER / --issuer", args.issuer),
                                         ("DINGAUTH_DIRECTORY_CLIENT_ID / --client-id", args.client_id),
                                         ("DINGAUTH_DIRECTORY_CLIENT_SECRET", secrets["client_secret"])] if not value]
    if not args.skip_webhook:
        if not args.webhook_url:
            missing.append("DINGAUTH_WEBHOOK_URL / --webhook-url (or --skip-webhook)")
        if not secrets["webhook_secret"]:
            missing.append("DINGAUTH_DIRECTORY_WEBHOOK_SECRET")
    if missing:
        print("missing configuration: " + ", ".join(missing), file=sys.stderr)
        return 2
    if urlsplit(args.issuer).scheme != "https" and urlsplit(args.issuer).hostname not in ("127.0.0.1", "localhost"):
        print("issuer must use https://", file=sys.stderr)
        return 2
    return Checker(args, secrets).run()


if __name__ == "__main__":
    sys.exit(main())
