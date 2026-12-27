"""Ф7b: пасивен събирач в паметта за детекторите. observe() се вика синхронно от
ingest (и от моста за копията, които кръстосаният дедуп реже) ПРЕДИ дедупа и е
O(1) — без I/O, без await, никога не хвърля. Паметта е ограничена:
  • минутни кошове (keep_s, по подразбиране 1 час) — броячи по подател и по гейт;
  • карта „видяни пакети" (seen_s, по подразбиране 5 мин) за повторения и подправяне.
snapshot() сглобява последните window_s секунди за AnalyticsEngine (веднъж/мин).

Какво се брои:
  подател  — отделни пакети (един (from,id) = веднъж, колкото гейта и да го чуят),
             NodeInfo пакети, идентичен текст (по хеш), през кои гейтове минава
  гейт     — всички копия: през MQTT (via_mqtt), без hop_start, региони от темата,
             тема≠envelope канал, повторени копия от СЪЩОТО ухо (цикъл), отклонение
             на часовника (rx_time срещу получаване) — само директни гейтове
  конфликт — един (from,id) с различен payload отпечатък (в рамките на една форма:
             clear/enc — декриптиран и недекриптиран не се сравняват)"""
from __future__ import annotations

import hashlib
import time
from collections import deque
from dataclasses import dataclass, field

NODEINFO_PORTNUM = 4
TEXT_PORTNUM = 1
MAX_SENDERS_PER_BUCKET = 3000
MAX_GATEWAYS_PER_BUCKET = 1500
MAX_SEEN = 150_000
MAX_SKEW_SAMPLES = 40
MAX_CONFLICTS = 200
MAX_UNKNOWN_PORTS = 64


@dataclass
class SenderAgg:
    n: int = 0
    nodeinfo: int = 0
    texts: dict = field(default_factory=dict)       # хеш на текста → брой
    sample: dict = field(default_factory=dict)      # хеш → пример (≤80 символа)
    gws: dict = field(default_factory=dict)         # гейт → брой (≤8)


@dataclass
class GwAgg:
    n: int = 0                  # всички копия
    direct: int = 0             # без мост
    via_mqtt: int = 0
    no_hop: int = 0             # hop_start липсва/0
    regions: dict = field(default_factory=dict)
    chan_cmp: int = 0           # сравнени тема-канал и envelope канал
    chan_mm: int = 0            # различни
    chan_pairs: dict = field(default_factory=dict)  # (тема→envelope) примери
    loops: int = 0              # копие от същото ухо
    skews: list = field(default_factory=list)       # now − rx_time (сек), само директни


class _Bucket:
    __slots__ = ("senders", "gws")

    def __init__(self):
        self.senders: dict[str, SenderAgg] = {}
        self.gws: dict[str, GwAgg] = {}


def text_hash(text: str) -> str:
    return hashlib.blake2b(text.strip().lower().encode("utf-8", "replace"), digest_size=6).hexdigest()


class AnalyticsCollector:
    def __init__(self, keep_s: int = 3600, seen_s: int = 300):
        self.keep_s = keep_s
        self.seen_s = seen_s
        self._buckets: deque[tuple[int, _Bucket]] = deque()
        # (from, id) → [минута, {форма: хеш}, {ухо: брой}, {гейтове}]
        self._seen: dict[tuple, list] = {}
        self._conflicts: deque[dict] = deque(maxlen=MAX_CONFLICTS)
        self.observed = 0
        self.errors = 0
        self.dropped_seen = 0
        self.unknown_ports: dict[str, dict] = {}   # №26: порт → {day, count, total, nodes, gateways}
        self.custom_ports: dict[str, str] = {}     # Е1 т.7: свои портове (номер/име → етикет) — не са „непознати“

    def set_custom_ports(self, ports: dict[str, str]) -> None:
        """Таблицата на портовете (от Админ): записаните спират да са „непознат порт“, натрупаното за тях се маха."""
        self.custom_ports = {str(k): str(v) for k, v in (ports or {}).items()}
        for k in list(self.unknown_ports):
            if k in self.custom_ports:
                self.unknown_ports.pop(k, None)

    # ------------------------------------------------------------ запис ----
    def _bucket(self, now: float) -> _Bucket:
        m = int(now // 60)
        if self._buckets and self._buckets[-1][0] == m:
            return self._buckets[-1][1]
        b = _Bucket()
        self._buckets.append((m, b))
        lo = m - self.keep_s // 60
        while self._buckets and self._buckets[0][0] < lo:
            self._buckets.popleft()
        return b

    def _evict_seen(self, minute: int) -> None:
        """Вика се на всеки 512 нови ключа: маха по-старите от seen_s; при преливане — най-старата третина."""
        lo = minute - self.seen_s // 60
        for k in [k for k, v in self._seen.items() if v[0] < lo]:
            del self._seen[k]
        if len(self._seen) > MAX_SEEN:
            for k in sorted(self._seen, key=lambda k: self._seen[k][0])[: len(self._seen) // 3]:
                del self._seen[k]
            self.dropped_seen += 1

    def observe(self, mesh: dict | None, topic_region: str | None, topic_channel: str | None,
                origin: str | None, now: float | None = None) -> None:
        """mesh = envelope_info/decode_envelope_protobuf; origin 'bridge:<id>' или локален."""
        try:
            self._observe(mesh, topic_region, topic_channel, origin, now)
        except Exception:          # детекторите не бива да спират ingest
            self.errors += 1

    def _observe(self, mesh, region, topic_channel, origin, now) -> None:
        if not mesh:
            return
        node, pid = mesh.get("node_id"), mesh.get("packet_id")
        gw = (mesh.get("gateway_id") or "").lower() or None
        if not (isinstance(node, str) and node.startswith("!") and pid and gw):
            return
        now = now if now is not None else time.time()
        minute = int(now // 60)
        bridge = origin if origin and origin.startswith("bridge:") else None
        b = self._bucket(now)
        self.observed += 1

        # --- гейт ---
        g = b.gws.get(gw)
        if g is None:
            if len(b.gws) >= MAX_GATEWAYS_PER_BUCKET:
                return
            g = b.gws[gw] = GwAgg()
        g.n += 1
        if bridge is None:
            g.direct += 1
        if mesh.get("via_mqtt") is True:
            g.via_mqtt += 1
        hs = mesh.get("hop_start")
        if hs is None or hs == 0:
            g.no_hop += 1
        if region:
            g.regions[region] = g.regions.get(region, 0) + 1
        env_ch = mesh.get("channel_id")
        if topic_channel and isinstance(env_ch, str) and env_ch:
            g.chan_cmp += 1
            if topic_channel.lower() != env_ch.lower():
                g.chan_mm += 1
                if len(g.chan_pairs) < 5:
                    g.chan_pairs[f"{topic_channel}→{env_ch}"] = 1
        rx = mesh.get("rx_time")
        if bridge is None and isinstance(rx, int) and rx > 0 and len(g.skews) < MAX_SKEW_SAMPLES:
            g.skews.append(now - rx)

        # --- „видян" пакет: повторение от същото ухо, подправяне, първо виждане ---
        key = (node, pid)
        ear = (gw, bridge)
        ent = self._seen.get(key)
        first = ent is None
        ph, form = mesh.get("payload_hash"), mesh.get("payload_form") or "clear"
        if first:
            self._seen[key] = [minute, {form: ph} if ph else {}, {ear: 1}, {gw}]
            if len(self._seen) % 512 == 0:
                self._evict_seen(minute)
        else:
            if ent[2].get(ear):
                g.loops += 1
            ent[2][ear] = ent[2].get(ear, 0) + 1
            ent[3].add(gw)
            if ph:
                old = ent[1].get(form)
                if old is None:
                    ent[1][form] = ph
                elif old != ph:
                    self._conflicts.append({"ts": now, "node": node, "packet_id": pid,
                                            "gateways": sorted(ent[3])[:6], "form": form,
                                            "portnum": mesh.get("portnum_num")})
                    ent[1][form] = ph      # един конфликт на нова версия, не на всяко копие
            return          # следващите копия не броят като нов пакет на подателя

        # --- №26: непознат порт (само първото виждане; веднъж на порт на ден в детектора) ---
        up = mesh.get("unknown_port")
        if up is not None and str(up) not in self.custom_ports:
            self._unknown_port(up, node, gw, now)

        # --- подател (само първото виждане на пакета) ---
        s = b.senders.get(node)
        if s is None:
            if len(b.senders) >= MAX_SENDERS_PER_BUCKET:
                return
            s = b.senders[node] = SenderAgg()
        s.n += 1
        if mesh.get("portnum_num") == NODEINFO_PORTNUM:
            s.nodeinfo += 1
        txt = mesh.get("text")
        if isinstance(txt, str) and txt.strip():
            h = text_hash(txt)
            s.texts[h] = s.texts.get(h, 0) + 1
            if h not in s.sample and len(s.sample) < 4:
                s.sample[h] = txt.strip()[:80]
        if len(s.gws) < 8 or gw in s.gws:
            s.gws[gw] = s.gws.get(gw, 0) + 1

    def _unknown_port(self, port, node: str, gw: str, now: float) -> None:
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        key = str(port)
        u = self.unknown_ports.get(key)
        if u is None or u["day"] != day:
            if u is None and len(self.unknown_ports) >= MAX_UNKNOWN_PORTS:
                return
            prev_total = u["total"] if u else 0
            u = self.unknown_ports[key] = {"port": port, "day": day, "count": 0, "total": prev_total,
                                           "first_ts": now, "last_ts": now, "nodes": [], "gateways": []}
        u["count"] += 1
        u["total"] += 1
        u["last_ts"] = now
        if node not in u["nodes"] and len(u["nodes"]) < 5:
            u["nodes"].append(node)
        if gw not in u["gateways"] and len(u["gateways"]) < 5:
            u["gateways"].append(gw)

    # --------------------------------------------------------- прозорец ----
    def snapshot(self, window_s: int = 300, now: float | None = None) -> dict:
        now = now if now is not None else time.time()
        lo = int((now - window_s) // 60)
        senders: dict[str, dict] = {}
        gws: dict[str, dict] = {}
        for m, b in self._buckets:
            if m < lo:
                continue
            for node, s in b.senders.items():
                a = senders.setdefault(node, {"n": 0, "nodeinfo": 0, "texts": {}, "sample": {}, "gws": {}})
                a["n"] += s.n
                a["nodeinfo"] += s.nodeinfo
                for h, c in s.texts.items():
                    a["texts"][h] = a["texts"].get(h, 0) + c
                a["sample"].update(s.sample)
                for gw, c in s.gws.items():
                    a["gws"][gw] = a["gws"].get(gw, 0) + c
            for gw, g in b.gws.items():
                a = gws.setdefault(gw, {"n": 0, "direct": 0, "via_mqtt": 0, "no_hop": 0, "regions": {},
                                        "chan_cmp": 0, "chan_mm": 0, "chan_pairs": [], "loops": 0, "skews": []})
                a["n"] += g.n
                a["direct"] += g.direct
                a["via_mqtt"] += g.via_mqtt
                a["no_hop"] += g.no_hop
                for r, c in g.regions.items():
                    a["regions"][r] = a["regions"].get(r, 0) + c
                a["chan_cmp"] += g.chan_cmp
                a["chan_mm"] += g.chan_mm
                for pr in g.chan_pairs:
                    if pr not in a["chan_pairs"] and len(a["chan_pairs"]) < 5:
                        a["chan_pairs"].append(pr)
                a["loops"] += g.loops
                a["skews"].extend(g.skews)
        conflicts = [c for c in self._conflicts if c["ts"] >= now - window_s]
        # реално покрито време: след рестарт кофите са по-малко от прозореца, а първата влязла кофа е
        # започнала преди `now - window_s` — делението на window_s би занижило/надуло скоростите
        used = [m for m, _b in self._buckets if m >= lo]
        span_s = max(60.0, min(float(window_s), now - used[0] * 60.0)) if used else float(window_s)
        return {"window_s": window_s, "span_s": span_s, "now": now, "senders": senders, "gateways": gws,
                "conflicts": conflicts, "unknown_ports": [dict(u) for u in self.unknown_ports.values()]}

    def stats(self) -> dict:
        return {"observed": self.observed, "errors": self.errors, "seen": len(self._seen),
                "buckets": len(self._buckets), "dropped_seen": self.dropped_seen,
                "conflicts": len(self._conflicts)}
