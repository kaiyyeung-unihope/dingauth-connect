"""Runnable demo connector with an in-memory store. Shows the required semantics; NOT for production.

    DINGAUTH_ISSUER=https://auth.unihope.test DINGAUTH_APP_CODE=demo \
    DINGAUTH_CONNECTOR_AUDIENCE=urn:dingauth:app:demo DINGAUTH_CONNECTOR_JWKS_FILE=/path/jwks.json \
    uvicorn demo_app:app --app-dir examples/fastapi --port 9010
"""
from __future__ import annotations

import os
import threading
from uuid import UUID

from fastapi import FastAPI

from dingauth_connect import (ChangeRequest, ConnectorError, ConnectorSettings, ManagementPrincipal,
                              ManagementTokenVerifier, build_router, error_response)

ROLES = [
    {"code": "ADMIN", "name": "管理员", "description": "系统设置与角色管理", "privileged": True,
     "grantsAdmission": True, "grantable": {"employee": True, "department": True}},
    {"code": "EDITOR", "name": "编辑", "description": "维护业务数据", "privileged": False,
     "grantsAdmission": True, "grantable": {"employee": True, "department": True}},
    {"code": "MEMBER", "name": "成员", "description": "所有有效人员默认拥有", "privileged": False,
     "grantsAdmission": False, "grantable": {"employee": False, "department": False}},
]


class MemoryStore:
    """Stands in for the app's role service. A real app does each write + audit in one DB transaction."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.people = {  # dingUserId -> record
            "u-admin": {"unionId": "n-admin", "name": "管理员甲", "status": "ACTIVE", "departments": {"d-it"}},
            "u-alice": {"unionId": "n-alice", "name": "张三", "status": "ACTIVE", "departments": {"d-design"}},
            "u-bob": {"unionId": "n-bob", "name": "李四", "status": "ACTIVE", "departments": {"d-design-ui"}},
        }
        self.parents = {"d-it": None, "d-design": None, "d-design-ui": "d-design"}
        self.manual = {("ADMIN", "u-admin")}
        self.department_rules: dict[tuple[str, str], bool] = {("EDITOR", "d-design"): True}  # -> includeChildren
        self.versions = {r["code"]: 1 for r in ROLES}
        self.audit: list[dict] = []

    def manifest(self):
        return {"application": {"code": "demo", "name": "Demo"}, "admission": {"policy": "ASSIGNED"},
                "capabilities": {"departmentGrants": True, "directorySubscribed": True}}

    def roles(self):
        return ROLES

    def _role(self, code: str) -> dict:
        for role in ROLES:
            if role["code"] == code:
                return role
        raise ConnectorError(404, "UNKNOWN_ROLE", f"角色 {code} 不存在")

    def _person(self, user_id: str, union_id: str) -> dict:
        person = self.people.get(user_id)
        if person is None:
            if any(p["unionId"] == union_id for p in self.people.values()):
                raise ConnectorError(409, "IDENTITY_CONFLICT", "钉钉 userid 与 unionId 对应不同人员")
            raise ConnectorError(404, "UNKNOWN_SUBJECT", "应用尚未同步该员工")
        if person["unionId"] != union_id:
            raise ConnectorError(409, "IDENTITY_CONFLICT", "钉钉 userid 与 unionId 不一致")
        return person

    def _ancestors(self, department: str) -> set[str]:
        seen = set()
        while department and department not in seen:
            seen.add(department)
            department = self.parents.get(department)
        return seen

    def _sources(self, user_id: str, role: str) -> list[dict]:
        person = self.people[user_id]
        sources = []
        if role == "MEMBER" and person["status"] == "ACTIVE":
            sources.append({"source": "DEFAULT", "editable": False})
        if (role, user_id) in self.manual:
            sources.append({"source": "MANUAL", "editable": True})
        for (rule_role, dept), children in self.department_rules.items():
            if rule_role != role:
                continue
            covered = any(dept in (self._ancestors(d) if children else {d}) for d in person["departments"])
            if covered:
                sources.append({"source": "DEPARTMENT_RULE", "centerDepartmentId": dept, "editable": True})
        return sources

    def _subject(self, user_id: str) -> dict:
        p = self.people[user_id]
        return {"type": "EMPLOYEE", "dingUserId": user_id, "dingUnionId": p["unionId"], "name": p["name"],
                "localStatus": p["status"]}

    def assignments(self, role, cursor, limit):
        self._role(role)
        items = []
        for user_id in self.people:
            for source in self._sources(user_id, role):
                if source["source"] != "DEPARTMENT_RULE":
                    items.append({"subject": self._subject(user_id), **source})
        for (rule_role, dept), children in self.department_rules.items():
            if rule_role == role:
                items.append({"subject": {"type": "DEPARTMENT", "centerDepartmentId": dept, "includeChildren": children},
                              "source": "DEPARTMENT_RULE", "editable": True})
        start = int(cursor or 0)
        page = items[start:start + limit]
        return {"role": role, "version": str(self.versions[role]), "items": page,
                "nextCursor": str(start + limit) if start + limit < len(items) else None}

    def _key(self, change: ChangeRequest):
        role = self._role(change.role)
        if change.subject.type == "EMPLOYEE":
            if not role["grantable"]["employee"]:
                raise ConnectorError(422, "NOT_GRANTABLE", f"{role['name']}不能直接授予人员")
            self._person(change.subject.dingUserId, change.subject.dingUnionId)
            return ("manual", (change.role, change.subject.dingUserId))
        if not role["grantable"]["department"]:
            raise ConnectorError(422, "NOT_GRANTABLE", f"{role['name']}不能按部门授予")
        if change.subject.centerDepartmentId not in self.parents:
            raise ConnectorError(404, "UNKNOWN_SUBJECT", "应用尚未同步该部门")
        return ("department", (change.role, change.subject.centerDepartmentId))

    def _check_version(self, change: ChangeRequest):
        if change.expectedVersion is not None and change.expectedVersion != str(self.versions[change.role]):
            raise ConnectorError(409, "VERSION_CONFLICT", "授权已被其他人修改，请刷新后重试")

    def _commit(self, change, principal, request_id, action):
        self.versions[change.role] += 1
        self.audit.append({"actor": principal.audit_actor, "action": action, "role": change.role,
                           "subject": change.subject.model_dump(), "reason": change.reason, "requestId": str(request_id)})
        return {"changed": True, "version": str(self.versions[change.role])}

    def grant(self, change: ChangeRequest, principal: ManagementPrincipal, request_id: UUID):
        with self.lock:
            kind, key = self._key(change)
            if kind == "manual" and key in self.manual:
                return {"changed": False, "version": str(self.versions[change.role])}
            if kind == "department" and self.department_rules.get(key) == change.subject.includeChildren:
                return {"changed": False, "version": str(self.versions[change.role])}
            self._check_version(change)
            if kind == "manual":
                self.manual.add(key)
            else:
                self.department_rules[key] = change.subject.includeChildren
            return self._commit(change, principal, request_id, "GRANT")

    def revoke(self, change: ChangeRequest, principal: ManagementPrincipal, request_id: UUID):
        with self.lock:
            kind, key = self._key(change)
            present = key in self.manual if kind == "manual" else key in self.department_rules
            if not present:
                if kind == "manual" and self._sources(key[1], change.role):
                    raise ConnectorError(422, "SOURCE_NOT_EDITABLE", "该角色来自部门或默认规则，不能单独撤销")
                return {"changed": False, "version": str(self.versions[change.role])}
            self._check_version(change)
            if change.role == "ADMIN":
                remaining = [u for u in self.people if any(
                    s for s in self._sources(u, "ADMIN") if not (kind == "manual" and u == key[1] and s["source"] == "MANUAL"))]
                if kind == "department":
                    remaining = [u for u in remaining if any(
                        s.get("centerDepartmentId") != key[1] for s in self._sources(u, "ADMIN"))]
                if not remaining:
                    raise ConnectorError(422, "BUSINESS_RULE", "至少需要保留一名管理员")
            if kind == "manual":
                self.manual.discard(key)
            else:
                del self.department_rules[key]
            return self._commit(change, principal, request_id, "REVOKE")

    def effective(self, ding_user_id, ding_union_id):
        self._person(ding_user_id, ding_union_id)
        roles = [{"role": r["code"], "sources": s} for r in ROLES if (s := self._sources(ding_user_id, r["code"]))]
        admitted = self.people[ding_user_id]["status"] == "ACTIVE" and any(
            r["grantsAdmission"] for r in ROLES if any(x["role"] == r["code"] for x in roles))
        return {"subject": self._subject(ding_user_id), "admitted": admitted,
                "admissionReason": "拥有可准入角色" if admitted else "没有可准入角色", "roles": roles}


def create_app() -> FastAPI:
    settings = ConnectorSettings(issuer=os.environ["DINGAUTH_ISSUER"], app_code=os.environ["DINGAUTH_APP_CODE"],
                                 audience=os.environ["DINGAUTH_CONNECTOR_AUDIENCE"],
                                 jwks_file=os.environ.get("DINGAUTH_CONNECTOR_JWKS_FILE"))
    if settings.jwks_file and os.environ.get("APP_ENV") == "production":
        raise RuntimeError("DINGAUTH_CONNECTOR_JWKS_FILE is not allowed in production")
    application = FastAPI()
    application.state.store = MemoryStore()
    application.add_exception_handler(ConnectorError, lambda _request, error: error_response(error))
    application.include_router(build_router(application.state.store, ManagementTokenVerifier(settings)),
                               prefix="/api/dingauth/connector/v1")
    return application


app = create_app() if "DINGAUTH_ISSUER" in os.environ else None
