"""№35 (ADR-014): билет за общ вход."""
import pytest

from app import ticket as tk

M = "master-secret"


def test_roundtrip_and_offline_verify_with_audience_key():
    t = tk.issue(M, "ivan", "operator", "mesheye", ttl=60, now=1000)
    p = tk.verify(t, tk.audience_key(M, "mesheye"), "mesheye", now=1010)
    assert p["sub"] == "ivan" and p["role"] == "operator" and p["exp"] == 1060


def test_other_product_key_rejected():
    t = tk.issue(M, "ivan", "admin", "mesheye", now=1000)
    with pytest.raises(tk.TicketError):
        tk.verify(t, tk.audience_key(M, "meshcontrol"), "meshcontrol", now=1001)


def test_expired_wrong_aud_tampered():
    t = tk.issue(M, "a", "viewer", "vigito", ttl=10, now=1000)
    k = tk.audience_key(M, "vigito")
    with pytest.raises(tk.TicketError, match="изтекъл"):
        tk.verify(t, k, "vigito", now=1011)
    with pytest.raises(tk.TicketError):
        tk.verify(t, k, "mesheye", now=1001)
    v, body, sig = t.split(".")
    with pytest.raises(tk.TicketError):
        tk.verify(f"{v}.{body[:-2]}xx.{sig}", k, "vigito", now=1001)
    with pytest.raises(tk.TicketError):
        tk.verify("rubbish", k, "vigito", now=1001)


def test_single_use():
    t = tk.issue(M, "a", "viewer", "vigito", now=1000)
    k, seen = tk.audience_key(M, "vigito"), tk.Seen()
    tk.verify(t, k, "vigito", seen, now=1001)
    with pytest.raises(tk.TicketError, match="използван"):
        tk.verify(t, k, "vigito", seen, now=1002)


def test_ttl_capped_and_bad_inputs():
    t = tk.issue(M, "a", "viewer", "vigito", ttl=99999, now=1000)
    assert tk.verify(t, tk.audience_key(M, "vigito"), "vigito", now=1001)["exp"] == 1000 + tk.MAX_TTL_S
    with pytest.raises(tk.TicketError):
        tk.issue(M, "a", "viewer", "evil", now=1)
    with pytest.raises(tk.TicketError):
        tk.issue(M, "a", "root", "vigito", now=1)


def test_seen_full_refuses_instead_of_forgetting():
    """QA 16.11: при пълна памет Seen чистеше всичко — вече използван билет можеше да мине втори път."""
    seen = tk.Seen(cap=3)
    now = 1000.0
    for i in range(4):
        assert seen.use(f"j{i}", now + 100, now)
    assert seen.use("j-new", now + 100, now) is False        # пълно, всички още живи → отказ
    assert seen.use("j0", now + 100, now) is False            # използваният не е забравен
    assert seen.use("j-new", now + 100, now + 200) is True    # след изтичане мястото се освобождава
