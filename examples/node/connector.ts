// DingAuth role connector skeleton for Node (Express + jose). Semantics: docs/05-role-connector.md.
// The app implements ConnectorStore with its own role services, business rules and audit (one transaction).
import { createHmac, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';
import express, { type NextFunction, type Request, type Response, type Router } from 'express';
import { createLocalJWKSet, createRemoteJWKSet, jwtVerify, type JWTVerifyGetKey } from 'jose';

export const KIT_VERSION = '1.1.0';

export class ConnectorError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) { super(message); }
}

export type EmployeeSubject = { type: 'EMPLOYEE'; dingUserId: string; dingUnionId: string; centerEmployeeId?: string };
export type DepartmentSubject = { type: 'DEPARTMENT'; centerDepartmentId: string; includeChildren?: boolean };
export type ChangeRequest = { role: string; subject: EmployeeSubject | DepartmentSubject; reason: string; expectedVersion?: string };
export type Principal = { admin: string; auditActor: string; scopes: Set<string>; tokenId: string };
export type ChangeResult = { changed: boolean; version: string };

export interface ConnectorStore {
  manifest(): Promise<Record<string, unknown>>; // without protocolVersion / kitVersion
  roles(): Promise<unknown[]>;
  assignments(role: string, cursor: string | undefined, limit: number): Promise<unknown>;
  grant(change: ChangeRequest, who: Principal, requestId: string): Promise<ChangeResult>;
  revoke(change: ChangeRequest, who: Principal, requestId: string): Promise<ChangeResult>;
  effective(dingUserId: string, dingUnionId: string): Promise<unknown>;
}

export type ConnectorSettings = { issuer: string; appCode: string; audience: string; jwksFile?: string; production: boolean };

export function managementTokenVerifier(settings: ConnectorSettings) {
  if (settings.jwksFile && settings.production) throw new Error('DINGAUTH_CONNECTOR_JWKS_FILE is not allowed in production');
  const keys: JWTVerifyGetKey = settings.jwksFile
    ? createLocalJWKSet(JSON.parse(readFileSync(settings.jwksFile, 'utf8')))
    : createRemoteJWKSet(new URL(`${settings.issuer.replace(/\/$/, '')}/oauth2/jwks`));
  return async (authorization: string | undefined, scope: string): Promise<Principal> => {
    if (!authorization?.startsWith('Bearer ')) throw new ConnectorError(401, 'INVALID_TOKEN', '缺少管理令牌');
    let payload;
    try {
      ({ payload } = await jwtVerify(authorization.slice(7), keys, {
        issuer: settings.issuer, audience: settings.audience, algorithms: ['RS256'], typ: 'dingauth-mgmt+jwt',
        requiredClaims: ['iss', 'aud', 'sub', 'exp', 'iat', 'jti', 'scope', 'app'], clockTolerance: 30,
      }));
    } catch {
      throw new ConnectorError(401, 'INVALID_TOKEN', '管理令牌无效');
    }
    const sub = String(payload.sub);
    if (payload.app !== settings.appCode || payload.exp! - payload.iat! > 60 || !sub.startsWith('admin:')) {
      throw new ConnectorError(401, 'INVALID_TOKEN', '管理令牌无效');
    }
    const scopes = new Set(String(payload.scope).split(' '));
    if (!scopes.has(scope)) throw new ConnectorError(403, 'INSUFFICIENT_SCOPE', '管理令牌权限不足');
    const admin = sub.slice('admin:'.length);
    return { admin, auditActor: `dingauth:${admin}`, scopes, tokenId: String(payload.jti) };
  };
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function parseChange(body: any): ChangeRequest {
  const s = body?.subject;
  const employee = s?.type === 'EMPLOYEE' && typeof s.dingUserId === 'string' && s.dingUserId && typeof s.dingUnionId === 'string' && s.dingUnionId;
  const department = s?.type === 'DEPARTMENT' && typeof s.centerDepartmentId === 'string' && s.centerDepartmentId
    && (s.includeChildren === undefined || typeof s.includeChildren === 'boolean');
  const reason = typeof body?.reason === 'string' && body.reason.length >= 1 && body.reason.length <= 200;
  const version = body?.expectedVersion === undefined || typeof body.expectedVersion === 'string';
  if (typeof body?.role !== 'string' || !body.role || !(employee || department) || !reason || !version) {
    throw new ConnectorError(400, 'INVALID_REQUEST', '请求内容格式不正确');
  }
  return body as ChangeRequest;
}

/** Mount with app.use('/api/dingauth/connector/v1', connectorRouter(store, verify)). */
export function connectorRouter(store: ConnectorStore, verify: ReturnType<typeof managementTokenVerifier>): Router {
  const router = express.Router();
  router.use(express.json({ limit: '16kb' }));
  const handle = (scope: string, fn: (req: Request, who: Principal, requestId: string) => Promise<unknown>) =>
    async (req: Request, res: Response, next: NextFunction) => {
      try {
        const who = await verify(req.header('authorization'), scope);
        const requestId = req.header('x-dingauth-request-id') ?? '';
        if (!UUID.test(requestId)) throw new ConnectorError(400, 'INVALID_REQUEST', '缺少有效的请求 ID');
        res.json(await fn(req, who, requestId));
      } catch (error) { next(error); }
    };
  router.get('/manifest', handle('connector.read', async () => ({ protocolVersion: '1', kitVersion: KIT_VERSION, ...(await store.manifest()) })));
  router.get('/roles', handle('connector.read', async () => ({ items: await store.roles() })));
  router.get('/assignments', handle('connector.read', async (req) => {
    const role = String(req.query.role ?? '');
    const limit = Number(req.query.limit ?? 100);
    if (!role || !Number.isInteger(limit) || limit < 1 || limit > 200) throw new ConnectorError(400, 'INVALID_REQUEST', '参数无效');
    return store.assignments(role, req.query.cursor ? String(req.query.cursor) : undefined, limit);
  }));
  router.post('/assignments/grant', handle('connector.write', (req, who, id) => store.grant(parseChange(req.body), who, id)));
  router.post('/assignments/revoke', handle('connector.write', (req, who, id) => store.revoke(parseChange(req.body), who, id)));
  router.get('/subjects/effective', handle('connector.read', async (req) => {
    const { dingUserId, dingUnionId } = req.query;
    if (typeof dingUserId !== 'string' || !dingUserId || typeof dingUnionId !== 'string' || !dingUnionId) {
      throw new ConnectorError(400, 'INVALID_REQUEST', '参数无效');
    }
    return store.effective(dingUserId, dingUnionId);
  }));
  router.use((error: unknown, _req: Request, res: Response, _next: NextFunction) => {
    if (error instanceof ConnectorError) {
      res.status(error.status).json({ error: { code: error.code, message: error.message } });
    } else if ((error as { type?: string })?.type === 'entity.parse.failed') {
      res.status(400).json({ error: { code: 'INVALID_REQUEST', message: '请求内容格式不正确' } });
    } else {
      res.status(503).json({ error: { code: 'UNAVAILABLE', message: '应用暂时不可用，请稍后重试' } });
    }
  });
  return router;
}

/** Directory webhook check. Pass the RAW body (e.g. express.raw({ type: 'application/json' })). */
export function verifyDirectoryNotification(body: Buffer, headers: { timestamp: string; signature: string; client: string },
  expectedClient: string, secret: string, nowSeconds = Date.now() / 1000): boolean {
  if (!secret || headers.client !== expectedClient || !/^\d+$/.test(headers.timestamp)) return false;
  if (Math.abs(nowSeconds - Number(headers.timestamp)) > 300) return false;
  const expected = createHmac('sha256', secret).update(`${headers.timestamp}.`).update(body).digest();
  const given = Buffer.from(headers.signature.toLowerCase(), 'hex');
  return given.length === expected.length && timingSafeEqual(given, expected);
}
