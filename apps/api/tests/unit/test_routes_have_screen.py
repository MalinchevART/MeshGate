"""Всяка промяна, която сървърът приема (POST/PUT/PATCH/DELETE), има екран, който я вика — или е записано защо няма.
Повод: при смяната на облиците формата за нов мост изчезна, а обходът на бутоните не хвана липсващата форма."""
import pathlib
import re

import pytest

WEB = pathlib.Path(__file__).resolve().parents[3] / "web" / "src"

# път → защо няма екран
NO_SCREEN: dict[str, str] = {
    "POST /v1/users": "старият вход; екранът ползва /v1/admin/users",
    "POST /v1/users/{user_id}/password": "старият вход; екранът ползва /v1/admin/users",
    "DELETE /v1/users/{user_id}": "старият вход; екранът ползва /v1/admin/users",
    **{f"{m} /v1/channels/{p}": "същият маршрут като /v1/notifications, който екранът ползва" for m, p in (
        ("PUT", "{channel_id}"), ("DELETE", "{channel_id}"), ("POST", "{channel_id}/enable"), ("POST", "{channel_id}/disable"),
        ("POST", "{channel_id}/test"), ("PUT", "{channel_id}/chats"), ("PUT", "simple/{key}"), ("POST", "simple/{key}/simulate"))},
    "POST /v1/broker/test-publish": "сурова публикация за проверки отвън; извън темите msh/",
    "POST /v1/broker/credentials": "старият вход; екранът ползва /v1/net/accounts („Чий е?“)",
    **{f"POST /v1/core-filters/{{rid}}/{p}": "филтърът е в общия списък на „Филтри“ (/v1/filters)" for p in ("mode", "off")},
    **{f"{m} /v1/known-channels{p}": "старият вход; екранът ползва /v1/net/channels" for m, p in (("POST", ""), ("DELETE", "/{channel}"))},
    "POST /v1/hooks/{hook_id}": "вика го външна програма, с подпис",
    "POST /v1/integration/publish": "вика го външна програма, с токен",
    "POST /v1/admin/backup/mqtt": "вика го програмата за бекъп от друг компютър (tools/desktop/backup)",
    "POST /v1/profiles/validate": "проверка за външни инструменти; екранът прилага готови шаблони",
    "POST /v1/gateways/scores/recompute": "диагностика; смята се само на всеки час",
    "POST /v1/analytics/run": "диагностика; върви само на минута",
    "POST /v1/measure/run": "диагностика; върви само по график",
    **{f"POST /v1/center/deployer/{p}": "вика го инсталаторът на Control Center, не човек" for p in ("heartbeat", "claim", "jobs/{jid}")},
}

# екранът сглобява пътя от части: файл + парчето, което трябва да е в него
BUILT: dict[str, tuple[str, str]] = {
    "POST /v1/endpoints/{endpoint_id}/filters/{rule_id}/off": ("looks/noc/pages/PointFilters.tsx", "`${ep}/${r.id}/off`"),
    **{f"POST /v1/local-bridges/{{endpoint_id}}/account/{p}": ("looks/noc/pages/LocalBridge.tsx", f"'/{p}'") for p in ("apply", "password")},
}


HOLE = "\x00"


def _literals(src: str) -> list[str]:
    """Низовете и шаблоните в кода; ${…} (и с низове вътре) става дупка, а ${ИМЕ} — стойността на константата от файла."""
    consts = dict(re.findall(r"""const (\w+)\s*=\s*['"`](/[^'"`$]*)['"`]""", src))
    out, i, n = [], 0, len(src)
    while i < n:
        q = src[i]
        if q not in "'\"`" or not src.startswith(("/v1/", "/api/v1/", "${"), i + 1):
            i += 1
            continue
        j, buf = i + 1, ""
        while j < n and src[j] != q and src[j] != "\n":
            if q == "`" and src.startswith("${", j):
                d, k = 1, j + 2
                while k < n and d:
                    d += {"{": 1, "}": -1}.get(src[k], 0)
                    k += 1
                buf += consts.get(src[j + 2:k - 1].strip(), HOLE)
                j = k
            else:
                buf += src[j]
                j += 1
        if src.startswith(("' +", "` +", "'+"), j):            # '/v1/x/' + id
            buf += HOLE
        out.append(buf)
        i += 1
    return out


def _patterns() -> list[re.Pattern]:
    out = []
    for root in (WEB, WEB.parents[1] / "center" / "src"):
        for f in root.rglob("*.ts*"):
            if "i18n" in f.parts:
                continue
            for lit in _literals(f.read_text(encoding="utf-8")):
                p = lit.removeprefix("/api").split("?")[0].rstrip("/")
                if p.startswith("/v1/"):
                    out.append(re.compile("[^/]+".join(re.escape(x) for x in p.split(HOLE)) + "$"))
    return out


def test_every_change_has_a_screen():
    if not WEB.exists():
        pytest.skip("няма изходния код на интерфейса (в образа на api)")
    from app.main import app
    pats = _patterns()
    missing = []
    for r in app.routes:
        for method in sorted((getattr(r, "methods", None) or set()) & {"POST", "PUT", "PATCH", "DELETE"}):
            path = r.path
            key = f"{method} {path}"
            if path.startswith("/v1/ext") or key in NO_SCREEN:
                continue
            if key in BUILT:
                f, piece = BUILT[key]
                if piece not in (WEB / f).read_text(encoding="utf-8"):
                    missing.append(key)
                continue
            probe = re.sub(r"\{[^}]+\}", "x1", path).rstrip("/")
            if not any(p.match(probe) for p in pats):
                missing.append(key)
    assert missing == []
    stale = [k for k in [*NO_SCREEN, *BUILT] if not any(k.split(" ", 1)[1] == r.path for r in app.routes)]
    assert stale == []
