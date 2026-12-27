"""Генерира apps/web/src/core/nameWords.ts от app/names_words.py (един източник)."""
import json
import pathlib
import sys

root = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from app import names_words as w  # noqa: E402

out = pathlib.Path(__file__).resolve().parents[2] / "web" / "src" / "core" / "nameWords.ts"
lines = ["/* ГЕНЕРИРАН от apps/api/tools/gen_name_words.py — не редактирай на ръка.",
         " * Временни имена от две думи; същите списъци и хеш като apps/api/app/names_words.py. */"]
for k in ("ADJ_BG", "NOUN_BG", "ADJ_EN", "NOUN_EN"):
    lines.append(f"export const {k}: readonly string[] = {json.dumps(list(getattr(w, k)), ensure_ascii=False)}")
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print("written", out)
