"""評価を流す前の空きメモリの事前チェックの単体テスト。

2026年11月30日、32b と 14b が同時に載って約51 GB になり、VM ホストの OOM killer に
VM を落とされた。その再発を防ぐための歯止めを確かめる。

| 確かめること |
| --- |
| 空きが要る分以上なら通る |
| 空きが足りなければ `NotEnoughMemory` で止まる(評価を流さない) |
| 止まるときの文に、ほかに載っているモデルを降ろす助言が入る |
| モデルの大きさや空きが分からないときは止めない(`checked: False`) |
| ゲスト内の自己規制の上限が効く(割り当てが上限より大きい VM でも守られる) |
| 割り当てが上限より小さければ、割り当てのほうが効く |
| 上限を 0 にすると上限なしになる |
| これから使うモデル以外は先に降ろす(32b と 14b の同時載せを塞ぐ) |
| 62 GiB の VM＋上限 32 GiB では、14b も 19 GB 級も通る(2026年12月3日の現況) |
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.common import mem_guard  # noqa: E402

GIB = 1024**3


def _patch(monkeypatch, *, size, available, loaded=(), total=None, budget=None):
    monkeypatch.setattr(mem_guard, "model_size_bytes", lambda m, b: size)
    monkeypatch.setattr(mem_guard, "mem_available_bytes", lambda *a, **k: available)
    monkeypatch.setattr(mem_guard, "mem_total_bytes", lambda *a, **k: total)
    monkeypatch.setattr(mem_guard, "loaded_models", lambda b: list(loaded))
    monkeypatch.setattr(mem_guard, "release", lambda m=None, b=None: True)
    if budget is None:
        monkeypatch.delenv(mem_guard.BUDGET_ENV, raising=False)
    else:
        monkeypatch.setenv(mem_guard.BUDGET_ENV, str(budget))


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


def test_budget_applies_when_allocation_is_larger(monkeypatch):
    """割り当て 62 GiB・上限 32 GiB。ゲストの空きではなく上限の中の残りで見る。"""
    _patch(monkeypatch, size=19 * GIB, available=60 * GIB, total=62 * GIB, budget=32)
    info = mem_guard.check(verbose=False)
    # 使っている分は 62 - 60 = 2 GiB。上限の中の残りは 30 GiB
    assert info["budget_bytes"] == 32 * GIB
    assert info["usable_bytes"] == 30 * GIB

    # 同じ割り当てでも、上限を 20 GiB にすれば 19 GB 級は止まる
    _patch(monkeypatch, size=19 * GIB, available=60 * GIB, total=62 * GIB, budget=20)
    with pytest.raises(mem_guard.NotEnoughMemory) as excinfo:
        mem_guard.check(verbose=False)
    assert "自己規制の上限" in str(excinfo.value)


def test_allocation_wins_when_smaller_than_budget(monkeypatch):
    """24 GiB の VM では上限(32 GiB)は何もしない。"""
    _patch(monkeypatch, size=9 * GIB, available=21 * GIB, total=24 * GIB, budget=32)
    info = mem_guard.check(verbose=False)
    assert info["budget_bytes"] is None
    assert info["usable_bytes"] == 21 * GIB


def test_budget_zero_means_no_limit(monkeypatch):
    _patch(monkeypatch, size=19 * GIB, available=60 * GIB, total=62 * GIB, budget=0)
    info = mem_guard.check(verbose=False)
    assert info["budget_bytes"] is None
    assert info["usable_bytes"] == 60 * GIB


def test_other_models_are_dropped_first(monkeypatch):
    """OLLAMA_MAX_LOADED_MODELS=1 の代わり。落ちた直接の原因を塞ぐ。"""
    stopped = []
    _patch(
        monkeypatch,
        size=19 * GIB,
        available=60 * GIB,
        total=62 * GIB,
        budget=32,
        loaded=[("qwen2.5:14b-instruct", 16 * GIB)],
    )
    monkeypatch.setattr(
        mem_guard, "release", lambda m=None, b=None: (stopped.append(m), True)[1]
    )
    info = mem_guard.check("qwen2.5:32b-instruct", verbose=False)
    assert stopped == ["qwen2.5:14b-instruct"]
    assert info["dropped"] == ["qwen2.5:14b-instruct"]


def test_vm_62gib_with_32gib_budget_passes_both(monkeypatch):
    """2026年12月3日の現況(割り当て 61.6 GiB・上限 32 GiB)での振る舞い。"""
    total, available = 61.6 * GIB, 60 * GIB
    for size in (9 * GIB, 19 * GIB):
        _patch(monkeypatch, size=size, available=available, total=total, budget=32)
        assert mem_guard.check(verbose=False)["checked"] is True
