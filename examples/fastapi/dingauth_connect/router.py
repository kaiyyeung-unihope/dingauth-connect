"""Role connector HTTP layer (docs/05-role-connector.md).

The application supplies a ConnectorStore that reuses its own role services, business rules and audit.
This module only handles HTTP, token checks and request validation.
"""
from __future__ import annotations

from typing import Any, Literal, Protocol
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError

from .errors import ConnectorError
from .token import ManagementPrincipal, ManagementTokenVerifier

KIT_VERSION = "1.1.0"


class EmployeeSubject(BaseModel):
    type: Literal["EMPLOYEE"]
    dingUserId: str = Field(min_length=1)
    dingUnionId: str = Field(min_length=1)
    centerEmployeeId: str | None = None


class DepartmentSubject(BaseModel):
    type: Literal["DEPARTMENT"]
    centerDepartmentId: str = Field(min_length=1)
    includeChildren: bool = False


class ChangeRequest(BaseModel):
    role: str = Field(min_length=1)
    subject: EmployeeSubject | DepartmentSubject = Field(discriminator="type")
    reason: str = Field(min_length=1, max_length=200)
    expectedVersion: str | None = None


class ConnectorStore(Protocol):
    """Implement with the application's existing services. Every method raises ConnectorError on rejection."""

    def manifest(self) -> dict[str, Any]: ...  # without protocolVersion/kitVersion
    def roles(self) -> list[dict[str, Any]]: ...
    def assignments(self, role: str, cursor: str | None, limit: int) -> dict[str, Any]: ...
    # grant/revoke: same transaction for change + audit (actor = principal.audit_actor); idempotent;
    # VERSION_CONFLICT only when the target state is not already reached. Returns {"changed", "version"}.
    def grant(self, change: ChangeRequest, principal: ManagementPrincipal, request_id: UUID) -> dict[str, Any]: ...
    def revoke(self, change: ChangeRequest, principal: ManagementPrincipal, request_id: UUID) -> dict[str, Any]: ...
    def effective(self, ding_user_id: str, ding_union_id: str) -> dict[str, Any]: ...


def error_response(error: ConnectorError) -> JSONResponse:
    return JSONResponse({"error": {"code": error.code, "message": error.message}}, status_code=error.status)


def build_router(store: ConnectorStore, verifier: ManagementTokenVerifier) -> APIRouter:
    """Mount with app.include_router(router, prefix="/api/dingauth/connector/v1").
    Also register: app.add_exception_handler(ConnectorError, lambda _r, e: error_response(e))."""
    router = APIRouter()

    def principal(authorization: str | None, scope: str) -> ManagementPrincipal:
        return verifier.verify(authorization, scope)

    def request_id(value: str | None) -> UUID:
        try:
            return UUID(value or "")
        except ValueError as error:
            raise ConnectorError(400, "INVALID_REQUEST", "缺少有效的请求 ID") from error

    @router.get("/manifest")
    def manifest(authorization: str | None = Header(None), x_dingauth_request_id: str | None = Header(None)):
        principal(authorization, "connector.read")
        request_id(x_dingauth_request_id)
        return {"protocolVersion": "1", "kitVersion": KIT_VERSION, **store.manifest()}

    @router.get("/roles")
    def roles(authorization: str | None = Header(None), x_dingauth_request_id: str | None = Header(None)):
        principal(authorization, "connector.read")
        request_id(x_dingauth_request_id)
        return {"items": store.roles()}

    @router.get("/assignments")
    def assignments(role: str = Query(min_length=1), cursor: str | None = None, limit: int = Query(100, ge=1, le=200),
                    authorization: str | None = Header(None), x_dingauth_request_id: str | None = Header(None)):
        principal(authorization, "connector.read")
        request_id(x_dingauth_request_id)
        return store.assignments(role, cursor, limit)

    async def change(request: Request, authorization: str | None, rid: str | None) -> tuple[ChangeRequest, ManagementPrincipal, UUID]:
        who = principal(authorization, "connector.write")
        parsed_id = request_id(rid)
        try:
            body = ChangeRequest.model_validate(await request.json())
        except (ValidationError, ValueError) as error:
            raise ConnectorError(400, "INVALID_REQUEST", "请求内容格式不正确") from error
        return body, who, parsed_id

    @router.post("/assignments/grant")
    async def grant(request: Request, authorization: str | None = Header(None), x_dingauth_request_id: str | None = Header(None)):
        body, who, rid = await change(request, authorization, x_dingauth_request_id)
        return store.grant(body, who, rid)

    @router.post("/assignments/revoke")
    async def revoke(request: Request, authorization: str | None = Header(None), x_dingauth_request_id: str | None = Header(None)):
        body, who, rid = await change(request, authorization, x_dingauth_request_id)
        return store.revoke(body, who, rid)

    @router.get("/subjects/effective")
    def effective(dingUserId: str = Query(min_length=1), dingUnionId: str = Query(min_length=1),
                  authorization: str | None = Header(None), x_dingauth_request_id: str | None = Header(None)):
        principal(authorization, "connector.read")
        request_id(x_dingauth_request_id)
        return store.effective(dingUserId, dingUnionId)

    return router
