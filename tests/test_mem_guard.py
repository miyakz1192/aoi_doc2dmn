"""評価を流す前の空きメモリの事前チェックの単体テスト。

2026年11月30日、32b と 14b が同時に載って約51 GB になり、VM ホストの OOM killer に
VM を落とされた。その再発を防ぐための歯止めを確かめる。

| 確かめること |
| --- |
| 空きが要る分以上なら通る |
| 空きが足りなければ `NotEnoughMemory` で止まる(評価を流さない) |
| 止まるときの文に、ほかに載っているモデルを降ろす助言が入る |
| モデルの大きさや空きが分からないときは止めない(`checked: False`) |
| 24 GiB の VM では 14b は通り、32b は止まる(2026年12月1日の割り当て) |
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.common import mem_guard  # noqa: E402

GIB = 1024**3


def _patch(monkeypatch, *, size, available, loaded=()):
    monkeypatch.setattr(mem_guard, "model_size_bytes", lambda m, b: size)
    monkeypatch.setattr(mem_guard, "mem_available_bytes", lambda *a, **k: available)
    monkeypatch.setattr(mem_guard, "loaded_models", lambda b: list(loaded))


def test_passes_when_enough(monkeypatch):
    _patch(monkeypatch, size=9 * GIB, available=20 * GIB)
    info = mem_guard.check("qwen2.5:14b-instruct", verbose=False)
    assert info["checked"] is True
    assert info["required_bytes"] == int(9 * GIB * 1.3) + 2 * GIB


def test_stops_when_short(monkeypatch):
    _patch(monkeypatch, size=19 * GIB, available=20 * GIB)
    with pytest.raises(mem_guard.NotEnoughMemory) as excinfo:
        mem_guard.check("qwen2.5:32b-instruct", verbose=False)
    assert "32b" in str(excinfo.value)


def test_message_suggests_stopping_other_models(monkeypatch):
    _patch(
        monkeypatch,
        size=19 * GIB,
        available=10 * GIB,
        loaded=[("qwen2.5:14b-instruct", 16 * GIB)],
    )
    with pytest.raises(mem_guard.NotEnoughMemory) as excinfo:
        mem_guard.check("qwen2.5:32b-instruct", verbose=False)
    assert "ollama stop" in str(excinfo.value)
    assert "qwen2.5:14b-instruct" in str(excinfo.value)


@pytest.mark.parametrize("size,available", [(None, 20 * GIB), (9 * GIB, None)])
def test_unknown_values_do_not_stop(monkeypatch, size, available):
    _patch(monkeypatch, size=size, available=available)
    info = mem_guard.check("qwen2.5:14b-instruct", verbose=False)
    assert info["checked"] is False


def test_vm_24gib_passes_14b_and_stops_32b(monkeypatch):
    """24 GiB の VM(ゲストの空きは実測で約21 GiB)での振る舞い。"""
    available = 21 * GIB
    _patch(monkeypatch, size=9 * GIB, available=available)
    assert mem_guard.check(verbose=False)["checked"] is True
    _patch(monkeypatch, size=19 * GIB, available=available)
    with pytest.raises(mem_guard.NotEnoughMemory):
        mem_guard.check(verbose=False)
