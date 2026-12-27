"""Препрочитане на запазените заключени пакети с известните сега ключове.

Пакет, който при пристигането не се е отворил, остава „meshtastic-encrypted“, а суровите му байтове стоят в
packets.payload_raw. Когато ключовете се променят (поправен фабричен ключ, нов ключ от „PSK ключове“), тук се
отварят наново: име, модел, роля, позиция, телеметрия, съседи и текст се записват със СТАРОТО си време.

Тихо по устройство: не минава през приемника, затова няма известия, правила, мостове, автоматизация и ефир.
Работи на партиди на заден план, веднъж за всеки набор от ключове (settings.reread)."""

import asyncio
import datetime as _dt
import hashlib
import json
import logging
import time

from ..cleanjson import clean_json
from .mesh_decode import KeyBag, decode_envelope_protobuf, topic_parts

log = logging.getLogger("meshgate.reread")

SETTING = "reread"
BATCH = 400
PAUSE_S = 0.05
FIELDS = ("text", "battery", "lat", "lng", "neighbors", "route", "user", "voltage", "temperature",
          "channel_util", "air_util_tx", "uptime")


def read_envelope(request, raw) -> dict | None:
    """Четене назад в екраните: същите ключове като на живо, вкл. торбата. Чуждият брояч на торбата не се пипа."""
    ing = getattr(request.app.state, "ingest", None)
    return decode_envelope_protobuf(bytes(raw), getattr(ing, "psk_map", None), copy_bag(getattr(ing, "key_bag", None)))


def copy_bag(bag: KeyBag | None) -> KeyBag | None:
    """Отделна торба със същите ключове: четенето назад не бива да отбелязва канал като „не се отваря“ за живия поток."""
    if bag is None:
        return None
    b = KeyBag(limit=max(bag.limit, len(bag.keys)), closed_ttl=0.0)
    b.set_keys(bag.keys)
    b.learned = dict(bag.learned)
    return b


def fingerprint(bag: KeyBag) -> str:
    """Отпечатък на набора ключове (самите ключове не се пазят в него)."""
    return hashlib.sha256(b"|".join(sorted(k for _n, k in bag.keys))).hexdigest()[:16]


def merge_event(payload: dict, mesh: dict) -> dict:
    """Старият payload на събитието + прочетеното сега. Сигналът и гейтът остават каквито са били."""
    d = dict(payload.get("decoded") or {})
    for k in FIELDS:
        if mesh.get(k) is not None:
            d[k] = mesh[k]
    if mesh.get("portnum_num") is not None:
        d["portnum"] = mesh["portnum_num"]
    d["reread"] = True
    out = {**payload, "decoded": d}
    clean_json(out)                       # на място
    return out


class Rereader:
    def __init__(self, pool, ingest, enricher=None, names=None):
        self.pool, self.ingest, self.enricher, self.names = pool, ingest, enricher, names
        self._task: asyncio.Task | None = None
        self.state: dict = {"status": "idle"}

    def kick(self) -> None:
        """Пуска се при старт и след промяна на ключовете; ако вече чете, започва наново с новите."""
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = asyncio.create_task(self._safe(), name="reread")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _safe(self) -> None:
        try:
            await self.run()
        except asyncio.CancelledError:
            raise
        except Exception as e:      # noqa: BLE001
            self.state = {**self.state, "status": "error", "error": str(e)[:200]}
            log.exception("reread: спря с грешка")

    async def run(self, force: bool = False) -> dict:
        bag = copy_bag(self.ingest.key_bag)
        fp = fingerprint(bag)
        prev = await self.pool.fetchval("SELECT value FROM settings WHERE key = $1", SETTING)
        prev = json.loads(prev) if isinstance(prev, str) else (prev or {})
        if not bag.keys or (prev.get("fp") == fp and prev.get("status") == "done" and not force):
            self.state = prev or {"status": "idle"}
            return self.state
        total = await self.pool.fetchval(
            "SELECT count(*) FROM packets WHERE packet_type = 'meshtastic-encrypted' AND NOT pki AND payload_raw IS NOT NULL")
        st = self.state = {"status": "running", "fp": fp, "total": total, "seen": 0, "opened": 0, "names": 0,
                           "positions": 0, "started_at": time.time()}
        await self._save()
        users: dict[str, tuple] = {}       # възел → (кога, user, източник, гейт) — само последното име
        cur_ts, cur_id = _dt.datetime(2000, 1, 1, tzinfo=_dt.timezone.utc), "00000000-0000-0000-0000-000000000000"
        while True:
            rows = await self.pool.fetch(
                "SELECT id, ts, topic, payload_raw, origin, gateway_node, zone FROM packets"
                " WHERE packet_type = 'meshtastic-encrypted' AND NOT pki AND payload_raw IS NOT NULL"
                "   AND (ts, id) > ($1, $2::uuid) ORDER BY ts, id LIMIT $3", cur_ts, cur_id, BATCH)
            if not rows:
                break
            cur_ts, cur_id = rows[-1]["ts"], str(rows[-1]["id"])
            await self._batch(rows, bag, users, st)
            st["seen"] += len(rows)
            await asyncio.sleep(PAUSE_S)
        st["names"] = await self._names(users)
        if self.enricher is not None:
            await self.enricher.flush()
        if self.names is not None:
            self.names.invalidate()
        st.update(status="done", finished_at=time.time())
        await self._save()
        log.info("reread: прочетени %d от %d заключени пакета, имена %d, позиции %d",
                 st["opened"], st["total"], st["names"], st["positions"])
        return st

    async def _save(self) -> None:
        await self.pool.execute(
            "INSERT INTO settings (key, value) VALUES ($1, $2::jsonb) ON CONFLICT (key) DO UPDATE SET value = $2::jsonb",
            SETTING, json.dumps(self.state))

    async def _batch(self, rows, bag, users, st) -> None:
        opened = []
        for r in rows:
            m = decode_envelope_protobuf(bytes(r["payload_raw"]), self.ingest.psk_map, bag)
            if m is None or m["packet_type"] == "meshtastic-encrypted":
                continue
            opened.append((r, m))
        if not opened:
            return
        ev = {e["packet_id"]: e for e in await self.pool.fetch(
            "SELECT id, packet_id, payload FROM events WHERE packet_id = ANY($1::uuid[])", [r["id"] for r, _ in opened])}
        pk, evs, ports = [], [], []
        for r, m in opened:
            pk.append((r["id"], m["packet_type"], m["decode_status"], m.get("decode_error"), m["decoder_id"], _small(m.get("portnum_num"))))
            e = ev.get(r["id"])
            if e is not None:
                p = json.loads(e["payload"]) if isinstance(e["payload"], str) else (e["payload"] or {})
                evs.append((e["id"], m["packet_type"], json.dumps(merge_event(p, m), ensure_ascii=False)))
            sender = (m.get("node_id") or "").lower() or None
            gw = (m.get("gateway_id") or r["gateway_node"] or topic_parts(r["topic"])["node"] or "").lower() or None
            if sender and isinstance(m.get("packet_id"), int) and _small(m.get("portnum_num")) is not None:
                ports.append((int(sender[1:], 16), m["packet_id"], _small(m["portnum_num"])))
            t = r["ts"].timestamp()
            if self.enricher is not None:
                self.enricher.collect(m, sender, gw, r["origin"], r["zone"], ts=t,
                                      conf_cap=0.8 if r["zone"] == "external" else None)
            if m.get("lat") is not None:
                st["positions"] += 1
            u = m.get("user")
            if u and sender:
                is_map = m["packet_type"] == "meshtastic-map"
                who = gw if is_map and gw and gw.startswith("!") else sender
                if not is_map and u.get("id") and u["id"].lower() != who:
                    continue                      # user.id ≠ from: подправен или препратен, името не се учи
                if who not in users or users[who][0] < r["ts"]:
                    users[who] = (r["ts"], u, "map_report" if is_map else "nodeinfo", gw)
        async with self.pool.acquire() as c, c.transaction():
            await c.executemany(
                "UPDATE packets SET packet_type=$2, decode_status=$3, decode_error=$4, decoder_id=$5,"
                " portnum=coalesce($6, portnum) WHERE id=$1", pk)
            if evs:
                await c.executemany("UPDATE events SET event_type=$2, payload=$3::jsonb WHERE id=$1", evs)
            if ports:
                await c.executemany("UPDATE packet_obs SET portnum=$3 WHERE packet_id=$2 AND mesh_from=$1 AND portnum IS NULL", ports)
        if self.enricher is not None:
            await self.enricher.flush()
        st["opened"] += len(opened)

    async def _names(self, users) -> int:
        from ..names import learn_user
        n = 0
        async with self.pool.acquire() as c:
            for who, (ts, u, src, gw) in users.items():
                last = await c.fetchval("SELECT last_name_at FROM node_registry WHERE node_id = $1", who)
                if last is not None and last >= ts:
                    continue                      # на живо вече е дошло по-ново име
                try:
                    async with c.transaction():
                        clean_json(u)
                        await learn_user(c, who, u, source=src, gateway_id=gw, at=ts)
                    n += 1
                except Exception:      # noqa: BLE001 — едно лошо име не спира останалите
                    log.exception("reread: името на %s", who)
        return n


def _small(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 32768 else None
