#!/usr/bin/env python3
"""Ф9: снимка на договора /v1/ext/* → docs/api/ext-v1.json (и проверка за счупващи промени).

  python tools/export_openapi.py            # записва docs/api/ext-v1.json от приложението
  python tools/export_openapi.py --check    # сравнява живия договор със снимката; код 1 при разлика,
                                            # като казва кое е СЧУПВАЩО (махнато/променено) и кое — само добавящо
Приложението се зарежда без да стартира (без БД/брокер)."""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))
SNAPSHOT = ROOT / "docs" / "api" / "ext-v1.json"


def live_spec() -> dict:
    from app.ext.openapi import ext_openapi
    from app.main import app
    return json.loads(json.dumps(ext_openapi(app)))


def dumps(spec: dict) -> str:
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _walk(old, new, path, breaking: list, additive: list) -> None:
    """Прост класификатор: махнат ключ/тип/enum-стойност/нов required = счупващо; нов ключ = добавящо."""
    if isinstance(old, dict) and isinstance(new, dict):
        for k in old:
            if k not in new:
                breaking.append(f"махнато: {path}/{k}")
            else:
                _walk(old[k], new[k], f"{path}/{k}", breaking, additive)
        for k in new:
            if k not in old:
                (breaking if k == "required" else additive).append(f"{'нов required' if k == 'required' else 'добавено'}: {path}/{k}")
    elif isinstance(old, list) and isinstance(new, list):
        if path.endswith("/required") or path.endswith("/enum"):
            for v in new:
                if v not in old:
                    (breaking if path.endswith("/required") else additive).append(f"нов запис в {path}: {v}")
            for v in old:
                if v not in new:
                    breaking.append(f"махнат запис от {path}: {v}")
        elif old != new:
            if path.endswith("/parameters"):
                key = lambda p: (p.get("in"), p.get("name"))
                od, nd = {key(p): p for p in old}, {key(p): p for p in new}
                for kk in od:
                    if kk not in nd:
                        breaking.append(f"махнат параметър {kk} от {path}")
                    else:
                        _walk(od[kk], nd[kk], f"{path}[{kk[1]}]", breaking, additive)
                for kk, p in nd.items():
                    if kk not in od:
                        (breaking if p.get("required") else additive).append(f"нов {'ЗАДЪЛЖИТЕЛЕН ' if p.get('required') else ''}параметър {kk} в {path}")
            else:
                breaking.append(f"променен списък: {path}")
    elif old != new:
        (additive if path.split("/")[-1] in ("description", "summary", "title", "x-api-version") else breaking).append(f"променено: {path}")


def diff(old: dict, new: dict) -> tuple[list, list]:
    breaking: list = []
    additive: list = []
    _walk(old, new, "", breaking, additive)
    return breaking, additive


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    spec = live_spec()
    if not args.check:
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(dumps(spec), encoding="utf-8")
        print(f"записано {SNAPSHOT.relative_to(ROOT)} ({len(spec['paths'])} пътя)")
        return 0
    old = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if old == spec:
        print("договорът съвпада със снимката")
        return 0
    breaking, additive = diff(old, spec)
    for b in breaking:
        print("СЧУПВАЩО", b)
    for a in additive:
        print("добавящо ", a)
    print("Добавящо → пусни `python tools/export_openapi.py` и комитни снимката. Счупващо → НЕ в v1 (нов /v2/ext).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
