"""TF-1, VB-1 and the shared rules (M7, STRATEGY_SPECIFICATIONS §1-3, ADR-0012).

Scenarios are synthetic and seeded. Windows are shortened through ``SharedRules``
so a scenario fits in ~100 rows; the production rules are ``SPEC_RULES``.
Nothing here measures profitability.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from growalgo.strategies.base import ExitReason, OpenPosition, Unchecked
from growalgo.strategies.common import (
    SPEC_RULES,
    SharedRules,
    ffill,
    locked_bars,
    next_open,
    regime,
    universe,
)
from growalgo.strategies.market import MarketData, market_data_from_columns
from growalgo.strategies.registry import build as build_strategy
from growalgo.strategies.registry import load_config, parse_config
from growalgo.strategies.tf1 import TF1, TF1Config, TF1Params
from growalgo.strategies.vb1 import VB1, VB1Config, VB1Params
from strategy_fixtures import build, drop_bar, trend, with_cells

ROOT = Path(__file__).resolve().parent.parent
SYMBOLS = ["AAA", "BBB", "CCC", "DDD"]
A = 0  # column of the stock under test

TF_RULES = SharedRules(
    min_history_bars=40,
    turnover_window=5,
    min_median_turnover_inr=1e7,
    ca_review_lookback=40,
    regime_sma=20,
    min_index_members=1,
    atr_window=5,
)
SIGNAL, ENTRY = 60, 61


def market(aaa: np.ndarray, others_daily: float = 0.002) -> np.ndarray:
    cols = [aaa] + [trend(len(aaa), 100.0, others_daily, 0.005, seed=i) for i in (2, 3, 4)]
    return np.column_stack(cols)


def tf_path() -> np.ndarray:
    """Flat around 100, breakout to 110 at row 60, up to 130 by row 70, flat after."""
    p = np.empty(90)
    p[:60] = 100 + 2 * np.sin(np.arange(60) / 3)
    p[60] = 110.0
    p[61:71] = np.linspace(112, 130, 10)
    p[71:] = 130.0
    return p


def tf1(md: MarketData, **params: float) -> TF1:
    cfg = TF1Config(version="1.0.0", params=TF1Params(n_breakout=20, **params))
    return TF1(cfg, md, TF_RULES)


def tf_position(md: MarketData) -> OpenPosition:
    return OpenPosition("tf1", "AAA", md.dates[SIGNAL], md.dates[ENTRY])


def symbols_of(s: TF1 | VB1, t: int) -> list[str]:
    return [c.symbol for c in s.entries(t)]


# --- market panel -------------------------------------------------------------------


def test_panel_from_rows_keeps_eq_only_and_rejects_duplicates() -> None:
    cols: dict[str, list[object]] = {
        "trade_date": ["2026-12-09", "2026-12-09", "2026-12-10"],
        "symbol": ["X", "X", "X"],
        "series": ["EQ", "BE", "EQ"],
        "ca_review": [False, True, False],
    }
    for name in ("open", "high", "low", "close", "volume", "turnover_inr"):
        cols[name] = [10.0, 99.0, 11.0]
        cols[f"adj_{name}"] = [5.0, 99.0, 11.0]
    md = market_data_from_columns(cols)  # type: ignore[arg-type]
    assert md.close[:, 0].tolist() == [10.0, 11.0] and md.adj_close[:, 0].tolist() == [5.0, 11.0]
    assert not md.ca_review.any()
    cols["series"] = ["EQ", "EQ", "EQ"]
    with pytest.raises(ValueError, match="duplicate"):
        market_data_from_columns(cols)  # type: ignore[arg-type]


def test_truncate_is_what_was_known_at_that_close() -> None:
    md = build(market(tf_path()), SYMBOLS)
    cut = md.truncate(SIGNAL)
    assert len(cut.dates) == SIGNAL + 1 and cut.close.shape == (SIGNAL + 1, 4)


# --- shared rules ------------------------------------------------------------------


def test_ffill_is_causal_and_leaves_leading_gaps() -> None:
    x = np.array([[np.nan, 1.0], [2.0, np.nan], [np.nan, np.nan], [3.0, 4.0]])
    assert np.array_equal(
        ffill(x), np.array([[np.nan, 1.0], [2.0, 1.0], [2.0, 1.0], [3.0, 4.0]]), equal_nan=True
    )


def test_universe_rules_each_exclude() -> None:
    base = build(market(tf_path()), SYMBOLS)
    assert universe(base, TF_RULES)[SIGNAL, A]
    assert not universe(base, TF_RULES)[TF_RULES.min_history_bars - 2, A]  # too little history
    cheap = build(market(tf_path() * 0.4), SYMBOLS)  # raw close ~44 < 50
    assert not universe(cheap, TF_RULES)[SIGNAL, A]
    thin = build(market(tf_path()), SYMBOLS, volume=1e4)  # turnover ~Rs 10 lakh
    assert not universe(thin, TF_RULES)[SIGNAL, A]
    gap = drop_bar(base, SIGNAL - 2, A)
    assert not universe(gap, TF_RULES)[SIGNAL, A]  # missing day in the turnover window
    recent = with_cells(base, ca_review=((SIGNAL - 10, A), True))
    assert not universe(recent, TF_RULES)[SIGNAL, A]
    old = with_cells(base, ca_review=((SIGNAL - 45, A), True))  # outside the 40-bar lookback
    assert universe(old, TF_RULES)[SIGNAL, A]


def test_regime_follows_the_equal_weight_index() -> None:
    up = regime(build(market(tf_path(), 0.002), SYMBOLS), TF_RULES)
    down = regime(build(market(tf_path(), -0.004), SYMBOLS), TF_RULES)
    assert up.on[SIGNAL] and not down.on[SIGNAL]
    assert not up.on[: TF_RULES.regime_sma - 1].any()  # warm-up: no entries
    assert up.members[0] == 0 and up.members[SIGNAL] == 4


def test_regime_needs_enough_index_members() -> None:
    md = build(market(tf_path()), SYMBOLS)
    rules = SharedRules(
        min_history_bars=40,
        turnover_window=5,
        min_median_turnover_inr=1e7,
        ca_review_lookback=40,
        regime_sma=20,
        min_index_members=5,
        atr_window=5,
    )
    assert not regime(md, rules).on.any()


def test_regime_ignores_returns_across_unresolved_corporate_actions() -> None:
    md = build(market(tf_path()), SYMBOLS)
    broken = with_cells(md, adj_close=((50, 1), 20.0), ca_review=((50, 1), True))
    assert regime(broken, TF_RULES).members[50] == 3


def test_locked_bar_detection() -> None:
    md = build(market(tf_path()), SYMBOLS)
    md = with_cells(
        md, open=((5, A), 7.0), high=((5, A), 7.0), low=((5, A), 7.0), close=((5, A), 7.0)
    )
    assert locked_bars(md)[5, A] and not locked_bars(md)[6, A]


def test_spec_rules_match_the_approved_specification() -> None:
    r = SPEC_RULES
    assert (r.min_history_bars, r.turnover_window, r.min_median_turnover_inr) == (260, 20, 1e8)
    assert (r.min_close_inr, r.regime_sma, r.atr_window) == (50.0, 200, 20)


# --- TF-1 entries --------------------------------------------------------------------


def test_tf1_enters_on_breakout_with_spec_sizing_inputs() -> None:
    md = build(market(tf_path()), SYMBOLS)
    s = tf1(md)
    assert "AAA" not in symbols_of(s, SIGNAL - 1)
    [c] = [c for c in s.entries(SIGNAL) if c.symbol == "AAA"]
    assert c.identity.strategy_id == "tf1" and c.identity.config_hash == s.config.config_hash
    assert c.ref_price == md.close[SIGNAL, A] == 110.0
    assert c.stop_pct == pytest.approx(3.0 * s.atr_pct[SIGNAL, A])
    assert c.score == pytest.approx((110.0 - s.channel[SIGNAL, A]) / s.atr[SIGNAL, A])
    assert c.max_entry_price is None and c.day_volume == md.volume[SIGNAL, A]


def test_tf1_ranks_strongest_breakout_first() -> None:
    md = build(market(tf_path()), SYMBOLS)
    scores = [c.score for c in tf1(md).entries(SIGNAL)]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.parametrize(
    ("name", "md_factory"),
    [
        ("regime off", lambda: build(market(tf_path(), -0.004), SYMBOLS)),
        ("price below Rs 50", lambda: build(market(tf_path() * 0.4), SYMBOLS)),
        ("illiquid", lambda: build(market(tf_path()), SYMBOLS, volume=1e4)),
        (
            "locked bar",
            lambda: with_cells(
                build(market(tf_path()), SYMBOLS),
                open=((SIGNAL, A), 110.0),
                high=((SIGNAL, A), 110.0),
                low=((SIGNAL, A), 110.0),
            ),
        ),
        (
            "missing bar",
            lambda: drop_bar(build(market(tf_path()), SYMBOLS), SIGNAL, A),
        ),
        (
            "unresolved corporate action",
            lambda: with_cells(
                build(market(tf_path()), SYMBOLS), ca_review=((SIGNAL - 5, A), True)
            ),
        ),
    ],
)
def test_tf1_no_entry_when_a_shared_rule_fails(name: str, md_factory) -> None:  # type: ignore[no-untyped-def]
    assert "AAA" not in symbols_of(tf1(md_factory()), SIGNAL), name


def test_tf1_breakout_is_on_adjusted_prices_so_a_split_is_not_a_signal() -> None:
    """Raw prices halve at row 40 (1:2 split). Adjusted series is the flat path:
    the split creates neither a fake breakdown nor a fake breakout."""
    p = tf_path()
    f = np.ones((90, 4))
    f[:40, A] = 0.5
    md = build(market(p), SYMBOLS, factor=f)
    assert md.close[39, A] / md.close[40, A] > 1.8  # raw shows the split
    s = tf1(md)
    assert "AAA" in symbols_of(s, SIGNAL)
    assert not any("AAA" in symbols_of(s, t) for t in range(41, SIGNAL))


# --- TF-1 exits --------------------------------------------------------------------


def test_tf1_trailing_stop_uses_closes_not_intraday_lows() -> None:
    md = build(market(tf_path()), SYMBOLS)
    md = with_cells(md, low=((75, A), 100.0), adj_low=((75, A), 100.0))
    s = tf1(md)
    pos = tf_position(md)
    for t in range(ENTRY, 90):
        assert s.check_exit(pos, t).exit is None, t


def test_tf1_trailing_stop_matches_the_formula() -> None:
    p = tf_path()
    p[80:] = 100.0
    md = build(market(p), SYMBOLS)
    s = tf1(md)
    pos = tf_position(md)
    for t in range(ENTRY, 81):
        stop = np.max(md.adj_close[ENTRY : t + 1, A]) - 3.0 * s.atr_held[t, A]
        hit = md.adj_close[t, A] < stop
        result = s.check_exit(pos, t).exit
        assert (result is not None) == hit, t
    final = s.check_exit(pos, 80).exit
    assert final is not None and final.reasons == (ExitReason.TRAILING_STOP,)


def test_tf1_gap_through_stop_fills_at_the_next_open_not_the_stop() -> None:
    p = tf_path()
    p[80:] = 100.0
    md = with_cells(build(market(p), SYMBOLS), open=((81, A), 95.0))
    s = tf1(md)
    assert s.check_exit(tf_position(md), 80).exit is not None
    stop = 130.0 - 3.0 * s.atr_held[80, A]
    assert next_open(md, "AAA", 80) == (81, 95.0)
    assert stop > 95.0  # the fill is worse than the stop: no optimistic fill


def test_next_open_skips_missing_bars() -> None:
    md = build(market(tf_path()), SYMBOLS)
    md = drop_bar(md, 81, A)
    assert next_open(md, "AAA", 80) == (82, md.open[82, A])
    assert next_open(md, "AAA", 89) is None


def test_tf1_exits_after_five_sessions_out_of_the_universe() -> None:
    vol = np.full((90, 4), 1e6)
    vol[66:, A] = 1e4  # liquidity dries up; price keeps rising, so no stop
    p = tf_path()
    p[71:] = np.linspace(131, 150, 19)
    md = build(market(p), SYMBOLS, volume=vol)
    s = tf1(md)
    pos = tf_position(md)
    exits = [t for t in range(ENTRY, 90) if s.check_exit(pos, t).exit is not None]
    first = exits[0]
    result = s.check_exit(pos, first).exit
    assert result is not None and result.reasons == (ExitReason.LEFT_UNIVERSE,)
    assert not s.universe[first - 4 : first + 1, A].any() and s.universe[first - 5, A]


def test_tf1_missing_bar_during_hold_is_reported_and_the_stop_survives_the_gap() -> None:
    md = build(market(tf_path()), SYMBOLS)
    md = drop_bar(md, 75, A)
    s = tf1(md)
    pos = tf_position(md)
    assert s.check_exit(pos, 75).unchecked is Unchecked.NO_BAR
    assert np.isnan(s.atr[76, A])  # the recursive ATR restarts after the gap ...
    assert s.check_exit(pos, 76).unchecked is None  # ... but the stop still works


def test_tf1_corporate_action_during_hold_does_not_trigger_the_stop() -> None:
    """A 1:2 split at row 75 halves raw prices. Adjusted prices are continuous,
    and the position is re-evaluated on the current panel: no false exit."""
    f = np.ones((90, 4))
    f[:75, A] = 0.5
    md = build(market(tf_path()), SYMBOLS, factor=f)
    assert md.close[75, A] < 0.55 * md.close[74, A]
    s = tf1(md)
    pos = tf_position(md)
    assert all(s.check_exit(pos, t).exit is None for t in range(ENTRY, 90))


def test_tf1_unresolved_corporate_action_suspends_price_exits() -> None:
    p = tf_path()
    p[78:] = 60.0  # looks like a crash; actually an unadjusted split held for review
    md = build(market(p), SYMBOLS)
    for t in range(78, 90):
        md = with_cells(md, ca_review=((t, A), True))
    s = tf1(md)
    check = s.check_exit(tf_position(md), 78)
    assert check.exit is None and check.unchecked is Unchecked.CA_REVIEW
    # The universe rule still ends the position within five sessions.
    later = s.check_exit(tf_position(md), 82).exit
    assert later is not None and later.reasons == (ExitReason.LEFT_UNIVERSE,)


def test_tf1_rejects_foreign_or_inconsistent_positions() -> None:
    md = build(market(tf_path()), SYMBOLS)
    s = tf1(md)
    with pytest.raises(ValueError, match="belongs to vb1"):
        s.check_exit(OpenPosition("vb1", "AAA", md.dates[SIGNAL], md.dates[ENTRY]), 70)
    with pytest.raises(ValueError, match="signal_date < entry_date"):
        s.check_exit(OpenPosition("tf1", "AAA", md.dates[ENTRY], md.dates[ENTRY]), 70)


# --- causality (T-31) --------------------------------------------------------------


def _scramble_after(md: MarketData, t: int, seed: int) -> MarketData:
    rng = np.random.default_rng(seed)
    fields = {n: getattr(md, n).copy() for n in md.__dataclass_fields__}
    for n in ("open", "high", "low", "close", "adj_open", "adj_high", "adj_low", "adj_close"):
        fields[n][t + 1 :] *= rng.uniform(0.3, 3.0, fields[n][t + 1 :].shape)
    for n in ("volume", "adj_volume", "turnover"):
        fields[n][t + 1 :] *= rng.uniform(0.0, 50.0, fields[n][t + 1 :].shape)
    fields["ca_review"][t + 1 :] = rng.random(fields["ca_review"][t + 1 :].shape) < 0.3
    return MarketData(**fields)


@pytest.mark.parametrize("t", [SIGNAL - 1, SIGNAL, 70, 80])
def test_tf1_signals_do_not_depend_on_the_future(t: int) -> None:
    md = build(market(tf_path()), SYMBOLS)
    pos = tf_position(md)
    base = tf1(md)
    for seed in range(3):
        other = tf1(_scramble_after(md, t, seed))
        assert other.entries(t) == base.entries(t)
        if t >= ENTRY:
            assert other.check_exit(pos, t) == base.check_exit(pos, t)
    assert tf1(md.truncate(t)).entries(t) == base.entries(t)


# --- VB-1 --------------------------------------------------------------------------

VB_RULES = SharedRules(
    min_history_bars=150,
    turnover_window=5,
    min_median_turnover_inr=1e7,
    ca_review_lookback=150,
    regime_sma=20,
    min_index_members=1,
    atr_window=20,
)
VB_SIGNAL, VB_ENTRY, VB_T = 180, 181, 215


def vb_path() -> np.ndarray:
    """Noisy for 150 rows, very quiet for 30, then an 8 % breakout, then a slow rise."""
    rng = np.random.default_rng(11)
    r = np.zeros(VB_T)
    r[1:150] = 0.02 * rng.standard_normal(149)
    r[150:180] = 0.001 * rng.standard_normal(30)
    r[180] = 0.08
    r[181:] = 0.004
    return 100.0 * np.cumprod(1 + r)


def vb_volume(spike: float = 5.0) -> np.ndarray:
    v = np.full((VB_T, 4), 1e6)
    v[VB_SIGNAL, A] *= spike
    return v


def vb_market(p: np.ndarray | None = None, spike: float = 5.0, spread: float = 0.005) -> MarketData:
    p = vb_path() if p is None else p
    cols = [p] + [trend(VB_T, 100.0, 0.002, 0.005, seed=i) for i in (2, 3, 4)]
    return build(np.column_stack(cols), SYMBOLS, volume=vb_volume(spike), spread=spread)


def vb1(md: MarketData, **params: float) -> VB1:
    cfg = VB1Config(version="1.0.0", params=VB1Params(**params))  # type: ignore[arg-type]
    return VB1(cfg, md, VB_RULES)


def vb_position(md: MarketData) -> OpenPosition:
    return OpenPosition("vb1", "AAA", md.dates[VB_SIGNAL], md.dates[VB_ENTRY])


def test_vb1_enters_after_compression_on_volume_with_floor_and_gap_limit() -> None:
    md = vb_market()
    s = vb1(md)
    assert s.pct_rank[VB_SIGNAL - 1, A] <= 0.2
    [c] = [c for c in s.entries(VB_SIGNAL) if c.symbol == "AAA"]
    pct = s.atr_pct[VB_SIGNAL, A]
    assert c.stop_pct == pytest.approx(2.0 * max(pct, 0.015))
    assert c.max_entry_price == pytest.approx(md.close[VB_SIGNAL, A] * (1 + pct))
    assert c.score == pytest.approx(s.volume_z[VB_SIGNAL, A]) and c.score >= 1.0
    assert "AAA" not in [x.symbol for x in s.entries(VB_SIGNAL - 1)]


def test_vb1_volatility_floor_binds_when_atr_is_compressed() -> None:
    s = vb1(vb_market(spread=0.001))  # very tight bars: ATR below the 1.5 % floor
    assert s.atr_pct[VB_SIGNAL, A] < 0.015
    [c] = [c for c in s.entries(VB_SIGNAL) if c.symbol == "AAA"]
    assert c.stop_pct == pytest.approx(0.03)


def test_vb1_needs_unusual_volume() -> None:
    assert "AAA" not in [c.symbol for c in vb1(vb_market(spike=1.0)).entries(VB_SIGNAL)]


def test_vb1_needs_prior_compression() -> None:
    p = vb_path()
    rng = np.random.default_rng(5)
    noisy = 100.0 * np.cumprod(1 + np.r_[0.0, 0.02 * rng.standard_normal(179)])
    p[:180] = noisy
    p[180:] = noisy[-1] * vb_path()[180:] / vb_path()[179]
    s = vb1(vb_market(p))
    assert s.pct_rank[VB_SIGNAL - 1, A] > 0.3
    assert "AAA" not in [c.symbol for c in s.entries(VB_SIGNAL)]


def test_vb1_band_multiplier_is_respected() -> None:
    s = vb1(vb_market())
    assert np.allclose(s.band, s.ema + 2.0 * s.atr, equal_nan=True)


def test_vb1_time_stop_fires_after_t_max_sessions_even_without_a_bar() -> None:
    md = vb_market()
    s = vb1(md, t_max=10)
    pos = vb_position(md)
    last = VB_ENTRY + 10 - 1
    assert all(s.check_exit(pos, t).exit is None for t in range(VB_ENTRY, last))
    hit = s.check_exit(pos, last).exit
    assert hit is not None and hit.reasons == (ExitReason.TIME_STOP,)
    gap = drop_bar(md, last, A)
    hit = vb1(gap, t_max=10).check_exit(pos, last).exit
    assert hit is not None and hit.reasons == (ExitReason.TIME_STOP,)


def test_vb1_price_exits_match_their_formulas() -> None:
    p = vb_path()
    p[190:] = p[189] * np.cumprod(np.full(VB_T - 190, 0.99))  # steady decline
    md = vb_market(p)
    s = vb1(md)
    pos = vb_position(md)
    atr_s = s.atr[VB_SIGNAL, A]
    seen: set[ExitReason] = set()
    for t in range(VB_ENTRY, VB_ENTRY + 19):
        close = md.adj_close[t, A]
        want = []
        if close < np.max(md.adj_close[VB_ENTRY : t + 1, A]) - 2.0 * atr_s:
            want.append(ExitReason.TRAILING_STOP)
        if close < s.ema_held[t, A]:
            want.append(ExitReason.BELOW_EMA)
        got = s.check_exit(pos, t).exit
        assert (got.reasons if got else ()) == tuple(want), t
        seen.update(want)
    assert seen == {ExitReason.TRAILING_STOP, ExitReason.BELOW_EMA}


def test_vb1_unresolved_corporate_action_suspends_price_exits() -> None:
    md = vb_market()
    md = with_cells(md, ca_review=((185, A), True), adj_close=((185, A), 10.0))
    check = vb1(md).check_exit(vb_position(md), 185)
    assert check.exit is None and check.unchecked is Unchecked.CA_REVIEW


@pytest.mark.parametrize("t", [VB_SIGNAL - 1, VB_SIGNAL, 190])
def test_vb1_signals_do_not_depend_on_the_future(t: int) -> None:
    md = vb_market()
    base = vb1(md)
    for seed in range(3):
        other = vb1(_scramble_after(md, t, seed))
        assert other.entries(t) == base.entries(t)
        if t >= VB_ENTRY:
            pos = vb_position(md)
            assert other.check_exit(pos, t) == base.check_exit(pos, t)
    assert vb1(md.truncate(t)).entries(t) == base.entries(t)


# --- configuration and identity ----------------------------------------------------


def test_parameters_are_limited_to_the_approved_grids() -> None:
    with pytest.raises(ValidationError, match="approved grid"):
        TF1Params(n_breakout=30)
    with pytest.raises(ValidationError, match="approved grid"):
        TF1Params(k_stop=2.0)
    with pytest.raises(ValidationError, match="approved grid"):
        VB1Params(q=0.5)
    with pytest.raises(ValidationError, match="approved grid"):
        VB1Params(t_max=5)
    with pytest.raises(ValidationError):
        TF1Config(version="1.0", params=TF1Params())


def test_config_hash_changes_with_parameters_and_version_only() -> None:
    a = TF1Config(version="1.0.0")
    assert a.config_hash == TF1Config(version="1.0.0", description="other").config_hash
    assert a.config_hash != TF1Config(version="1.0.1").config_hash
    assert a.config_hash != TF1Config(version="1.0.0", params=TF1Params(k_stop=2.5)).config_hash
    assert a.config_hash != VB1Config(version="1.0.0").config_hash


def test_repository_configs_are_the_spec_defaults() -> None:
    tf = load_config(ROOT / "config" / "strategies" / "tf1.json")
    vb = load_config(ROOT / "config" / "strategies" / "vb1.json")
    assert tf == TF1Config(version="1.0.0", description=tf.description)
    assert vb == VB1Config(version="1.0.0", description=vb.description)


def test_registry_builds_each_strategy_from_its_own_config() -> None:
    md = build(market(tf_path()), SYMBOLS)
    assert isinstance(build_strategy(TF1Config(version="1.0.0"), md, TF_RULES), TF1)
    assert isinstance(build_strategy(VB1Config(version="1.0.0"), md, TF_RULES), VB1)
    with pytest.raises(ValueError, match="unknown strategy_id"):
        parse_config({"strategy_id": "tf1+vb1", "version": "1.0.0"})
    with pytest.raises(ValueError, match="config is for vb1"):
        TF1(VB1Config(version="1.0.0"), md)  # type: ignore[arg-type]
    assert json.loads((ROOT / "config/strategies/tf1.json").read_text())["strategy_id"] == "tf1"
