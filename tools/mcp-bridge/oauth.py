"""OAuth for one pre-registered client and one MCP resource."""

import base64
import binascii
from collections import deque
from contextlib import closing
import hashlib
import hmac
from html import escape
import json
import logging
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qsl, unquote_plus, urlencode

from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

PROTECTED_METADATA = "/.well-known/oauth-protected-resource"
AUTH_METADATA = "/.well-known/oauth-authorization-server"
SCOPES = ["mcp", "offline_access"]
COOKIE = "mcp_approval"
PRIVATE = {"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "no-referrer"}
FORM_HEADERS = {
    **PRIVATE,
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
}
VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")
CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
HANDLE = re.compile(r"[A-Za-z0-9_-]{43}")
log = logging.getLogger(__name__)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def equal(left, right):
    return secrets.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def pkce_challenge(verifier):
    hashed = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(hashed).rstrip(b"=").decode("ascii")


def oauth_error(error, status=400, headers=None, description=None):
    payload = {"error": error}
    if description:
        payload["error_description"] = description
    return JSONResponse(payload, status, headers={**PRIVATE, **(headers or {})})


async def form_values(request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != (
        "application/x-www-form-urlencoded"
    ):
        raise ValueError("Expected a URL-encoded form")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 16384:
            raise ValueError("Form too large")
    pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True, max_num_fields=32)
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate form parameter")
    return dict(pairs)


class GrantStore:
    def __init__(self, path, namespace):
        self.path = path
        self.namespace = namespace
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS oauth_grants (
                namespace TEXT NOT NULL,
                kind TEXT NOT NULL,
                digest TEXT NOT NULL,
                expires INTEGER NOT NULL,
                data TEXT NOT NULL,
                PRIMARY KEY (namespace, kind, digest)
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS oauth_expiry ON oauth_grants (expires)")

    def connect(self):
        return sqlite3.connect(self.path)

    def put(self, db, kind, value, ttl, data):
        db.execute(
            "INSERT INTO oauth_grants VALUES (?, ?, ?, ?, ?)",
            (self.namespace, kind, digest(value), int(time.time()) + ttl, json.dumps(data)),
        )

    def read(self, db, kind, value):
        if not HANDLE.fullmatch(value):
            return None
        row = db.execute(
            "SELECT data FROM oauth_grants WHERE namespace = ? AND kind = ? AND digest = ? AND expires > ?",
            (self.namespace, kind, digest(value), int(time.time())),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def consume(self, db, kind, value):
        db.execute(
            "DELETE FROM oauth_grants WHERE namespace = ? AND kind = ? AND digest = ?",
            (self.namespace, kind, digest(value)),
        )

    def prune(self, db):
        db.execute("DELETE FROM oauth_grants WHERE expires <= ?", (int(time.time()),))


class OAuth:
    def __init__(self, base_url, client_id, client_secret, password, redirect_uri, path, access_ttl, refresh_ttl):
        self.base_url = base_url
        self.resource = base_url + "/mcp"
        self.client_id = client_id
        self.client_secret = client_secret
        self.password = password
        self.approval_key = hmac.digest(client_secret.encode(), b"mcp-approval:" + password.encode(), "sha256")
        self.redirect_uri = redirect_uri
        self.access_ttl = access_ttl
        self.refresh_ttl = refresh_ttl
        self.failed_approvals = deque()
        namespace = digest(json.dumps([self.resource, client_id, client_secret]))
        self.store = GrantStore(path, namespace)

    async def authorization_metadata(self, request):
        return JSONResponse({
            "issuer": self.base_url,
            "authorization_endpoint": self.base_url + "/authorize",
            "token_endpoint": self.base_url + "/token",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
            "scopes_supported": SCOPES,
        })

    async def resource_metadata(self, request):
        return JSONResponse({
            "resource": self.resource,
            "authorization_servers": [self.base_url],
            "bearer_methods_supported": ["header"],
            "scopes_supported": SCOPES,
        })

    def allows_resource(self, params):
        return params.get("resource", self.resource) == self.resource

    def callback_url(self, state, **params):
        if state is not None:
            params["state"] = state
        separator = "&" if "?" in self.redirect_uri else "?"
        return self.redirect_uri + separator + urlencode(params)

    def redirect(self, state, **params):
        return RedirectResponse(self.callback_url(state, **params), 303, headers=PRIVATE)

    def approval_page(self, ticket, error="", status=200):
        return HTMLResponse(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>授权 Companion MCP</title><h1>授权 Companion MCP</h1>'
            f'<p>向 {escape(self.client_id)} 授予调用本机 Companion 工具的权限。</p>'
            + (f'<p role="alert">{escape(error)}</p>' if error else "")
            + '<form method="post" action="/authorize">'
            f'<input type="hidden" name="ticket" value="{ticket}">'
            '<label>确认密码 <input type="password" name="password" required></label> '
            '<button type="submit">授权</button></form></html>',
            status,
            headers=FORM_HEADERS,
        )

    async def authorize(self, request):
        if request.method == "POST":
            return await self.approve(request)

        params = request.query_params
        if len(params.multi_items()) != len(params) or len(request.scope["query_string"]) > 16384:
            log.warning("OAuth authorization request has duplicate parameters or is too large")
            return oauth_error("invalid_request", description="Invalid authorization request parameters")
        if params.get("client_id") != self.client_id:
            log.warning("OAuth authorization request Client ID did not match")
            return oauth_error("invalid_request", description="Client ID did not match")
        if params.get("redirect_uri") != self.redirect_uri:
            log.warning("OAuth authorization request redirect URI did not match")
            return oauth_error("invalid_request", description="Redirect URI did not match")
        state = params.get("state")
        if params.get("response_type") != "code":
            return self.redirect(state, error="unsupported_response_type")
        if not self.allows_resource(params):
            return self.redirect(state, error="invalid_target")
        if params.get("code_challenge_method") != "S256" or not CHALLENGE.fullmatch(
            params.get("code_challenge", "")
        ):
            return self.redirect(state, error="invalid_request", error_description="S256 PKCE required")
        scope = sorted(set(params.get("scope", "mcp").split()) | {"mcp"})
        if set(scope) - set(SCOPES):
            return self.redirect(state, error="invalid_scope")

        browser = request.cookies.get(COOKIE, "")
        if not HANDLE.fullmatch(browser):
            browser = secrets.token_urlsafe(32)
        ticket = secrets.token_urlsafe(32)
        with closing(self.store.connect()) as db, db:
            self.store.prune(db)
            self.store.put(db, "approval", ticket, 600, {
                "browser": digest(browser),
                "challenge": params["code_challenge"],
                "state": state,
                "scope": " ".join(scope),
            })
        response = self.approval_page(ticket)
        response.set_cookie(
            COOKIE, browser, max_age=600, path="/authorize", httponly=True,
            secure=self.base_url.startswith("https://"), samesite="lax",
        )
        return response

    async def approve(self, request):
        try:
            form = await form_values(request)
        except ValueError:
            log.warning("OAuth password confirmation form could not be parsed")
            return oauth_error("invalid_request", description="Invalid password confirmation form")
        ticket = form.get("ticket", "")
        browser = request.cookies.get(COOKIE, "")
        with closing(self.store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            data = self.store.read(db, "approval", ticket)
            approved = data is None
            if approved:
                data = self.store.read(db, "approved", ticket)
            if not data:
                log.warning("OAuth password confirmation ticket is missing or expired")
                return oauth_error("invalid_request", description="This authorization form expired. Start again from Gemini.")
            if not equal(digest(browser), data["browser"]):
                log.warning("OAuth password confirmation browser cookie is missing or different")
                return oauth_error("invalid_request", description="This authorization form belongs to a different browser session.")
            now = time.monotonic()
            while self.failed_approvals and self.failed_approvals[0] <= now - 60:
                self.failed_approvals.popleft()
            if len(self.failed_approvals) >= 8:
                response = self.approval_page(ticket, "尝试次数过多，请稍后重试。", 429)
                response.headers["Retry-After"] = "60"
                return response
            if not equal(form.get("password", ""), self.password):
                self.failed_approvals.append(now)
                return self.approval_page(ticket, "密码错误。", 403)
            signed = hmac.digest(self.approval_key, ticket.encode("ascii"), "sha256")
            code = base64.urlsafe_b64encode(signed).rstrip(b"=").decode("ascii")
            if approved:
                if not self.store.read(db, "code", code):
                    return HTMLResponse(
                        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                        '<title>授权已提交</title><p>此授权已提交。请回到 Gemini 查看连接状态。</p></html>',
                        headers=FORM_HEADERS,
                    )
            else:
                self.store.consume(db, "approval", ticket)
                self.store.put(db, "approved", ticket, 120, data)
                self.store.put(db, "code", code, 120, {
                    "challenge": data["challenge"], "scope": data["scope"], "redirect_uri": self.redirect_uri,
                })
        log.info("OAuth password approval %s", "resubmitted" if approved else "completed")
        callback = escape(self.callback_url(data["state"], code=code), quote=True)
        # Some browsers apply the password form's CSP to a redirect chain.
        # Finish the form navigation first, then navigate to the OAuth client.
        return HTMLResponse(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="referrer" content="no-referrer">'
            f'<meta http-equiv="refresh" content="0; url={callback}">'
            '<title>正在返回 Gemini</title><p>授权已确认，正在返回 Gemini。</p>'
            f'<p><a href="{callback}" rel="noreferrer">继续返回 Gemini</a></p></html>',
            headers={**FORM_HEADERS, "Referrer-Policy": "no-referrer"},
        )

    def authenticate(self, request, form):
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme:
            if scheme.lower() != "basic" or "client_secret" in form:
                return False
            try:
                id_encoded, separator, secret_encoded = base64.b64decode(value, validate=True).decode().partition(":")
                client_id = unquote_plus(id_encoded)
                client_secret = unquote_plus(secret_encoded)
                if not separator or form.get("client_id", client_id) != client_id:
                    return False
            except (UnicodeError, binascii.Error):
                return False
        else:
            client_id = form.get("client_id", "")
            client_secret = form.get("client_secret", "")
        return equal(client_id, self.client_id) and equal(client_secret, self.client_secret)

    async def token(self, request):
        try:
            form = await form_values(request)
        except ValueError:
            log.warning("OAuth token request form could not be parsed")
            return oauth_error("invalid_request", description="Invalid token request form")
        if not self.authenticate(request, form):
            log.warning("OAuth token endpoint rejected client authentication")
            return oauth_error("invalid_client", 401, {"WWW-Authenticate": 'Basic realm="mcp-token"'})
        if not self.allows_resource(form):
            return oauth_error("invalid_target")

        grant = form.get("grant_type")
        if grant == "authorization_code":
            kind, value = "code", form.get("code", "")
            verifier = form.get("code_verifier", "")
            if not value or not VERIFIER.fullmatch(verifier):
                return oauth_error("invalid_grant")
        elif grant == "refresh_token":
            kind, value = "refresh", form.get("refresh_token", "")
        else:
            return oauth_error("unsupported_grant_type")

        with closing(self.store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            data = self.store.read(db, kind, value)
            if not data:
                log.warning("OAuth token endpoint received an unknown or expired %s grant", kind)
                return oauth_error("invalid_grant")
            if kind == "code" and (
                form.get("redirect_uri") != self.redirect_uri
                or data["redirect_uri"] != self.redirect_uri
                or not equal(pkce_challenge(verifier), data["challenge"])
            ):
                log.warning("OAuth token endpoint rejected the redirect URI or PKCE verifier")
                return oauth_error("invalid_grant")
            requested_scope = set(form.get("scope", data["scope"]).split())
            if not requested_scope or not requested_scope.issubset(data["scope"].split()) or "mcp" not in requested_scope:
                return oauth_error("invalid_scope")
            scope = " ".join(sorted(requested_scope))
            access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self.store.consume(db, kind, value)
            self.store.prune(db)
            self.store.put(db, "access", access, self.access_ttl, {"scope": scope})
            self.store.put(db, "refresh", refresh, self.refresh_ttl, {"scope": scope})

        log.info("OAuth token exchange completed for %s grant", kind)
        return JSONResponse({
            "access_token": access,
            "refresh_token": refresh,
            "token_type": "Bearer",
            "expires_in": self.access_ttl,
            "scope": scope,
        }, headers=PRIVATE)

    def require_bearer(self, request):
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and value:
            with closing(self.store.connect()) as db:
                if self.store.read(db, "access", value):
                    return None
        metadata = self.base_url + PROTECTED_METADATA + "/mcp"
        challenge = f'Bearer resource_metadata="{metadata}", scope="mcp"'
        if scheme:
            challenge += ', error="invalid_token"'
        return oauth_error("invalid_token", 401, {"WWW-Authenticate": challenge})
