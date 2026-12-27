"""Администрация (UI0): роли и права, потребители (човек/услуга/продукт/гост), сесии,
одит (филтри + CSV), сигурност (политика на пароли, заключване), система (retention,
часова зона, стойности по подразбиране, версия, бекъп, лиценз).

Права: акаунти, роли и права — само администратор (accounts); сесии и одит са отделни екрани (sessions, audit);
системата и сигурността — admin. Кой може да пипа чужд акаунт: app/accounts.py. Одитът е в routes/admin_audit.py."""
from __future__ import annotations

import asyncio
import json
import re
import os
import pathlib
import secrets
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from typing import Literal

from pydantic import BaseModel, Field

from .. import security
from ..broker.adapter import BrokerUnavailable
from ..config import settings
from ..accounts import can_stop, outranks, password_refusal
from ..permissions import (ACTIONS, ADMIN_ONLY, BUILTIN, MODULE_NOTES, MODULES, cap, effective, levels, normalize_perms, perms_from_db,
                           within)
from ..prefs import LANGS, PALETTES, SYSTEM_DEFAULTS, sanitize_dash
from ..security import CurrentUser, audit, enforce_password_policy, hash_password_async, require_perm

router = APIRouter(prefix="/v1/admin", tags=["admin"])

view = require_perm("admin", "view")
configure = require_perm("admin", "configure")
adm = require_perm("admin", "admin")
acc = require_perm("accounts", "configure")
ses_view, ses_act = require_perm("sessions", "view"), require_perm("sessions", "operate")
ONLINE_S = 300          # „работи в момента“ = има заявка през последните 5 минути

KINDS = ("human", "service", "suite_product", "guest")

# ключ в settings.retention -> атрибут на Settings (по подразбиране). Огледало на
# main.RETENTION_TABLES + трите специални ключа (проверява се от unit тест).
RETENTION_KEYS: dict[str, str] = {
    "packets_raw_days": "retention_packets_raw",
    "events_days": "retention_events",
    "packet_obs_days": "retention_packet_obs",
    "packets_days": "retention_packets",
    "bridge_events_days": "retention_bridge_events",
    "bridge_counters_days": "retention_bridge_counters",
    "notification_log_days": "retention_notification_log",
    "gateway_channels_days": "retention_gateway_channels",
    "packet_heard_days": "retention_packet_heard",
    "gw_bridge_days": "retention_gw_bridge",
    "node_1h_days": "retention_node_1h",
    "net_1d_days": "retention_net_1d",
    "change_marks_days": "retention_change_marks",
    "data_gaps_days": "retention_data_gaps",
    "filter_counters_days": "retention_filter_counters",
    "automation_runs_days": "retention_automation_runs",
    "zone_counters_days": "retention_zone_counters",
    "center_events_days": "retention_center_events",
    "center_jobs_days": "retention_center_jobs",
    "node_attr_obs_days": "retention_node_attr_obs",
    "outbound_log_days": "retention_outbound_log",
    "net_anomalies_days": "retention_net_anomalies",
}


def _j(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def _uuid(v: str) -> str:
    try:
        return str(uuid.UUID(v))
    except ValueError:
        raise HTTPException(status_code=404, detail="not_found")


@router.get("/meta")
async def meta(user: CurrentUser = Depends(view)):
    return {"data": {"modules": list(MODULES), "actions": list(ACTIONS), "module_notes": MODULE_NOTES,
                     "kinds": list(KINDS), "palettes": list(PALETTES), "languages": list(LANGS)}}


# ------------------------------------------------------------------ роли

class RoleIn(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,31}$")
    name: str = Field(min_length=1, max_length=60)
    base: str = Field(default="viewer", pattern=r"^(viewer|operator|admin)$")
    perms: dict[str, list[str] | int] = Field(default_factory=dict)
    description: str = Field(default="", max_length=300)


class RolePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    base: str | None = Field(default=None, pattern=r"^(viewer|operator|admin)$")
    perms: dict[str, list[str] | int] | None = None
    description: str | None = Field(default=None, max_length=300)


def _role_row(r) -> dict:
    return {"id": r["id"], "name": r["name"], "builtin": r["builtin"], "base": r["base"],
            "perms": perms_from_db(r["perms"]), "description": r["description"],
            "users": r["users"] if "users" in r.keys() else 0}


@router.get("/roles")
async def list_roles(request: Request, user: CurrentUser = Depends(acc)):
    rows = await request.app.state.pool.fetch(
        "SELECT r.*, (SELECT count(*) FROM users u WHERE COALESCE(u.role_id,u.role) = r.id) AS users"
        " FROM roles r ORDER BY builtin DESC, id")
    return {"data": [_role_row(r) for r in rows]}


def _within_or_403(base: str, perms: dict, user: CurrentUser, what: str) -> None:
    """И базовото ниво, и самите права: иначе помощник с „настройка“ прави роля с пълни права и влиза с нея."""
    if security.ROLE_ORDER[base] > security.ROLE_ORDER[user.role] or not within(perms, user.perms):
        raise HTTPException(status_code=403, detail=f"forbidden: {what} над собствените права")


@router.post("/roles", status_code=201)
async def create_role(body: RoleIn, request: Request, user: CurrentUser = Depends(acc)):
    pool = request.app.state.pool
    if body.id in BUILTIN:
        raise HTTPException(status_code=409, detail="conflict: вградена роля")
    perms = cap(body.base, normalize_perms(body.perms))
    _within_or_403(body.base, perms, user, "роля")
    if await pool.fetchval("SELECT 1 FROM roles WHERE id = $1", body.id):
        raise HTTPException(status_code=409, detail="conflict: ролята съществува")
    await pool.execute(
        "INSERT INTO roles (id, name, builtin, base, perms, description) VALUES ($1,$2,false,$3,$4::jsonb,$5)",
        body.id, body.name, body.base, json.dumps(perms), body.description)
    await audit(pool, user, "role.create", "role", body.id, {"perms": perms, "base": body.base})
    return {"data": {"id": body.id, "perms": perms}}


@router.put("/roles/{role_id}")
async def update_role(role_id: str, body: RolePatch, request: Request,
                      user: CurrentUser = Depends(acc)):
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT * FROM roles WHERE id = $1", role_id)
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    if role_id == "admin":
        raise HTTPException(status_code=409, detail="conflict: администраторът винаги има всички права")
    if row["builtin"] and (body.base is not None or body.name is not None or body.description is not None):
        raise HTTPException(status_code=409, detail="conflict: на вградена роля се сменят само правата")
    if role_id == user.role_id and (body.perms is not None or body.base is not None):
        raise HTTPException(status_code=409, detail="conflict: правата на собствената роля се сменят — само от друг администратор")
    base = body.base or row["base"]
    perms = cap(base, normalize_perms(body.perms) if body.perms is not None else perms_from_db(row["perms"]))
    _within_or_403(row["base"], perms_from_db(row["perms"]), user, "роля")     # каквато е сега — и да не се понижава чужда
    _within_or_403(base, perms, user, "роля")
    await pool.execute(
        "UPDATE roles SET name=$2, base=$3, perms=$4::jsonb, description=$5, customized = $6 WHERE id=$1",
        role_id, body.name or row["name"], base, json.dumps(perms),
        body.description if body.description is not None else row["description"], perms != BUILTIN.get(role_id))
    # базовото ниво на назначените потребители следва ролята
    await pool.execute("UPDATE users SET role = $2 WHERE role_id = $1", role_id, base)
    await audit(pool, user, "role.update", "role", role_id, {"perms": perms, "base": base})
    return {"data": {"id": role_id, "perms": perms}}


@router.delete("/roles/{role_id}")
async def delete_role(role_id: str, request: Request, user: CurrentUser = Depends(acc)):
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT builtin FROM roles WHERE id = $1", role_id)
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    if row["builtin"]:
        raise HTTPException(status_code=409, detail="conflict: вградените роли не се трият")
    if await pool.fetchval("SELECT count(*) FROM users WHERE role_id = $1", role_id):
        raise HTTPException(status_code=409, detail="conflict: ролята има потребители")
    await pool.execute("DELETE FROM roles WHERE id = $1", role_id)
    await audit(pool, user, "role.delete", "role", role_id)
    return {"data": {"ok": True}}


# ------------------------------------------------------------------ потребители

def _user_row(r) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "id": str(r["id"]), "username": r["username"], "role": r["role"],
        "role_id": r["role_id"] or r["role"], "kind": r["kind"], "disabled": r["disabled"],
        "expires_at": r["expires_at"].isoformat() if r["expires_at"] else None,
        "expired": bool(r["expires_at"] and r["expires_at"] <= now),
        "must_change_password": r["must_change_password"],
        "locked": bool(r["locked_until"] and r["locked_until"] > now),
        "last_login_at": r["last_login_at"].isoformat() if r["last_login_at"] else None,
        "created_at": r["created_at"].isoformat(), "note": r["note"],
        "sessions": r["sessions"] if "sessions" in r.keys() else 0,
    }


@router.get("/users")
async def list_users(request: Request, user: CurrentUser = Depends(acc)):
    rows = await request.app.state.pool.fetch(
        "SELECT u.*, (SELECT count(*) FROM sessions s WHERE s.user_id = u.id AND s.expires_at > now())"
        " AS sessions FROM users u ORDER BY u.created_at")
    return {"data": [_user_row(r) for r in rows]}


class AdminUserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str | None = Field(default=None, max_length=128)
    role_id: str = "viewer"
    kind: str = Field(default="human", pattern=r"^(human|service|suite_product|guest)$")
    expires_at: datetime | None = None
    must_change_password: bool = False
    note: str = Field(default="", max_length=300)


async def _role_or_422(pool, role_id: str, actor: CurrentUser):
    r = await pool.fetchrow("SELECT id, base, perms FROM roles WHERE id = $1", role_id)
    if not r:
        raise HTTPException(status_code=422, detail="validation_failed: непозната роля")
    _within_or_403(r["base"], perms_from_db(r["perms"]), actor, "роля")
    return r


@router.post("/users", status_code=201)
async def create_user(body: AdminUserIn, request: Request, user: CurrentUser = Depends(acc)):
    pool = request.app.state.pool
    role = await _role_or_422(pool, body.role_id, user)
    if body.kind == "guest" and body.expires_at is None:
        raise HTTPException(status_code=422, detail="validation_failed: гостът изисква expires_at")
    if body.expires_at and body.expires_at.tzinfo is None:
        body.expires_at = body.expires_at.replace(tzinfo=timezone.utc)
    generated = None
    if body.kind in ("service", "suite_product") and not body.password:
        password = secrets.token_urlsafe(32)  # неизползваема за вход — тези акаунти ползват токени
    elif body.password:
        password = body.password
        await enforce_password_policy(pool, password)
    else:
        raise HTTPException(status_code=422, detail="validation_failed: парола")
    if await pool.fetchval("SELECT 1 FROM users WHERE username = $1", body.username):
        raise HTTPException(status_code=409, detail="conflict: потребителят съществува")
    row = await pool.fetchrow(
        "INSERT INTO users (username, password_hash, role, role_id, kind, expires_at,"
        " must_change_password, note) VALUES ($1,$2,$3,$4,$5,$6,$7,$8) RETURNING id",
        body.username, await hash_password_async(password), role["base"], role["id"], body.kind,
        body.expires_at, body.must_change_password, body.note)
    await audit(pool, user, "user.create", "user", body.username,
                {"role_id": role["id"], "kind": body.kind,
                 "expires_at": body.expires_at.isoformat() if body.expires_at else None})
    return {"data": {"id": str(row["id"]), "username": body.username, "generated_password": generated}}


class AdminUserPatch(BaseModel):
    role_id: str | None = None
    kind: str | None = Field(default=None, pattern=r"^(human|service|suite_product|guest)$")
    disabled: bool | None = None
    expires_at: datetime | None = None   # null = без изтичане (виж model_fields_set)
    must_change_password: bool | None = None
    note: str | None = Field(default=None, max_length=300)
    unlock: bool = False


def _guard_self(user_id: str, user: CurrentUser, what: str) -> None:
    """Никой не променя собствените си права — и администраторът (правило, 13.12.2026: едно
    щракване в падащото меню понижи главния администратор и го изхвърли). Прави го друг администратор."""
    if str(user_id) == str(user.id):
        raise HTTPException(status_code=409, detail=f"conflict: {what} — само от друг администратор")


async def _guard_level(pool, user_id: str, user: CurrentUser) -> None:
    """Чужд акаунт се пипа само от по-горно стъпало: администратор не спира, не понижава и не трие администратор
    (хакнат администратор не бива да изхвърли останалите) — това е за спасителния вход."""
    role = await pool.fetchval("SELECT role FROM users WHERE id = $1", user_id)
    if role is not None and str(user_id) != str(user.id) and not outranks(user.role, role):
        raise HTTPException(status_code=403, detail="forbidden: акаунтът е на твоето ниво; пипа се само от спасителния вход на самия компютър")


async def _guard_password(pool, user_id: str, user: CurrentUser) -> None:
    r = await pool.fetchrow("SELECT role, (SELECT count(*) FROM sessions s WHERE s.user_id = u.id AND s.expires_at > now()) AS n"
                            " FROM users u WHERE id = $1", user_id)
    why = password_refusal(user.role, r["role"], r["n"]) if r is not None else None
    if why:
        raise HTTPException(status_code=403, detail=f"forbidden: {why}")


def _reason(v: str | None) -> str:
    v = " ".join((v or "").split())
    if len(v) < 3:
        raise HTTPException(status_code=422, detail="validation_failed: напиши защо — остава завинаги в одита")
    return v[:300]


async def _would_orphan_admin(pool, target_id: str, new_base: str | None, disabling: bool) -> bool:
    """Истина, ако промяната оставя системата без активен администратор."""
    cur = await pool.fetchrow("SELECT role, disabled FROM users WHERE id = $1", target_id)
    if not cur or cur["role"] != "admin" or cur["disabled"]:
        return False
    if new_base == "admin" and not disabling:
        return False
    others = await pool.fetchval(
        "SELECT count(*) FROM users WHERE role = 'admin' AND NOT disabled AND id != $1"
        " AND (expires_at IS NULL OR expires_at > now())", target_id)
    return not others


@router.patch("/users/{user_id}")
async def patch_user(user_id: str, body: AdminUserPatch, request: Request,
                     user: CurrentUser = Depends(acc)):
    pool = request.app.state.pool
    user_id = _uuid(user_id)
    cur = await pool.fetchrow("SELECT * FROM users WHERE id = $1", user_id)
    if not cur:
        raise HTTPException(status_code=404, detail="not_found")
    await _guard_level(pool, user_id, user)
    if body.role_id is not None and body.role_id != (cur["role_id"] or cur["role"]):
        _guard_self(user_id, user, "собствената роля се сменя")
    if body.disabled:
        _guard_self(user_id, user, "собственият акаунт се спира")
    if "expires_at" in body.model_fields_set and body.expires_at != cur["expires_at"]:
        _guard_self(user_id, user, "срокът на собствения акаунт се сменя")
    if body.must_change_password is not None and body.must_change_password != cur["must_change_password"]:
        _guard_self(user_id, user, "задължителната смяна на собствената парола се отменя")
    if body.kind is not None and body.kind != cur["kind"]:
        _guard_self(user_id, user, "видът на собствения акаунт се сменя")
    sets, args, changes = [], [user_id], {}

    def add(col, val):
        args.append(val)
        sets.append(f"{col} = ${len(args)}")

    new_base = None
    if body.role_id is not None:
        role = await _role_or_422(pool, body.role_id, user)
        add("role", role["base"]); add("role_id", role["id"])
        new_base = role["base"]; changes["role_id"] = role["id"]
    if body.kind is not None:
        add("kind", body.kind); changes["kind"] = body.kind
    if body.disabled is not None:
        add("disabled", body.disabled); changes["disabled"] = body.disabled
    if "expires_at" in body.model_fields_set:
        ea = body.expires_at
        if ea is not None and ea.tzinfo is None:
            ea = ea.replace(tzinfo=timezone.utc)
        add("expires_at", ea); changes["expires_at"] = ea.isoformat() if ea else None
    if body.must_change_password is not None:
        add("must_change_password", body.must_change_password)
        changes["must_change_password"] = body.must_change_password
    if body.note is not None:
        add("note", body.note)
    if body.unlock:
        sets.append("locked_until = NULL"); sets.append("failed_logins = 0"); changes["unlock"] = True
    if (new_base and new_base != "admin" or body.disabled) and await _would_orphan_admin(
            pool, user_id, new_base, bool(body.disabled)):
        raise HTTPException(status_code=409, detail="conflict: последният администратор")
    if sets:
        await pool.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = $1", *args)
    if body.disabled or (body.role_id is not None and body.role_id != (cur["role_id"] or cur["role"])):
        # смяна на права/спиране -> старите сесии не пазят стари права
        await pool.execute("DELETE FROM sessions WHERE user_id = $1", user_id)
    await audit(pool, user, "user.update", "user", cur["username"], changes)
    return {"data": {"ok": True}}


class AdminResetIn(BaseModel):
    new_password: str | None = Field(default=None, max_length=128)
    force_change: bool = True
    reason: str | None = Field(default=None, max_length=300)


@router.post("/users/{user_id}/reset-password")
async def reset_password(user_id: str, body: AdminResetIn, request: Request,
                         user: CurrentUser = Depends(acc)):
    """Нова парола (подадена или генерирана — връща се САМО тук); сесиите се прекъсват,
    по подразбиране потребителят е длъжен да я смени при следващ вход."""
    pool = request.app.state.pool
    user_id = _uuid(user_id)
    if user_id == str(user.id):
        raise HTTPException(status_code=409, detail="conflict: своята парола сменяш от Профил → „Смяна на парола“")
    await _guard_password(pool, user_id, user)
    reason = _reason(body.reason)
    pw = body.new_password or secrets.token_urlsafe(12)
    if body.new_password:
        await enforce_password_policy(pool, pw)
    row = await pool.fetchrow(
        "UPDATE users SET password_hash=$2, must_change_password=$3, failed_logins=0, locked_until=NULL"
        " WHERE id=$1 RETURNING username", user_id, await hash_password_async(pw), body.force_change)
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    await pool.execute("DELETE FROM sessions WHERE user_id = $1", user_id)
    await audit(pool, user, "user.password_reset", "user", row["username"], {"force_change": body.force_change}, reason=reason)
    return {"data": {"ok": True, "password": None if body.new_password else pw}}


# ------------------------------------------------------------------ сесии

@router.get("/sessions")
async def list_sessions(request: Request, user_id: str | None = None,
                        user: CurrentUser = Depends(ses_view)):
    """Кой е влязъл и какво мога да направя с него: can_stop / can_block идват от стълбата в accounts.py."""
    args: list = []
    where = "s.expires_at > now()"
    if user_id:
        args.append(_uuid(user_id))
        where += " AND s.user_id = $1"
    act = security.allows(user.perms, "sessions", "operate")
    mine = security._token_hash(request.cookies.get(security.SESSION_COOKIE, ""))
    rows = await request.app.state.pool.fetch(
        "SELECT s.id, s.user_id, u.username, u.role, u.role_id, u.kind, s.created_at, s.last_seen_at, s.expires_at, s.ip, s.user_agent,"
        f" s.last_seen_at > now() - interval '{ONLINE_S} seconds' AS online, s.token_hash = '{mine}' AS current"
        f" FROM sessions s JOIN users u ON u.id = s.user_id WHERE {where}"
        " ORDER BY s.last_seen_at DESC LIMIT 500", *args)
    return {"data": [
        {"id": str(r["id"]), "user_id": str(r["user_id"]), "username": r["username"], "role": r["role"], "role_id": r["role_id"] or r["role"],
         "created_at": r["created_at"].isoformat(), "last_seen_at": r["last_seen_at"].isoformat(),
         "expires_at": r["expires_at"].isoformat(), "ip": r["ip"], "user_agent": r["user_agent"], "online": r["online"],
         "current": r["current"], "can_stop": act and not r["current"] and can_stop(user.id, user.role, r["user_id"], r["role"]),
         "can_block": act and str(r["user_id"]) != str(user.id) and outranks(user.role, r["role"])}
        for r in rows]}


async def _guard_stop(pool, target_id, user: CurrentUser) -> None:
    role = await pool.fetchval("SELECT role FROM users WHERE id = $1", target_id)
    if role is not None and not can_stop(user.id, user.role, target_id, role):
        raise HTTPException(status_code=403, detail="forbidden: сесията е на твоето ниво или над него")


@router.delete("/sessions/{session_id}")
async def revoke_session(session_id: str, request: Request, user: CurrentUser = Depends(ses_act)):
    pool = request.app.state.pool
    owner = await pool.fetchval("SELECT user_id FROM sessions WHERE id = $1", _uuid(session_id))
    if owner is not None:
        await _guard_stop(pool, owner, user)
    row = await pool.fetchrow(
        "DELETE FROM sessions s USING users u WHERE s.id = $1 AND u.id = s.user_id RETURNING u.username, s.ip",
        _uuid(session_id))
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    await audit(pool, user, "session.revoke", "user", row["username"], {"session": session_id, "ip": row["ip"]})
    return {"data": {"ok": True}}


@router.delete("/users/{user_id}/sessions")
async def revoke_user_sessions(user_id: str, request: Request, user: CurrentUser = Depends(ses_act)):
    pool = request.app.state.pool
    user_id = _uuid(user_id)
    await _guard_stop(pool, user_id, user)
    n = await pool.fetchval(
        "WITH d AS (DELETE FROM sessions WHERE user_id = $1 RETURNING 1) SELECT count(*) FROM d", user_id)
    await audit(pool, user, "session.revoke_all", "user", await pool.fetchval("SELECT username FROM users WHERE id = $1", user_id), {"count": n})
    return {"data": {"revoked": n}}


@router.get("/sessions/blocked")
async def blocked_users(request: Request, user: CurrentUser = Depends(ses_view)):
    """Спрените акаунти: кой, защо и дали аз мога да го пусна."""
    act = security.allows(user.perms, "sessions", "operate")
    rows = await request.app.state.pool.fetch("SELECT id, username, role, disabled_reason FROM users WHERE disabled ORDER BY username")
    return {"data": [{"id": str(r["id"]), "username": r["username"], "role": r["role"], "reason": r["disabled_reason"],
                      "can_unblock": act and str(r["id"]) != str(user.id) and outranks(user.role, r["role"])} for r in rows]}


class BlockIn(BaseModel):
    blocked: bool = True
    reason: str | None = Field(default=None, max_length=300)


@router.post("/sessions/block/{user_id}")
async def block_user(user_id: str, body: BlockIn, request: Request, user: CurrentUser = Depends(ses_act)):
    """Блокира (и веднага изхвърля от всички сесии) или отблокира акаунт на по-ниско стъпало."""
    pool = request.app.state.pool
    user_id = _uuid(user_id)
    t = await pool.fetchrow("SELECT username, role FROM users WHERE id = $1", user_id)
    if t is None:
        raise HTTPException(status_code=404, detail="not_found")
    if str(user_id) == str(user.id) or not outranks(user.role, t["role"]):
        raise HTTPException(status_code=403, detail="forbidden: акаунтът е на твоето ниво или над него")
    reason = _reason(body.reason) if body.blocked else None
    await pool.execute("UPDATE users SET disabled = $2, disabled_reason = $3 WHERE id = $1", user_id, body.blocked, reason)
    n = 0
    if body.blocked:
        n = await pool.fetchval("WITH d AS (DELETE FROM sessions WHERE user_id = $1 RETURNING 1) SELECT count(*) FROM d", user_id)
    await audit(pool, user, "user.block" if body.blocked else "user.unblock", "user", t["username"], {"sessions": n}, reason=reason)
    return {"data": {"ok": True, "sessions": n}}


# ------------------------------------------------------------------ права на роли и на отделни акаунти

@router.get("/rights")
async def get_rights(request: Request, user: CurrentUser = Depends(acc)):
    """Всичко за екрана „Роли и права“: нивата 0–7 по екран за всяка роля и за всеки акаунт."""
    pool = request.app.state.pool
    roles = await pool.fetch("SELECT * FROM roles ORDER BY builtin DESC, (base = 'viewer'), (base = 'operator'), id")
    by = {r["id"]: r for r in roles}
    users = await pool.fetch("SELECT id, username, role, role_id, kind, disabled, perms FROM users ORDER BY username")
    return {"data": {
        "super": {"configured": bool(await pool.fetchval("SELECT 1 FROM super_admin")), "url": f"http://127.0.0.1:{os.environ.get('MESHGATE_RESCUE_PORT', '8977')}"},
        "modules": list(MODULES), "admin_only": list(ADMIN_ONLY),
        "roles": [{"id": r["id"], "name": r["name"], "base": r["base"], "builtin": r["builtin"], "customized": r["customized"],
                   "levels": levels(effective(r["base"], r["perms"], None)),
                   "defaults": levels(BUILTIN[r["id"]]) if r["id"] in BUILTIN else None} for r in roles],
        "accounts": [{"id": str(u["id"]), "username": u["username"], "base": u["role"], "role_id": u["role_id"] or u["role"], "kind": u["kind"],
                      "disabled": u["disabled"], "own": u["perms"] is not None and u["role"] != "admin",
                      "levels": levels(effective(u["role"], by[u["role_id"] or u["role"]]["perms"] if (u["role_id"] or u["role"]) in by else None,
                                                 u["perms"]))} for u in users]}}


class RightsIn(BaseModel):
    levels: dict[str, int] | None = None        # null = пак като ролята


@router.put("/users/{user_id}/rights")
async def put_rights(user_id: str, body: RightsIn, request: Request, user: CurrentUser = Depends(acc)):
    pool = request.app.state.pool
    user_id = _uuid(user_id)
    t = await pool.fetchrow("SELECT u.username, u.role, u.perms, r.perms AS role_perms FROM users u"
                            " LEFT JOIN roles r ON r.id = coalesce(u.role_id, u.role) WHERE u.id = $1", user_id)
    if t is None:
        raise HTTPException(status_code=404, detail="not_found")
    if t["role"] == "admin":
        raise HTTPException(status_code=409, detail="conflict: администраторът винаги има всички права")
    _guard_self(user_id, user, "собствените права се сменят")
    if body.levels is not None:
        bad = [m for m, n in body.levels.items() if m not in MODULES or not 0 <= n <= 7]
        if bad:
            raise HTTPException(status_code=422, detail=f"validation_failed: непознат екран или ниво: {', '.join(bad)[:80]}")
        if any(body.levels.get(m) for m in ADMIN_ONLY):
            raise HTTPException(status_code=422, detail="validation_failed: акаунти създава само администратор — това право не се дава")
    perms = None if body.levels is None else cap(t["role"], normalize_perms(body.levels))
    await pool.execute("UPDATE users SET perms = $2::jsonb WHERE id = $1", user_id, None if perms is None else json.dumps(perms))
    await audit(pool, user, "user.rights", "user", t["username"], {
        "own": perms is not None, "before": levels(effective(t["role"], t["role_perms"], t["perms"])),
        "after": levels(effective(t["role"], t["role_perms"], None if perms is None else json.dumps(perms)))})
    return {"data": {"ok": True}}


# ------------------------------------------------------------------ сигурност

class SecurityIn(BaseModel):
    min_length: int = Field(ge=8, le=64)
    require_upper: bool = False
    require_digit: bool = False
    require_symbol: bool = False
    max_failures: int = Field(ge=0, le=100)      # 0 = без заключване
    lock_minutes: int = Field(ge=1, le=1440)


@router.get("/security")
async def get_security(request: Request, user: CurrentUser = Depends(view)):
    pool = request.app.state.pool
    pol = await security.get_setting(pool, "password_policy", security.DEFAULT_PASSWORD_POLICY)
    lock = await security.get_setting(pool, "lockout", security.DEFAULT_LOCKOUT)
    locked = await pool.fetchval("SELECT count(*) FROM users WHERE locked_until > now()")
    return {"data": {**pol, **lock, "login_rate_per_min_per_ip": security.LOGIN_MAX,
                     "locked_users": locked,
                     "two_factor": {"status": "planned", "doc": "docs/ui/admin.md#2fa-план"}}}


@router.put("/security")
async def put_security(body: SecurityIn, request: Request, user: CurrentUser = Depends(adm)):
    pool = request.app.state.pool
    pol = {k: getattr(body, k) for k in security.DEFAULT_PASSWORD_POLICY}
    lock = {k: getattr(body, k) for k in security.DEFAULT_LOCKOUT}
    for key, val in (("password_policy", pol), ("lockout", lock)):
        await pool.execute(
            "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
            " ON CONFLICT (key) DO UPDATE SET value = $2::jsonb, updated_at = now()", key, json.dumps(val))
    await audit(pool, user, "security.update", "settings", "password_policy", {**pol, **lock})
    return {"data": {**pol, **lock}}


# ------------------------------------------------------------------ система

def version_info(app_version: str) -> dict:
    root = pathlib.Path(__file__).resolve().parents[3]
    commit = os.environ.get("MESHGATE_COMMIT") or ""
    f = pathlib.Path(__file__).resolve().parents[1] / "_version.json"
    if not commit and f.exists():
        try:
            commit = json.loads(f.read_text()).get("commit", "")
        except ValueError:
            pass
    if not commit and shutil.which("git"):
        try:
            commit = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                                    capture_output=True, text=True, timeout=3).stdout.strip()
        except Exception:
            commit = ""
    return {"version": app_version, "commit": commit or "unknown",
            "python": os.sys.version.split()[0]}


@router.get("/system")
async def get_system(request: Request, user: CurrentUser = Depends(view)):
    pool = request.app.state.pool
    cur = await security.get_setting(pool, "retention", {})
    s = settings()
    retention = {k: {"value": int(cur[k]) if str(cur.get(k, "")).isdigit() else None,
                     "default": getattr(s, attr)} for k, attr in RETENTION_KEYS.items()}
    defaults = await security.get_setting(pool, "ui_defaults", SYSTEM_DEFAULTS)
    return {"data": {"retention": retention, "defaults": defaults, "factory": SYSTEM_DEFAULTS, "version": version_info(request.app.version),
                     "license": {"edition": "standard", "status": "placeholder",
                                 "editions": ["standard", "pro"]},
                     "backup": _backup_mode()}}


class SystemIn(BaseModel):
    retention: dict[str, int | None] | None = None
    defaults: dict[str, str] | None = None


@router.put("/system")
async def put_system(body: SystemIn, request: Request, user: CurrentUser = Depends(configure)):
    pool = request.app.state.pool
    changes: dict = {}
    if body.retention is not None:
        cur = await security.get_setting(pool, "retention", {})
        for k, v in body.retention.items():
            if k not in RETENTION_KEYS:
                raise HTTPException(status_code=422, detail=f"validation_failed: непознат ключ {k}")
            if v is None:
                cur.pop(k, None)           # връщане към стойността по подразбиране
            elif 1 <= v <= 3650:
                cur[k] = v
            else:
                raise HTTPException(status_code=422, detail=f"validation_failed: {k} 1..3650")
        await pool.execute(
            "INSERT INTO settings (key, value) VALUES ('retention', $1::jsonb)"
            " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb, updated_at = now()", json.dumps(cur))
        changes["retention"] = body.retention
    if body.defaults is not None:
        d = await security.get_setting(pool, "ui_defaults", SYSTEM_DEFAULTS)
        for k, v in body.defaults.items():
            if k == "language" and v not in LANGS or k == "palette" and v not in PALETTES:
                raise HTTPException(status_code=422, detail=f"validation_failed: {k}")
            if k == "look" and not __import__("re").match(r"^[a-z0-9][a-z0-9-]{0,31}$", v):
                raise HTTPException(status_code=422, detail="validation_failed: look")
            if k == "timezone":
                try:
                    ZoneInfo(v)
                except (ZoneInfoNotFoundError, ValueError):
                    raise HTTPException(status_code=422, detail="validation_failed: timezone")
            if k not in SYSTEM_DEFAULTS:
                raise HTTPException(status_code=422, detail=f"validation_failed: непознат ключ {k}")
            d[k] = v
        await pool.execute(
            "INSERT INTO settings (key, value) VALUES ('ui_defaults', $1::jsonb)"
            " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb, updated_at = now()", json.dumps(d))
        changes["defaults"] = body.defaults
    await audit(pool, user, "system.update", "settings", "admin", changes)
    return {"data": {"ok": True}}


class DashDefaultsIn(BaseModel):
    look: Literal["noc", "spatial"]      # само облиците с нагласяемо табло
    layout: dict | None = None


@router.put("/dash-defaults")
async def put_dash_defaults(body: DashDefaultsIn, request: Request, user: CurrentUser = Depends(configure)):
    """Е1ж: подредбата на таблото на админа става фабрична за потребителите без своя (layout=None → обратно към кода)."""
    pool = request.app.state.pool
    cur = await security.get_setting(pool, "dash_defaults", {})
    if body.layout is None:
        cur.pop(body.look, None)
    else:
        try:
            cur.update(sanitize_dash({body.look: body.layout}))
        except ValueError:
            raise HTTPException(status_code=422, detail="validation_failed: dash")
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ('dash_defaults', $1::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = $1::jsonb, updated_at = now()", json.dumps(cur))
    await audit(pool, user, "dash.defaults", "settings", body.look, {"reset": body.layout is None})
    return {"data": cur}


def _backup_mode() -> dict:
    out = os.environ.get("MESHGATE_BACKUP_DIR", "")
    if out and shutil.which("pg_dump"):
        return {"mode": "api", "dir": out}
    return {"mode": "manual", "command": "bash deploy/backup.sh"}


@router.get("/backup")
async def get_backup(request: Request, user: CurrentUser = Depends(view)):
    """№3: настройки на графика, състояние на последния бекъп и списък на архивите."""
    from .. import backup as bk
    pool = request.app.state.pool
    mode = _backup_mode()
    d = bk.backup_dir()
    return {"data": {
        **mode, "config": await security.get_setting(pool, bk.SETTINGS_KEY, bk.DEFAULTS),
        "state": await security.get_setting(pool, bk.STATE_KEY, {}),
        "files": bk.list_backups(d)[:50] if d and d.exists() else [],
        "age_s": bk.newest_backup_age_s(d), "warning": bk.SECRETS_WARNING,
        "secret_key_fingerprint": bk.key_fingerprint()}}


@router.put("/backup")
async def put_backup(request: Request, body: dict, user: CurrentUser = Depends(configure)):
    from .. import backup as bk
    err = bk.validate_config(body)
    if err:
        raise HTTPException(status_code=422, detail=f"validation_failed: {err}")
    pool = request.app.state.pool
    cur = await security.get_setting(pool, bk.SETTINGS_KEY, bk.DEFAULTS)
    cur.update(body)
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = $2::jsonb, updated_at = now()",
        bk.SETTINGS_KEY, json.dumps(cur))
    await audit(pool, user, "backup.config", "settings", bk.SETTINGS_KEY, body)
    return {"data": cur}


@router.post("/backup")
async def trigger_backup(request: Request, user: CurrentUser = Depends(adm)):
    """pg_dump директно от API (+ проверка/пробно възстановяване/ротация), ако контейнерът
    има pg_dump и е зададена MESHGATE_BACKUP_DIR; иначе връща точната команда."""
    from .. import backup as bk
    mode = _backup_mode()
    pool = request.app.state.pool
    if mode["mode"] != "api":
        await audit(pool, user, "backup.manual_hint", "system")
        return {"data": mode}
    try:
        res = await bk.run_backup(pool, "manual")
    except RuntimeError:
        await audit(pool, user, "backup.failed", "system")
        raise HTTPException(status_code=502, detail="backup_failed")
    await audit(pool, user, "backup.create", "system", res["file"],
                {"ok": res["ok"], "trial": res["trial_restore"].get("status")})
    return {"data": {"mode": "api", "file": str(bk.backup_dir() / res["file"]), "bytes": res["bytes"],
                     "ok": res["ok"], "verify": res["verify"], "trial_restore": res["trial_restore"],
                     "rotated": res["rotated"], "warning": bk.SECRETS_WARNING}}


@router.get("/backup/file/{name}")
async def download_backup(name: str, request: Request, user: CurrentUser = Depends(adm)):
    """Сваля готов архив на базата (за бекъп на друг компютър). Само архивите от списъка."""
    from .. import backup as bk
    d = bk.backup_dir()
    if not d or name not in {x["file"] for x in bk.list_backups(d)}:
        raise HTTPException(status_code=404, detail="not_found: няма такъв архив")
    await audit(request.app.state.pool, user, "backup.download", "system", name)
    return FileResponse(d / name, media_type="application/octet-stream", filename=name)


@router.post("/backup/mqtt")
async def download_mqtt_users(request: Request, user: CurrentUser = Depends(adm)):
    """Потребителите и правата на MQTT брокера в един файл — те не са в базата."""
    try:
        name, blob = await request.app.state.adapter.export_data()
    except BrokerUnavailable:
        raise HTTPException(status_code=503, detail="broker_unavailable: брокерът не даде архив на потребителите си")
    await audit(request.app.state.pool, user, "backup.mqtt", "system", name)
    return Response(blob, media_type="application/gzip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---- Е1 т.7 (остатък от прегледа): таблица на портовете ----
PORTS_KEY = "ports.custom"


def clean_ports(body) -> dict[str, str]:
    """{порт: етикет}. Порт = число 1..65535 (частните приложения на Meshtastic са 256–511) или име
    `…_APP`; етикет до 40 знака. Празен етикет маха реда. До 200 реда."""
    if not isinstance(body, dict):
        raise ValueError("очаква се {порт: етикет}")
    out: dict[str, str] = {}
    for k, v in body.items():
        key = str(k).strip().upper()
        if key.isdigit():
            if not 1 <= int(key) <= 65535:
                raise ValueError(f"порт {key}: 1..65535")
            key = str(int(key))
        elif not re.fullmatch(r"[A-Z0-9_]{2,40}_(APP|PLUGIN)", key):
            raise ValueError(f"„{k}“: число или име …_APP")
        label = str(v or "").strip()[:40]
        if label:
            out[key] = label
    if len(out) > 200:
        raise ValueError("най-много 200 порта")
    return out


@router.get("/ports")
async def get_ports(request: Request, user: CurrentUser = Depends(view)):
    """Свои портове + видените днес непознати (за бутон „Добави в таблицата“)."""
    ports = await security.get_setting(request.app.state.pool, PORTS_KEY, {})
    an = getattr(request.app.state, "analytics", None)
    unknown = sorted(([dict(u) for u in an.collector.unknown_ports.values()] if an is not None else []),
                     key=lambda u: -u.get("count", 0))[:30]
    return {"data": {"ports": ports, "unknown_today": unknown}}


@router.put("/ports")
async def put_ports(request: Request, body: dict, user: CurrentUser = Depends(configure)):
    try:
        ports = clean_ports(body.get("ports", body))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"validation_failed: {e}")
    pool = request.app.state.pool
    old = await security.get_setting(pool, PORTS_KEY, {})
    await pool.execute(
        "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb)"
        " ON CONFLICT (key) DO UPDATE SET value = $2::jsonb, updated_at = now()", PORTS_KEY, json.dumps(ports))
    an = getattr(request.app.state, "analytics", None)
    if an is not None:
        an.collector.set_custom_ports(ports)
    await audit(pool, user, "ports.custom", "settings", PORTS_KEY, {"from": old, "to": ports})
    return {"data": {"ports": ports}}


# ---- №18: обновяване без загуба ----

@router.get("/upgrade")
async def upgrade_status(request: Request, user: CurrentUser = Depends(view)):
    """Какво чака (миграции), възраст на бекъпа, постоянна сесия на приемника, последни дупки в данните."""
    from .. import upgrade as up
    return {"data": await up.status(request.app.state.pool, request.app.state.ingest)}


@router.post("/upgrade/prepare")
async def upgrade_prepare(request: Request, user: CurrentUser = Depends(adm)):
    """Бекъп сега + пробно прилагане на чакащите миграции (транзакция, която се отменя)."""
    from .. import upgrade as up
    pool = request.app.state.pool
    res = await up.prepare(pool)
    await audit(pool, user, "system.upgrade_prepare", "system", None,
                {"ready": res["ready"], "pending": res["pending"], "backup": res["backup"].get("ok")})
    return {"data": res}
