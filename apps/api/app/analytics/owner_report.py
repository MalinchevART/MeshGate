"""№23: отчет за собственика на лошо настроен гейт — готов текст BG/EN с доказателства и стъпки за поправка.
Само за копиране: нищо не се изпраща автоматично. Чиста логика (без I/O) — unit тестове.
Стъпките са общи препоръки за Meshtastic MQTT; не твърдят конкретни имена на настройки, които не са проверени
в източник — собственикът трябва да ги сверени със собствената си версия на фърмуера."""
from __future__ import annotations

LANGS = ("bg", "en")

T = {
    "bg": {
        "subject": "Възможен проблем с настройката на гейта {gw}",
        "hello": "Здравей,",
        "intro": "Гейтът ти {gw} се чува от нашата мрежа ({inst}) и през последните ~{win} мин показва признаци, че може да е "
                 "зле настроен. Това не е упрек — често е една настройка, а поправката облекчава и теб, и мрежата.",
        "seen": "Какво виждаме (наблюдавано от {first} до {last}, {n} пакета):",
        "fix": "Какво да провериш (по реда на вероятност):",
        "caveat": "Имената на настройките се различават между версиите на фърмуера — сверѝ ги с документацията на твоята версия.",
        "bye": "Ако е нарочно така — игнорирай това съобщение. Благодаря, че пазиш мрежата чиста!",
        "ev": {
            "via_mqtt": "{share}% от пакетите ти са през MQTT ({n} пакета) — качваш обратно чужди пакети (re-uplink).",
            "regions": "Публикуваш в {k} региона: {regions}.",
            "channel": "Каналът в темата не съвпада с канала в плика при {n} пакета (напр. {ex}).",
            "loop": "{n} пакета пристигат повторно от същото ухо (цикъл).",
            "clock": "Часовникът ти е изместен с около {m} мин.",
            "no_hop": "{share}% от пакетите ти нямат hop_start (стар фърмуер).",
        },
        "steps": {
            "via_mqtt": "Не качвай обратно в MQTT пакети, получени през MQTT: ако един и същ канал има и качване (uplink), и теглене (downlink) от публичен брокер, изключи едното.",
            "regions": "Остави един корен на темата за региона на радиото ти; не публикувай в чужди региони.",
            "channel": "Провери дали името на канала е еднакво на възела и в MQTT настройките (малки/големи букви, интервали).",
            "loop": "Провери дали два клиента не ползват един и същ идентификатор на гейта и дали няма мост, който връща пакетите обратно.",
            "clock": "Включи синхронизация на времето (GPS или NTP) — часовник с голямо отклонение обърква дубликатите.",
            "no_hop": "Обнови фърмуера до поддържана версия.",
        },
    },
    "en": {
        "subject": "Possible configuration problem on gateway {gw}",
        "hello": "Hello,",
        "intro": "Your gateway {gw} is heard by our network ({inst}) and over the last ~{win} min it shows signs of being "
                 "misconfigured. This is not a reproach — it is often a single setting, and fixing it helps you and the network.",
        "seen": "What we see (observed from {first} to {last}, {n} packets):",
        "fix": "What to check (most likely first):",
        "caveat": "Setting names differ between firmware versions — check them against the documentation for your version.",
        "bye": "If this is intentional, please ignore this message. Thank you for keeping the mesh clean!",
        "ev": {
            "via_mqtt": "{share}% of your packets are via MQTT ({n} packets) — you upload other people's packets back (re-uplink).",
            "regions": "You publish to {k} regions: {regions}.",
            "channel": "The channel in the topic differs from the channel in the envelope for {n} packets (e.g. {ex}).",
            "loop": "{n} packets arrive again from the same ear (a loop).",
            "clock": "Your clock is off by about {m} min.",
            "no_hop": "{share}% of your packets have no hop_start (old firmware).",
        },
        "steps": {
            "via_mqtt": "Do not upload packets that arrived via MQTT back to MQTT: if the same channel has both uplink and downlink to a public broker, turn one off.",
            "regions": "Keep a single topic root for your radio's region; do not publish to foreign regions.",
            "channel": "Check that the channel name is identical on the node and in the MQTT settings (case, spaces).",
            "loop": "Check that two clients do not share the same gateway identity and that no bridge sends packets back.",
            "clock": "Enable time sync (GPS or NTP) — a badly off clock confuses duplicate detection.",
            "no_hop": "Update the firmware to a supported version.",
        },
    },
}
ORDER = ("loop", "via_mqtt", "channel", "regions", "clock", "no_hop")


def _ev(lang: str, r: dict) -> str:
    c = r.get("code")
    tpl = T[lang]["ev"].get(c)
    if not tpl:
        return str(r.get("text") or c)
    return tpl.format(share=round(float(r.get("share", 0)) * 100), n=r.get("n", ""), k=len(r.get("regions") or []),
                      regions=", ".join((r.get("regions") or [])[:6]), ex=", ".join((r.get("examples") or [])[:2]) or "—",
                      m=round(float(r.get("median_skew_s", 0)) / 60))


def build(anomaly: dict, gateway_name: str, lang: str = "bg", instance: str = "MeshGate", fmt_time=lambda x: str(x)) -> dict:
    """anomaly: {kind, subject, window_s, details{reasons,packets}, first_ts, last_ts}. ValueError за чужд вид."""
    if lang not in LANGS:
        raise ValueError("lang")
    if anomaly.get("kind") != "misconfig_gw":
        raise ValueError("kind")
    L = T[lang]
    reasons = sorted((anomaly.get("details") or {}).get("reasons") or [],
                     key=lambda r: ORDER.index(r.get("code")) if r.get("code") in ORDER else len(ORDER))
    gw = f"{gateway_name} ({anomaly['subject']})" if gateway_name and gateway_name != anomaly["subject"] else anomaly["subject"]
    evidence = [_ev(lang, r) for r in reasons]
    steps = [L["steps"][r["code"]] for r in reasons if r.get("code") in L["steps"]]
    n = (anomaly.get("details") or {}).get("packets", "")
    lines = [L["hello"], "", L["intro"].format(gw=gw, inst=instance, win=round(int(anomaly.get("window_s") or 0) / 60)), "",
             L["seen"].format(first=fmt_time(anomaly.get("first_ts")), last=fmt_time(anomaly.get("last_ts")), n=n)]
    lines += [f"  - {e}" for e in evidence]
    lines += ["", L["fix"]]
    lines += [f"  {i}. {s}" for i, s in enumerate(steps, 1)]
    lines += ["", L["caveat"], "", L["bye"]]
    return {"lang": lang, "subject": L["subject"].format(gw=gw), "text": "\n".join(lines), "evidence": evidence, "steps": steps}
