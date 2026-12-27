"""Модулът channels/ остава самостоятелен: няма внос на нищо от MeshGate и работи, копиран сам."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "app" / "channels"


def test_no_host_imports():
    bad = []
    for f in SRC.glob("*.py"):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.match(r"\s*(from\s+\.\.|import\s+app\b|from\s+app\b)", line):
                bad.append(f"{f.name}:{n}: {line.strip()}")
    assert not bad, bad


def test_public_list_resolves():
    import app.channels as ch
    for name in ch.__all__:
        assert hasattr(ch, name), name


def test_copy_into_empty_dir_and_send(tmp_path):
    shutil.copytree(SRC, tmp_path / "channels", ignore=shutil.ignore_patterns("__pycache__", "*.md"))
    code = (
        f"import sys; sys.path.insert(0, {str(tmp_path)!r})\n"
        "import asyncio, httpx\n"
        "from channels import Outgoing, deliver, runtime, encrypt, decrypt, KINDS\n"
        "runtime.configure(secret_key='k', app_name='Окото')\n"
        "assert decrypt(encrypt({'a': 1})) == {'a': 1} and 'viber' in KINDS\n"
        "got = {}\n"
        "def h(r):\n    got['u'] = str(r.url); return httpx.Response(200, text='ok')\n"
        "async def main():\n"
        "    async with httpx.AsyncClient(transport=httpx.MockTransport(h)) as c:\n"
        "        await deliver(c, 'slack', {'webhook_url': 'https://hooks.slack.com/services/A/B/C'}, Outgoing(message='x'))\n"
        "asyncio.run(main()); print(got['u'])\n")
    r = subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp_path, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "https://hooks.slack.com/services/A/B/C"
