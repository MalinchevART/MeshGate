"""„Чий е?“ — от отговора идват нивото, профилът и правата в брокера (чиста логика + прилагане).

  mine    мой            → ниво 1 (bridge 3): чете и пише всички канали
  friend  на приятел     → ниво 3 (bridge 5): списък 1 + 2 веднага, непознат канал спира, има лимит
  unknown непознат       → ниво 4 (bridge 6): чете списък 1, входът минава през опознаването
  public  обществен      → ниво 6: чете САМО списък 1 (каналите с общия ключ), първите часове само слуша

Правата са списък за достъп в EMQX: последното правило е „забрани всичко“, таванът е 100 правила на потребител."""
from __future__ import annotations

import json
import logging

from ..endpoints.local_bridge import CHANNEL_RE, _chan_topics

log = logging.getLogger("meshgate.accounts")

OWNERS = ("mine", "friend", "unknown", "public")
GATEWAY_LEVEL = {"mine": 1, "friend": 3, "unknown": 4, "public": 6}
BRIDGE_LEVEL = {"mine": 3, "friend": 5, "unknown": 6, "public": 6}
MAX_CHANNELS = 12          # 12 канала × 4 теми × (четене + писане) = 96 < 100


def readable(owner: str, list1: list[str], list2: list[str]) -> list[str] | None:
    """Каналите, които акаунтът може да чете и в които може да пише; None = всички."""
    if owner == "mine":
        return None
    chans = list(list1) + ([c for c in list2 if c not in set(list1)] if owner == "friend" else [])
    return [c for c in chans if CHANNEL_RE.match(c)]


def account_acl(owner: str, list1: list[str], list2: list[str]) -> tuple[list[dict], list[str]]:
    """→ (правила, канали, които не се побраха)."""
    chans = readable(owner, list1, list2)
    rules: list[dict] = []
    left: list[str] = []
    if chans is None:
        topics = _chan_topics("+", "#")
        rules += [{"permission": "allow", "action": "all", "topic": t} for t in topics]
    else:
        left, chans = chans[MAX_CHANNELS:], chans[:MAX_CHANNELS]
        for c in chans:
            rules += [{"permission": "allow", "action": "publish", "topic": t} for t in _chan_topics(c, "+")]
            rules += [{"permission": "allow", "action": "subscribe", "topic": t} for t in _chan_topics(c, "#")]
    rules.append({"permission": "deny", "action": "all", "topic": "#"})
    return rules, left


async def lists(conn) -> tuple[list[str], list[str]]:
    rows = await conn.fetch("SELECT channel, list_no FROM known_channels ORDER BY channel")
    return [r["channel"] for r in rows if r["list_no"] == 1], [r["channel"] for r in rows if r["list_no"] != 1]


async def apply_account(pool, adapter, username: str, owner: str) -> list[str]:
    l1, l2 = await lists(pool)
    rules, left = account_acl(owner, l1, l2)
    await adapter.set_acl_rule_list(username, rules)
    topics = sorted({r["topic"] for r in rules if r["permission"] == "allow"})
    await pool.execute("UPDATE mqtt_credentials SET allowed_topics = $2::jsonb WHERE username = $1", username, json.dumps(topics))
    return left


async def resync_accounts(pool, adapter) -> int:
    """След смяна на списък 1 или 2: правата на приятелските, непознатите и обществените акаунти се пренаписват."""
    n = 0
    for r in await pool.fetch("SELECT username, owner FROM mqtt_credentials WHERE kind = 'client'"
                              " AND owner IN ('friend', 'unknown', 'public')"):
        try:
            await apply_account(pool, adapter, r["username"], r["owner"])
            n += 1
        except Exception:      # noqa: BLE001 — един акаунт не спира останалите; следващата смяна го повтаря
            log.exception("акаунт %s: правата не се записаха", r["username"])
    return n
