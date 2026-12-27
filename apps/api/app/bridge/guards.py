"""Ф2 „Защити на моста": чиста рамка от защити (guards) за входящите мостове.

Без I/O. Всяка защита има име, параметри по подразбиране и `check(ctx)` →
Verdict(pass|block, reason). Режимът (enforce|monitor) и вкл/изкл се прилагат
от `GuardSet`: първата защита в `enforce`, която блокира, спира съобщението;
в `monitor` блокът се брои като `would_block`, но съобщението минава.

Състоянието на дубликатите и лимитите се променя САМО в `commit()` — извиква
се, когато съобщението е минало всички защити, за да не харчи бюджет
отказано съобщение."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..ingest.mesh_decode import (
    PORTNUM_ENUM,
    decode_envelope_protobuf,
    envelope_info,
    topic_parts,
)
from .rules import DedupeCache, SlidingWindowLimiter, mqtt_match

PASS = "pass"
BLOCK = "block"
WOULD_BLOCK = "would_block"
TOTAL = "_total"  # псевдо-защита: по едно крайно решение на съобщение

PORTNUM_BY_NAME = {v: k for k, v in PORTNUM_ENUM.items()}


@dataclass
class Verdict:
    action: str  # 'pass' | 'block'
    reason: str = ""


OK = Verdict(PASS)


@dataclass
class Ctx:
    """Входът на защитите: суровото съобщение + декодираните полета."""

    topic: str
    payload: bytes
    bridge_id: str
    now: float
    from_id: int | None = None
    to_id: int | None = None
    packet_id: int | None = None
    gateway_id: str | None = None
    channel: str | None = None
    portnum: int | None = None
    hop_start: int | None = None
    hop_limit: int | None = None
    via_mqtt: bool | None = None
    pki: bool = False             # №27: личен пакет с PKI (непрозрачен)
    bitfield: int | None = None   # Data.bitfield (fw 2.5+); None = липсва
    rx_time: int | None = None
    size: int | None = None
    mg_origin: str | None = None
    decoded: bool = True          # False = декодирането пропадна (malformed)
    region_filter: str | None = None

    @property
    def from_hex(self) -> str | None:
        return f"!{self.from_id:08x}" if self.from_id is not None else None


def decode_ctx(topic: str, payload: bytes, bridge_id: str, now: float | None = None,
               mg_origin: str | None = None, psk_map: dict | None = None,
               region_filter: str | None = None, key_bag=None) -> Ctx:
    """Суровото MQTT съобщение → Ctx. За теми извън msh/ няма декодиране
    (decoded=True: няма какво да е „счупено")."""
    ctx = Ctx(topic=topic, payload=payload, bridge_id=bridge_id,
              now=now if now is not None else time.time(), mg_origin=mg_origin,
              size=len(payload), region_filter=region_filter)
    if not topic.startswith("msh/"):
        return ctx
    mesh = None
    try:
        mesh = envelope_info(payload.decode("utf-8"))
    except UnicodeDecodeError:
        pass
    if mesh is None:
        try:
            mesh = decode_envelope_protobuf(payload, psk_map, key_bag)
        except Exception:
            mesh = None
    toks = topic.split("/")
    envelope_topic = any(t in ("e", "c", "json", "map") for t in toks[2:])
    if mesh is None:
        ctx.decoded = not envelope_topic  # stat/… са обикновен текст
        return ctx
    parts = topic_parts(topic)
    node = mesh.get("node_id")
    if isinstance(node, str) and node.startswith("!"):
        try:
            ctx.from_id = int(node[1:], 16)
        except ValueError:
            pass
    to = mesh.get("to")
    ctx.to_id = to if isinstance(to, int) and not isinstance(to, bool) else None
    pid = mesh.get("packet_id")
    ctx.packet_id = int(pid) if isinstance(pid, int) else None
    gw = mesh.get("gateway_id") or parts["node"] or ""
    ctx.gateway_id = gw.lower() if isinstance(gw, str) and gw else None
    ctx.channel = parts["channel"] or mesh.get("channel_id")
    ctx.portnum = mesh.get("portnum_num")
    ctx.hop_start = mesh.get("hop_start")
    ctx.hop_limit = mesh.get("hop_limit")
    ctx.via_mqtt = mesh.get("via_mqtt")
    ctx.bitfield = mesh.get("bitfield")
    ctx.pki = bool(mesh.get("pki"))
    ctx.rx_time = mesh.get("rx_time")
    if mesh.get("size") is not None:
        ctx.size = mesh["size"]
    return ctx


# --- защити -----------------------------------------------------------------

class Guard:
    name = ""
    defaults: dict = {}
    # нова защита → monitor по подразбиране за вече съществуващи мостове
    legacy_mode = "monitor"
    stateful = False

    def __init__(self, params: dict | None = None, shared: "Shared | None" = None):
        self.shared = shared
        self.params = {**self.defaults, **(params or {})}

    def check(self, ctx: Ctx) -> Verdict:  # pragma: no cover - абстрактно
        raise NotImplementedError

    def commit(self, ctx: Ctx) -> None:
        """Съобщението мина всички защити (след решението)."""

    def update_params(self, params: dict) -> None:
        self.params = {**self.defaults, **(params or {})}


class Echo(Guard):
    name = "echo"
    legacy_mode = "enforce"

    def check(self, ctx):
        if ctx.mg_origin:
            return Verdict(BLOCK, f"mg_origin: {ctx.mg_origin}")
        return OK


class SameBridgeDup(Guard):
    name = "same_bridge_dup"
    defaults = {"ttl_s": 120}
    legacy_mode = "enforce"
    stateful = True

    def __init__(self, params=None, shared=None):
        super().__init__(params, shared)
        self.cache = DedupeCache(ttl_s=float(self.params["ttl_s"]), max_size=8192)

    def update_params(self, params):
        super().update_params(params)
        self.cache.ttl_s = float(self.params["ttl_s"])

    def check(self, ctx):
        if self.cache.seen_recently(self.cache.key(ctx.topic, ctx.payload), ctx.now):
            return Verdict(BLOCK, "дубликат от същия мост (тема, payload)")
        return OK

    def commit(self, ctx):
        self.cache.add(self.cache.key(ctx.topic, ctx.payload), ctx.now)


class CrossBridgeDup(Guard):
    """Копие, което вече е донесено от ДРУГ мост (общ кеш в Shared)."""

    name = "cross_bridge_dup"
    defaults = {"ttl_s": 120}
    legacy_mode = "enforce"
    stateful = True

    def check(self, ctx):
        cache = self.shared.cross
        key = cache.key(ctx.topic, ctx.payload)
        if cache.seen_recently(key, ctx.now):
            owner = self.shared.cross_owner.get(key)
            if owner != ctx.bridge_id:
                return Verdict(BLOCK, "вече донесено от друг мост")
        return OK

    def commit(self, ctx):
        cache = self.shared.cross
        cache.ttl_s = float(self.params["ttl_s"])
        key = cache.key(ctx.topic, ctx.payload)
        owners = self.shared.cross_owner
        if not cache.seen_recently(key, ctx.now):
            owners[key] = ctx.bridge_id
        cache.add(key, ctx.now)
        if len(owners) > 2 * cache.max_size:
            for k in [k for k in owners if k not in cache._seen]:
                del owners[k]


class LoopViaMqtt(Guard):
    name = "loop_via_mqtt"

    def check(self, ctx):
        if ctx.via_mqtt:
            return Verdict(BLOCK, "via_mqtt=true: пакетът вече е минал през MQTT")
        return OK


class OwnGatewayEcho(Guard):
    name = "own_gateway_echo"
    defaults = {"gateway_ids": []}

    def check(self, ctx):
        own = {str(g).lower() for g in self.params.get("gateway_ids") or []}
        if ctx.gateway_id and ctx.gateway_id in own:
            return Verdict(BLOCK, f"наш гейт се връща отвън: {ctx.gateway_id}")
        return OK


class _RateGuard(Guard):
    stateful = True
    defaults = {"per_min": 60}

    def __init__(self, params=None, shared=None):
        super().__init__(params, shared)
        self._lim: dict = {}

    def key_of(self, ctx):
        raise NotImplementedError

    def _limiter(self, key, now):
        lim = self._lim.get(key)
        if lim is None:
            if len(self._lim) > 20000:
                self._prune(now)
            lim = self._lim[key] = SlidingWindowLimiter(int(self.params["per_min"]))
        lim.per_minute = int(self.params["per_min"])
        return lim

    def _prune(self, now):
        for k in [k for k, v in self._lim.items() if not v._events or now - v._events[-1] > 60]:
            del self._lim[k]

    def check(self, ctx):
        key = self.key_of(ctx)
        if key is None:
            return OK
        if not self._limiter(key, ctx.now).has_room(ctx.now):
            return Verdict(BLOCK, f"над {self.params['per_min']}/мин за {self.name.split('_')[1]} {key}")
        return OK

    def commit(self, ctx):
        key = self.key_of(ctx)
        if key is not None:
            self._limiter(key, ctx.now).hit(ctx.now)


class RateBridge(_RateGuard):
    name = "rate_bridge"
    legacy_mode = "enforce"

    def key_of(self, ctx):
        return "*"


class RateGateway(_RateGuard):
    name = "rate_gateway"
    defaults = {"per_min": 120}

    def key_of(self, ctx):
        return ctx.gateway_id


class RateNode(_RateGuard):
    name = "rate_node"
    defaults = {"per_min": 30}

    def key_of(self, ctx):
        return ctx.from_id


class SizeMax(Guard):
    name = "size_max"
    defaults = {"max_bytes": 512}

    def check(self, ctx):
        if ctx.size is not None and ctx.size > int(self.params["max_bytes"]):
            return Verdict(BLOCK, f"размер {ctx.size} > {self.params['max_bytes']} B")
        return OK


def _num_set(values) -> set[int]:
    out: set[int] = set()
    for v in values or []:
        if isinstance(v, int):
            out.add(v)
        elif isinstance(v, str):
            s = v.strip().upper()
            if s.isdigit():
                out.add(int(s))
            elif s in PORTNUM_BY_NAME:
                out.add(PORTNUM_BY_NAME[s])
    return out


class Portnum(Guard):
    name = "portnum"
    defaults = {"allow": [], "deny": []}

    def check(self, ctx):
        if ctx.portnum is None:
            return OK  # неизвестен (криптиран) — не можем да преценим
        deny = _num_set(self.params.get("deny"))
        allow = _num_set(self.params.get("allow"))
        if ctx.portnum in deny:
            return Verdict(BLOCK, f"portnum {ctx.portnum} е в deny")
        if allow and ctx.portnum not in allow:
            return Verdict(BLOCK, f"portnum {ctx.portnum} не е в allow")
        return OK


class Channel(Guard):
    name = "channel"
    defaults = {"allow": [], "deny": []}

    def check(self, ctx):
        if not ctx.channel:
            return OK
        ch = ctx.channel.lower()
        deny = {str(c).lower() for c in self.params.get("deny") or []}
        allow = {str(c).lower() for c in self.params.get("allow") or []}
        if ch in deny:
            return Verdict(BLOCK, f"канал {ctx.channel} е в deny")
        if allow and ch not in allow:
            return Verdict(BLOCK, f"канал {ctx.channel} не е в allow")
        return OK


class Region(Guard):
    """Темата трябва да пасва на region_filter на моста: списък региони през
    запетая (EU_868,EU_433) или MQTT шаблон (msh/EU_868/#)."""

    name = "region"

    def check(self, ctx):
        flt = (ctx.region_filter or "").strip()
        if not flt or not ctx.topic.startswith("msh/"):
            return OK
        for part in (p.strip() for p in flt.split(",") if p.strip()):
            if any(c in part for c in "/+#"):
                if mqtt_match(part, ctx.topic):
                    return OK
            else:
                toks = ctx.topic.split("/")
                if len(toks) > 1 and toks[1].lower() == part.lower():
                    return OK
        return Verdict(BLOCK, f"регионът на темата не пасва на {flt}")


class HopSanity(Guard):
    name = "hop_sanity"
    defaults = {"max_hops": 7}

    def check(self, ctx):
        hs, hl = ctx.hop_start, ctx.hop_limit
        mx = int(self.params["max_hops"])
        if hs is not None and hs > mx:
            return Verdict(BLOCK, f"hop_start {hs} > {mx}")
        if hs and hl is not None and hl > hs:  # hop_start=0 = неизвестно
            return Verdict(BLOCK, f"hop_limit {hl} > hop_start {hs}")
        return OK


class Stale(Guard):
    name = "stale"
    defaults = {"max_age_s": 3600}

    def check(self, ctx):
        if ctx.rx_time and ctx.now - ctx.rx_time > int(self.params["max_age_s"]):
            return Verdict(BLOCK, f"rx_time отпреди {int(ctx.now - ctx.rx_time)} s")
        return OK


class OkToMqtt(Guard):
    """№1: подателят не е разрешил качване в MQTT (Data.bitfield бит 0, fw 2.5+).
    Липсващ bitfield (стар фърмуер / proto3 пропуска 0) → не режем."""

    name = "ok_to_mqtt"

    def check(self, ctx):
        if ctx.bitfield is not None and not (ctx.bitfield & 1):
            return Verdict(BLOCK, "подателят не е разрешил MQTT (ok_to_mqtt=0)")
        return OK


SAMPLE_PORTS = (3, 67)       # POSITION_APP, TELEMETRY_APP


def _region_of(topic: str) -> str:
    toks = (topic or "").split("/")
    return toks[1] if len(toks) > 1 and toks[0] == "msh" else ""


class Sample(Guard):
    """№20: пресяване на публичния поток — 1 от N съобщения по (порт, регион) за ЧУЖДИ нодове
    (по подразбиране позиции и телеметрия). Собствените нодове (own_nodes + общия набор от гейта) минават цели.
    n=1 → пропуска всичко. Броячът напредва при блокирано; при минало — в commit(), така че
    отказ от друга защита не харчи „слота“ (и monitor режимът не брои два пъти)."""

    name = "sample"
    defaults = {"n": 4, "ports": list(SAMPLE_PORTS), "own_nodes": []}
    stateful = True
    MAX_KEYS = 4096

    def __init__(self, params=None, shared=None):
        super().__init__(params, shared)
        self._cnt: dict[tuple, int] = {}
        self._pending: tuple | None = None

    def _own(self, ctx) -> bool:
        if ctx.from_id is None:
            return False
        if self.shared is not None and ctx.from_id in self.shared.own_nodes:
            return True
        return ctx.from_hex in {str(x).lower() for x in self.params.get("own_nodes") or []}

    def check(self, ctx):
        n = int(self.params.get("n") or 1)
        if n <= 1 or ctx.portnum is None or ctx.portnum not in _num_set(self.params.get("ports")) or self._own(ctx):
            return OK
        key = (ctx.portnum, _region_of(ctx.topic))
        c = self._cnt.get(key, 0)
        if c % n == 0:
            self._pending = key
            return OK
        if len(self._cnt) >= self.MAX_KEYS and key not in self._cnt:
            self._cnt.clear()
        self._cnt[key] = c + 1
        return Verdict(BLOCK, f"пресяване 1 от {n}: порт {ctx.portnum}")

    def commit(self, ctx):
        if self._pending is not None:
            self._cnt[self._pending] = self._cnt.get(self._pending, 0) + 1
            self._pending = None


class PkiPrivate(Guard):
    """№27: личните съобщения с PKI не се препращат към публичен мост (метаданни за кой с кого говори).
    Пакетът е непрозрачен — разпознава се по флага pki_encrypted/каналa „PKI“, без разшифроване."""

    name = "pki_private"

    def check(self, ctx):
        if ctx.pki:
            return Verdict(BLOCK, "лично PKI съобщение — не се препраща към публичен мост")
        return OK


class Malformed(Guard):
    name = "malformed"

    def check(self, ctx):
        if not ctx.decoded:
            return Verdict(BLOCK, "декодирането пропадна")
        return OK


# Фиксиран ред на оценяване: евтини/структурни → политика → дубликати → лимити
# (тесният лимит преди широкия — флуден нод не изяжда бюджета на моста).
GUARD_ORDER: list[type[Guard]] = [
    Malformed, Echo, OwnGatewayEcho, LoopViaMqtt, HopSanity, Stale, SizeMax,
    Portnum, OkToMqtt, PkiPrivate, Channel, Region, SameBridgeDup, CrossBridgeDup,
    Sample, RateNode, RateGateway, RateBridge,
]
GUARDS: dict[str, type[Guard]] = {g.name: g for g in GUARD_ORDER}
GUARD_NAMES = [g.name for g in GUARD_ORDER]


def legacy_config(rate_limit_per_min: int = 60) -> dict[str, dict]:
    """Днешното поведение: ехо/дубликати/лимит enforce, всичко ново — monitor."""
    out = {}
    for g in GUARD_ORDER:
        params = dict(g.defaults)
        if g.name == "rate_bridge":
            params["per_min"] = rate_limit_per_min
        out[g.name] = {"enabled": True, "mode": g.legacy_mode, "params": params}
    return out


# Пресети при създаване на мост (guards_preset). Незададените защити
# получават legacy стойностите.
PRESETS: dict[str, dict] = {
    "public_feed_safe": {
        "role": "public_feed",
        "description": "Публичен брокер (mqtt.meshtastic.org и подобни): всичко е enforce — "
                       "ехо, дубликати, via_mqtt, неправилни хопове, остарели, прекалено големи, "
                       "лимити на нод/гейт/мост.",
        "guards": {
            "malformed": {"mode": "enforce"}, "echo": {"mode": "enforce"},
            "own_gateway_echo": {"mode": "enforce"}, "loop_via_mqtt": {"mode": "enforce"},
            "hop_sanity": {"mode": "enforce"}, "ok_to_mqtt": {"mode": "enforce"}, "pki_private": {"mode": "enforce"},
            "stale": {"mode": "enforce", "params": {"max_age_s": 3600}},
            "size_max": {"mode": "enforce", "params": {"max_bytes": 512}},
            "same_bridge_dup": {"mode": "enforce"}, "cross_bridge_dup": {"mode": "enforce"},
            "rate_node": {"mode": "enforce", "params": {"per_min": 20}},
            "rate_gateway": {"mode": "enforce", "params": {"per_min": 60}},
            "rate_bridge": {"mode": "enforce"},
        },
    },
    "peer": {
        "role": "peer",
        "description": "Доверен партньор (друг наш MeshGate): само защити срещу цикли и "
                       "счупени пакети са enforce; лимитите са широки и в monitor.",
        "guards": {
            "malformed": {"mode": "enforce"}, "echo": {"mode": "enforce"},
            "own_gateway_echo": {"mode": "enforce"}, "loop_via_mqtt": {"mode": "enforce"},
            "same_bridge_dup": {"mode": "enforce"}, "cross_bridge_dup": {"mode": "enforce"},
            "rate_bridge": {"mode": "monitor", "params": {"per_min": 600}},
            "rate_gateway": {"mode": "monitor", "params": {"per_min": 300}},
            "rate_node": {"mode": "monitor", "params": {"per_min": 60}},
        },
    },
    "lab": {
        "role": "lab",
        "description": "Лаборатория: само ехо и дубликатите са enforce (да не светне цикъл), "
                       "всичко останало е monitor — виждаш какво щеше да се спре.",
        "guards": {
            "echo": {"mode": "enforce"}, "same_bridge_dup": {"mode": "enforce"},
            "cross_bridge_dup": {"mode": "enforce"},
            "rate_bridge": {"mode": "monitor", "params": {"per_min": 1000}},
        },
    },
}


def preset_config(preset: str | None, rate_limit_per_min: int = 60) -> dict[str, dict]:
    cfg = legacy_config(rate_limit_per_min)
    if not preset:
        return cfg
    for name, over in PRESETS[preset]["guards"].items():
        cur = cfg[name]
        cur["mode"] = over.get("mode", cur["mode"])
        cur["params"] = {**cur["params"], **over.get("params", {})}
    return cfg


def validate_params(guard: str, params: dict) -> str | None:
    """Връща текст на грешка или None."""
    cls = GUARDS[guard]
    if not isinstance(params, dict):
        return "params трябва да е обект"
    unknown = set(params) - set(cls.defaults)
    if unknown:
        return f"непознати параметри: {', '.join(sorted(unknown))}"
    for k, v in params.items():
        d = cls.defaults[k]
        if isinstance(d, list):
            if not isinstance(v, list) or len(v) > 500:
                return f"{k}: списък (до 500)"
        elif isinstance(d, int):
            if isinstance(v, bool) or not isinstance(v, int) or v < 1 or v > 10_000_000:
                return f"{k}: цяло число ≥ 1"
    return None


# --- набор защити на един мост ---------------------------------------------

@dataclass
class Shared:
    """Състояние, общо за всички мостове (кръстосан дедуп)."""

    cross: DedupeCache = field(default_factory=lambda: DedupeCache(ttl_s=120.0, max_size=16384))
    cross_owner: dict = field(default_factory=dict)
    own_nodes: set = field(default_factory=set)      # №20: числови id на собствените нодове (за Sample)


@dataclass
class Hit:
    guard: str
    verdict: str   # BLOCK | WOULD_BLOCK
    reason: str


@dataclass
class Result:
    blocked_by: str | None = None
    reason: str = ""
    passes: list[str] = field(default_factory=list)   # оценени и минали
    hits: list[Hit] = field(default_factory=list)     # block + would_block

    @property
    def blocked(self) -> bool:
        return self.blocked_by is not None


class GuardSet:
    def __init__(self, bridge_id: str, shared: Shared, config: dict[str, dict]):
        self.bridge_id = bridge_id
        self.shared = shared
        self.config: dict[str, dict] = {}
        self.guards: dict[str, Guard] = {}
        for name in GUARD_NAMES:
            self.set(name, config.get(name) or legacy_config()[name])

    def set(self, name: str, cfg: dict) -> None:
        cfg = {"enabled": bool(cfg.get("enabled", True)),
               "mode": cfg.get("mode", "monitor"),
               "params": dict(cfg.get("params") or {})}
        self.config[name] = cfg
        g = self.guards.get(name)
        if g is None:
            self.guards[name] = GUARDS[name](cfg["params"], self.shared)
        else:
            g.update_params(cfg["params"])

    def evaluate(self, ctx: Ctx, commit: bool = True) -> Result:
        """commit=False: само проверка; състоянието (дубликати/лимити) се
        записва с отделно `commit(ctx)` — Ф4: съобщение, отказано от филтър,
        не бива да харчи бюджет/дедуп (копието от друг мост трябва да мине)."""
        res = Result()
        for name in GUARD_NAMES:
            cfg = self.config[name]
            if not cfg["enabled"]:
                continue
            v = self.guards[name].check(ctx)
            if v.action == PASS:
                res.passes.append(name)
                continue
            if cfg["mode"] == "enforce":
                res.hits.append(Hit(name, BLOCK, v.reason))
                res.blocked_by, res.reason = name, v.reason
                return res
            res.hits.append(Hit(name, WOULD_BLOCK, v.reason))
        if commit:
            self.commit(ctx)
        return res

    def commit(self, ctx: Ctx) -> None:
        for name in GUARD_NAMES:
            if self.config[name]["enabled"]:
                self.guards[name].commit(ctx)
