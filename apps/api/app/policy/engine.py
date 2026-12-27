"""Ф4: чист policy engine (без I/O) — правилата FilterRule.

Ред: priority (възходящо), после по ред на създаване; ПЪРВОТО съвпадение е
решаващо. Изключение: `tag` не е терминално (слага етикет и оценката
продължава). Без съвпадение → allow.

Действия:
  allow  — изрично пропуска (терминално);
  deny   — спира (enforce) или само се брои като would_deny (dry_run);
  rate   — до params.per_min пакета/мин минават (терминално allow), над лимита
           действа като deny (enforce) / would_deny (dry_run);
  tag    — params.label се добавя към решението, не спира нищо.

Етапи: edge (ръбът на моста), core (ingest), egress (изходящи публикации —
оценява се с `egress_allows`, не по пакет). Изтекъл (`expires_at`) или
изключен правило не се оценява."""

from __future__ import annotations

import datetime as dt
import functools
import time
from collections import deque
from dataclasses import dataclass, field

from ..automation.cron import parse_window, to_local
from ..bridge.rules import mqtt_match
from .match import MeshMatch, PolicyCtx, parse_match


@functools.lru_cache(maxsize=256)
def _parse_window(expr: str):
    return parse_window(expr)


STAGES = ("edge", "core", "egress")
MODES = ("enforce", "dry_run")
ACTIONS = ("allow", "deny", "rate", "tag")

PASS = "pass"
DENY = "deny"
WOULD_DENY = "would_deny"
TAG = "tag"


@dataclass
class Rule:
    id: str
    name: str
    stage: str
    action: str
    match: MeshMatch
    mode: str = "enforce"
    enabled: bool = True
    priority: int = 100
    params: dict = field(default_factory=dict)
    expires_at: float | None = None   # epoch секунди
    seq: int = 0                      # ред на създаване (равни приоритети)
    window: str | None = None         # №19: cron прозорец (Europe/Sofia); NULL = винаги
    _wm: tuple | None = field(default=None, repr=False, compare=False)   # (минута, резултат)

    def in_window(self, now: float) -> bool:
        if not self.window:
            return True
        minute = int(now // 60)
        wm = self._wm
        if wm is not None and wm[0] == minute:
            return wm[1]
        try:
            ok = _parse_window(self.window).matches(
                to_local(dt.datetime.fromtimestamp(minute * 60, dt.timezone.utc)))
        except Exception:
            ok = True   # повреден израз не бива да спира правило мълчаливо
        self._wm = (minute, ok)
        return ok

    def active(self, now: float) -> bool:
        return self.enabled and (self.expires_at is None or now < self.expires_at) and self.in_window(now)


def validate_rule(stage: str, action: str, mode: str, params: dict, match: dict) -> tuple[MeshMatch, dict]:
    """Валидация на (stage, action, params, match) → (MeshMatch, чисти params).
    ValueError с ясно съобщение при грешка (→ 422)."""
    if stage not in STAGES:
        raise ValueError(f"stage трябва да е един от {', '.join(STAGES)}")
    if action not in ACTIONS:
        raise ValueError(f"action трябва да е един от {', '.join(ACTIONS)}")
    if mode not in MODES:
        raise ValueError(f"mode трябва да е enforce или dry_run")
    m = parse_match(match)
    clean: dict = {}
    if action == "rate":
        pm = (params or {}).get("per_min")
        if isinstance(pm, bool) or not isinstance(pm, int) or not (1 <= pm <= 1_000_000):
            raise ValueError("rate изисква params.per_min (цяло число 1..1000000)")
        clean["per_min"] = pm
        per = (params or {}).get("per")
        if per not in (None, "gateway", "bridge"):
            raise ValueError("rate: params.per е gateway или bridge (отделен лимит за всеки)")
        if per:
            clean["per"] = per
    elif action == "tag":
        lab = (params or {}).get("label")
        if not isinstance(lab, str) or not lab.strip() or len(lab) > 64:
            raise ValueError("tag изисква params.label (1..64 символа)")
        clean["label"] = lab.strip()
    if stage == "egress" and action not in ("allow", "deny"):
        raise ValueError("egress правило е само allow или deny")
    if stage == "egress" and not (m.topics or m.channels):
        raise ValueError("egress правило изисква match.topics или match.channels")
    if action == "allow" and m.is_empty():
        raise ValueError("allow без условия би пуснало всичко — задай поне едно условие")
    if action in ("deny", "rate") and m.is_empty() and stage != "egress":
        raise ValueError(f"{action} без условия би засегнало всичко — задай поне едно условие")
    return m, clean


@dataclass
class Hit:
    rule: Rule
    verdict: str   # pass | deny | would_deny | tag


@dataclass
class Decision:
    blocked: bool = False
    hits: list[Hit] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    @property
    def rule(self) -> Rule | None:
        """Решаващото правило (първото терминално)."""
        for h in self.hits:
            if h.verdict != TAG:
                return h.rule
        return None

    @property
    def verdict(self) -> str:
        for h in self.hits:
            if h.verdict != TAG:
                return h.verdict
        return PASS


ALLOW = Decision()


class PolicyEngine:
    def __init__(self, rules: list[Rule] | None = None):
        self._rate: dict[str, deque] = {}
        self._rate_seen: dict[str, dict] = {}
        self.rules: list[Rule] = []
        self.update(rules or [])

    def update(self, rules: list[Rule]) -> None:
        self.rules = sorted(rules, key=lambda r: (r.priority, r.seq))
        keep = {r.id for r in rules if r.action == "rate"}
        for rid in list(self._rate):
            if rid.split("|", 1)[0] not in keep:
                del self._rate[rid]
                self._rate_seen.pop(rid, None)

    def reset_rate(self, rule_id: str) -> int:
        """Нулира лимита на правилото (всички кофи „<id>|…“). За тестовата мрежа: проверката на лимита
        изчерпва кофата на тестовия гейт и следващите точки биха мерили лимита, а не своето."""
        keys = [k for k in self._rate if k == rule_id or k.startswith(rule_id + "|")]
        for k in keys:
            self._rate.pop(k, None)
            self._rate_seen.pop(k, None)
        return len(keys)

    def evaluate(self, ctx: PolicyCtx, stage: str, now: float | None = None) -> Decision:
        now = now if now is not None else (ctx.now or time.time())
        out: Decision | None = None
        for r in self.rules:
            if r.stage != stage or not r.active(now) or not r.match.matches(ctx):
                continue
            if out is None:
                out = Decision()
            if r.action == "tag":
                out.hits.append(Hit(r, TAG))
                out.tags.append(r.params.get("label", ""))
                continue
            if r.action == "allow":
                out.hits.append(Hit(r, PASS))
                return out
            if r.action == "rate":
                if self._within_rate(r, now, ctx):
                    out.hits.append(Hit(r, PASS))
                    return out
            # deny, или rate над лимита
            if r.mode == "dry_run":
                out.hits.append(Hit(r, WOULD_DENY))
            else:
                out.hits.append(Hit(r, DENY))
                out.blocked = True
            return out
        return out if out is not None else ALLOW

    def _within_rate(self, r: Rule, now: float, ctx: PolicyCtx | None = None) -> bool:
        # етап 3: params.per = gateway|bridge → отделен лимит за всеки гейт/мост (фабричните
        # правила носят много гейтове в едно правило — общ лимит би наказал всички заради един)
        per = r.params.get("per")
        key = r.id
        if per and ctx is not None:
            key = f"{r.id}|{(ctx.gateway_id if per == 'gateway' else ctx.bridge_id) or '-'}"
        dq = self._rate.setdefault(key, deque())
        while dq and dq[0] <= now - 60.0:
            dq.popleft()
        # №9: копията на един пакет (подател, packet_id) от различни гейтове
        # харчат ЕДНА единица — повторението получава същия отговор
        pk = (ctx.from_node, ctx.packet_id) if ctx is not None and ctx.packet_id else None
        seen = self._rate_seen.setdefault(key, {})
        if pk is not None:
            if len(seen) > 4096:
                for k in [k for k, (t, _o) in seen.items() if t <= now - 60.0]:
                    del seen[k]
            prev = seen.get(pk)
            if prev is not None and prev[0] > now - 60.0:
                return prev[1]
        ok = len(dq) < int(r.params.get("per_min", 0))
        if ok:
            dq.append(now)
        if pk is not None:
            seen[pk] = (now, ok)
        return ok


def egress_allows(rules: list[Rule], topic: str, channel: str | None = None,
                  now: float | None = None) -> Rule | None:
    """Downlink firewall: има ли ИЗРИЧНО allow правило (stage=egress, enforce,
    активно), което пасва на темата/канала? Първият deny по приоритет с
    по-нисък номер го надвива. `topic` може да е шаблон с + (проверка при запис)."""
    now = now if now is not None else time.time()
    for r in sorted(rules, key=lambda r: (r.priority, r.seq)):
        if r.stage != "egress" or r.mode != "enforce" or not r.active(now):
            continue
        m = r.match
        ok = True
        if m.topics:
            ok = any(mqtt_match(p, topic) for p in m.topics)
        if ok and m.channels:
            ok = channel is not None and channel in m.channels
        if not ok:
            continue
        return r if r.action == "allow" else None
    return None
