"""Ф4: общият „mesh match" — едни и същи полета за FilterRule.match и за
routing `Conditions.mesh`. Без I/O.

Празно/липсващо поле = wildcard. Всички зададени полета са AND. Съвпадение
по поле, което пакетът няма (None), е „не пасва" — правило за канал не хваща
пакет с неизвестен канал."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator

from ..bridge.rules import mqtt_match
from ..ingest.mesh_decode import PORTNUM_ENUM

SOURCE_KINDS = ("direct", "bridge", "iot")
BROADCAST = 0xFFFFFFFF
_PORTNUM_BY_NAME = {v: k for k, v in PORTNUM_ENUM.items()}
_HEX_RE = re.compile(r"^!?[0-9a-fA-F]{1,8}$")


def parse_node(v) -> int:
    """'!abcd1234' | 'abcd1234' | int | 'broadcast' → uint32."""
    if isinstance(v, bool):
        raise ValueError(f"невалиден номер на възел: {v!r}")
    if isinstance(v, int):
        if 0 <= v <= BROADCAST:
            return v
        raise ValueError(f"номерът на възел е извън 0..4294967295: {v}")
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("broadcast", "^all"):
            return BROADCAST
        if _HEX_RE.match(s):
            return int(s.lstrip("!"), 16)
    raise ValueError(f"невалиден възел {v!r} (очаква се !xxxxxxxx)")


def parse_portnum(v) -> int:
    if isinstance(v, bool):
        raise ValueError(f"невалиден portnum: {v!r}")
    if isinstance(v, int):
        if 0 <= v < 512:
            return v
        raise ValueError(f"portnum извън 0..511: {v}")
    if isinstance(v, str):
        s = v.strip().upper()
        if s in _PORTNUM_BY_NAME:
            return _PORTNUM_BY_NAME[s]
        if s + "_APP" in _PORTNUM_BY_NAME:
            return _PORTNUM_BY_NAME[s + "_APP"]
        if s.isdigit():
            return parse_portnum(int(s))
    raise ValueError(f"непознат portnum {v!r}")


@dataclass
class PolicyCtx:
    """Атрибуцията на един пакет — входът на match-а."""

    bridge_id: str | None = None      # None = директен гейт
    gateway_id: str | None = None
    channel: str | None = None
    portnum: int | None = None
    from_node: int | None = None
    to: int | None = None
    hops: int | None = None           # hop_start - hop_limit (None = неизвестно)
    size: int | None = None
    source_kind: str | None = None    # direct | bridge | iot
    topic: str | None = None
    now: float = 0.0
    src_zone: str | None = None       # ФZ: зона на източника (classify)
    dst_zone: str | None = None       # ФZ: накъде тече (namespace/дестинация)
    packet_id: int | None = None      # №9: rate брои пакети (подател, id), не уши
    gw_score: int | None = None       # №10: оценка 0–100 на гейта (None = още няма)
    username: str | None = None       # етап 4: MQTT потребителят, който е публикувал (личен акаунт)


def hops_of(hop_start, hop_limit) -> int | None:
    """hop_start=0 е „неизвестно" (по proto), както и липсващите стойности."""
    if isinstance(hop_start, int) and isinstance(hop_limit, int) and hop_start > 0 \
            and hop_limit <= hop_start:
        return hop_start - hop_limit
    return None


class MeshMatch(BaseModel):
    bridge_ids: list[str] = Field(default_factory=list, max_length=512)  # 'direct' = без мост
    gateway_ids: list[str] = Field(default_factory=list, max_length=4096)  # етап 3: фабричните са по ниво
    # етап 4: локален мост = личен MQTT акаунт; правилото хваща само каквото е публикувал той
    usernames: list[str] = Field(default_factory=list, max_length=1024)
    # етап 7: „не от тези потребители“ — радиото зад локален мост (MeshControl…) е гейт на общ акаунт
    # по темата, но пакетите му идват с личния акаунт на моста; правилата за гейтове не го засягат
    usernames_not: list[str] = Field(default_factory=list, max_length=1024)
    channels: list[str] = Field(default_factory=list, max_length=64)
    # етап 3: „канал, който НЕ е сред тези“ (непознат канал); пакет без канал не пасва
    channels_not: list[str] = Field(default_factory=list, max_length=2048)
    # етап 7: пакет БЕЗ канал също пасва на channels_not (правилата навън „само списък 1“ — без канал не е разрешен)
    nochan: bool = False
    portnums: list[int] = Field(default_factory=list, max_length=64)
    from_nodes: list[int] = Field(default_factory=list, max_length=512)
    to: int | None = None
    min_hops: int | None = Field(default=None, ge=0, le=15)
    max_hops: int | None = Field(default=None, ge=0, le=15)
    size_gt: int | None = Field(default=None, ge=0, le=100000)
    source_kind: str | None = None
    topics: list[str] = Field(default_factory=list, max_length=32)       # MQTT шаблони (egress)
    src_zones: list[str] = Field(default_factory=list, max_length=32)    # ФZ: 'bridge:*' и др. (fnmatch)
    dst_zones: list[str] = Field(default_factory=list, max_length=512)   # етап 7: профил навън носи много мостове
    gw_score_lt: int | None = Field(default=None, ge=0, le=101)   # №10: оценка на гейта < N
    gw_score_gt: int | None = Field(default=None, ge=-1, le=100)  # №10: оценка на гейта > N

    @field_validator("portnums", mode="before")
    @classmethod
    def _portnums(cls, v):
        return [parse_portnum(x) for x in (v or [])]

    @field_validator("from_nodes", mode="before")
    @classmethod
    def _from(cls, v):
        return [parse_node(x) for x in (v or [])]

    @field_validator("to", mode="before")
    @classmethod
    def _to(cls, v):
        return None if v in (None, "") else parse_node(v)

    @field_validator("gateway_ids", mode="before")
    @classmethod
    def _gw(cls, v):
        out = []
        for x in v or []:
            if not isinstance(x, str) or not x.strip():
                raise ValueError(f"невалиден гейт {x!r}")
            out.append(x.strip().lower())
        return out

    @field_validator("bridge_ids", "usernames", "usernames_not", "channels", "channels_not", "topics", "src_zones", "dst_zones",
                     mode="before")
    @classmethod
    def _strs(cls, v):
        out = []
        for x in v or []:
            if not isinstance(x, str) or not x.strip():
                raise ValueError(f"невалидна стойност {x!r}")
            out.append(x.strip())
        return out

    @field_validator("source_kind")
    @classmethod
    def _sk(cls, v):
        if v not in (None, *SOURCE_KINDS):
            raise ValueError(f"source_kind трябва да е един от {', '.join(SOURCE_KINDS)}")
        return v

    @model_validator(mode="after")
    def _hops(self):
        if self.min_hops is not None and self.max_hops is not None and self.min_hops > self.max_hops:
            raise ValueError("min_hops не може да е по-голям от max_hops")
        return self

    _gw_set: frozenset = PrivateAttr(default=frozenset())
    _br_set: frozenset = PrivateAttr(default=frozenset())
    _cn_set: frozenset = PrivateAttr(default=frozenset())
    _us_set: frozenset = PrivateAttr(default=frozenset())
    _usn_set: frozenset = PrivateAttr(default=frozenset())

    def model_post_init(self, __context) -> None:
        # фабричните правила носят стотици гейтове — проверка по множество, не по списък
        self._gw_set = frozenset(self.gateway_ids)
        self._br_set = frozenset(self.bridge_ids)
        self._cn_set = frozenset(self.channels_not)
        self._us_set = frozenset(self.usernames)
        self._usn_set = frozenset(self.usernames_not)

    def is_empty(self) -> bool:
        return not any((self.bridge_ids, self.gateway_ids, self.usernames, self.usernames_not, self.channels, self.channels_not, self.portnums,
                        self.from_nodes, self.to is not None, self.min_hops is not None,
                        self.max_hops is not None, self.size_gt is not None,
                        self.source_kind, self.topics, self.src_zones, self.dst_zones,
                        self.gw_score_lt is not None, self.gw_score_gt is not None))

    def matches(self, c: PolicyCtx) -> bool:
        if self.bridge_ids:
            b = c.bridge_id or "direct"
            if b not in self._br_set:
                return False
        if self.gateway_ids and (c.gateway_id or "").lower() not in self._gw_set:
            return False
        if self.usernames and (c.username is None or c.username not in self._us_set):
            return False
        if self.usernames_not and c.username is not None and c.username in self._usn_set:
            return False
        if self.channels and c.channel not in self.channels:
            return False
        if self.channels_not and (c.channel in self._cn_set if c.channel is not None else not self.nochan):
            return False
        if self.portnums and c.portnum not in self.portnums:
            return False
        if self.from_nodes and c.from_node not in self.from_nodes:
            return False
        if self.to is not None and c.to != self.to:
            return False
        if self.min_hops is not None and (c.hops is None or c.hops < self.min_hops):
            return False
        if self.max_hops is not None and (c.hops is None or c.hops > self.max_hops):
            return False
        if self.size_gt is not None and (c.size is None or c.size <= self.size_gt):
            return False
        if self.source_kind and c.source_kind != self.source_kind:
            return False
        if self.gw_score_lt is not None and (c.gw_score is None or c.gw_score >= self.gw_score_lt):
            return False   # няма оценка (малко данни) → не пасва: не пресяваме на сляпо
        if self.gw_score_gt is not None and (c.gw_score is None or c.gw_score <= self.gw_score_gt):
            return False
        if self.topics and not (c.topic and any(mqtt_match(p, c.topic) for p in self.topics)):
            return False
        if self.src_zones and not (c.src_zone and any(
                fnmatch.fnmatchcase(c.src_zone, p) for p in self.src_zones)):
            return False
        if self.dst_zones and not (c.dst_zone and any(
                fnmatch.fnmatchcase(c.dst_zone, p) for p in self.dst_zones)):
            return False
        return True


def parse_match(raw: dict | None) -> MeshMatch:
    """dict → MeshMatch; грешката е ValueError с ясно съобщение (→ 422)."""
    from pydantic import ValidationError
    try:
        return MeshMatch.model_validate(raw or {})
    except ValidationError as exc:
        msgs = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e["loc"])
            msgs.append(f"{loc}: {str(e['msg']).removeprefix('Value error, ')}")
        raise ValueError("; ".join(msgs)) from None
