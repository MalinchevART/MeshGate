"""python -m app.rescue reset — изгубен телефон и резервни кодове: спасителният вход се настройва отначало.
Пуска се само от човек с достъп до самия компютър (в контейнера на API-то); остава завинаги в одита."""
import asyncio
import sys

from .. import db
from ..security import audit


async def main() -> int:
    if sys.argv[1:] != ["reset"]:
        print("python -m app.rescue reset")
        return 2
    pool = await db.connect()
    try:
        n = await pool.fetchval("WITH d AS (DELETE FROM super_admin RETURNING 1) SELECT count(*) FROM d")
        await audit(pool, None, "super.reset", "super", None, {"removed": n}, reason="команда на самия компютър")
    finally:
        await pool.close()
    print("ok")
    return 0


sys.exit(asyncio.run(main()))
