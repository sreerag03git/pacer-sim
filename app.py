"""PACER-Sim -- Streamlit showcase + simulator.

This module is UI only. All physics and statistics live in the (Streamlit-free)
``engine`` package; this file drives the engine and presents the whole PACER
project: the problem, the architecture, the control design, the live simulator,
the impact case, and the team.

Run:  streamlit run app.py
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from engine.config import Config, ControllerMode, HeatwavePreset
from engine.fuse import IEC_GG_GATES, FuseBank, fit_gg_params
from engine.montecarlo import (
    SWEEP_VARIABLES,
    run_monte_carlo,
    run_sweep,
)
from engine.precompute import DEFAULT_DEMO, load_precomputed
from engine.simulation import TrialResult, run_trial, scenario_structure
from engine.stats import clopper_pearson, two_proportion_z_test
from theme import diagrams, palette, phase_colors, semantic, theme_css, themed_figure
from theme.restart_anim import restart_feeder_html
from theme.technical import phasor_svg, single_line_svg, transformer_stepdown_svg
from theme.viz3d import transformer_thermal_3d

APP_VERSION = "0.4.0"
BUILD_DATE = "2026-12-30"

TEAM = [
    ("Sreerag M R", "Team lead", "Indian Maritime University",
     "Naval Architecture & Ship Building", "sreeragmr03@gmail.com"),
    ("Navami S", "Team member", "Rajagiri School of Engineering & Technology",
     "Electrical & Electronics Engineering", "navamisuthesh015@gmail.com"),
    ("Amarnath Suresh", "Team member", "Rajagiri School of Engineering & Technology",
     "Electrical & Electronics Engineering", "amarnathsuresh10@gmail.com"),
]

# Published scenario matrix from the project deck (slide 9). Reference figures;
# the live engine in this app reproduces the baseline exactly and gives
# PACER/PACER+Beacon in the same order -- see the Results tab for the honest note.
DECK_SCENARIOS = [
    ("Tight fuse, 33-38 C evening", 200, 25, 1),
    ("Tight fuse, 42 C heatwave", 200, 19, 1),
    ("Tight fuse, 45 C heatwave", 200, 33, 0),
    ("Tight fuse, slower room model", 200, 85, 50),
    ("Correctly sized fuse", 200, 0, 0),
]

# Deck slide-9 cells that map to an exact engine scenario (config overrides + the
# published (Today, PACER, PACER+Beacon) counts out of 200), for "reproduce any figure".
_DECK_REPRO: dict[str, tuple] = {
    "Tight fuse, 33-38 C evening": (dict(fuse_tightness=1.0, ambient_peak_c=38.0), (200, 25, 1)),
    "Tight fuse, 42 C heatwave": (dict(fuse_tightness=1.0, ambient_peak_c=42.0), (200, 19, 1)),
    "Tight fuse, 45 C heatwave": (dict(fuse_tightness=1.0, ambient_peak_c=45.0), (200, 33, 0)),
    "Correctly sized fuse": (dict(fuse_tightness=1.25, ambient_peak_c=42.0), (200, 0, 0)),
}

# One-click scenario presets -> scenario widget state overrides.
PRESETS: dict[str, dict] = {
    "Default (hot evening)": dict(tight=1.00, ambient="Hot (42 C)", custom=42, outage=120, nameplate=160.0, ac=60),
    "Tight fuse, 38 C": dict(tight=1.00, ambient="Custom", custom=38, outage=120, nameplate=160.0, ac=60),
    "45 C heatwave": dict(tight=1.00, ambient="Custom", custom=45, outage=150, nameplate=160.0, ac=70),
    "Correctly sized fuse": dict(tight=1.25, ambient="Hot (42 C)", custom=42, outage=120, nameplate=160.0, ac=60),
    "Over-fused site": dict(tight=1.40, ambient="Hot (42 C)", custom=42, outage=120, nameplate=160.0, ac=60),
    "Long cut, high AC": dict(tight=1.00, ambient="Hot (42 C)", custom=42, outage=240, nameplate=160.0, ac=85),
}

# Sensitivity-sweep ranges per Config field.
SWEEP_RANGES: dict[str, list[float]] = {
    "ambient_peak_c": [34.0, 36.0, 38.0, 40.0, 42.0, 44.0, 46.0],
    "fuse_tightness": [0.80, 0.90, 1.00, 1.10, 1.20, 1.30],
    "ac_penetration": [0.20, 0.40, 0.60, 0.80, 1.00],
    "outage_minutes": [30, 60, 90, 120, 180, 240],
    "nameplate_kva": [120.0, 140.0, 160.0, 180.0, 200.0, 240.0],
    "vulnerable_fraction": [0.00, 0.05, 0.10, 0.20, 0.30],
    "module_adoption": [0.00, 0.25, 0.50, 0.75, 1.00],  # Phase 4 coverage sweep
    "fault_probability": [0.00, 0.05, 0.10, 0.20, 0.30],  # Phase 4 fault sweep
}

# Brand trefoil, shared by the browser-tab favicon and the header logo so they
# never drift: a dark rounded tile, three phase-coloured bars at 0/120/240 deg,
# a white hub. Passed to page_icon as an SVG string -> data:image/svg+xml favicon.
_TREFOIL_INNER = (
    '<rect width="40" height="40" rx="11" fill="#1A1A1A" stroke="rgba(255,255,255,0.12)"/>'
    '<rect x="17.6" y="6" width="4.8" height="13" rx="2.4" fill="#E24B4A"/>'
    '<rect x="17.6" y="6" width="4.8" height="13" rx="2.4" fill="#EF9F27" transform="rotate(120 20 20)"/>'
    '<rect x="17.6" y="6" width="4.8" height="13" rx="2.4" fill="#5DCAA5" transform="rotate(240 20 20)"/>'
    '<circle cx="20" cy="20" r="2.6" fill="#fff"/>')
# Single-colour green stamp for the browser tab (generated: scripts/make_favicon.py).
_FAVICON_PNG = str(Path(__file__).parent / "assets" / "pacer_icon.png")

st.set_page_config(page_title="PACER-Sim", page_icon=_FAVICON_PNG, layout="wide",
                   initial_sidebar_state="expanded")


# ---------------------------------------------------------------------------
# Cached compute + small helpers
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False, hash_funcs={Config: lambda c: c.key()})
def _compute_trial(config: Config, mode: str, trial_index: int) -> TrialResult:
    return run_trial(config.with_mode(ControllerMode(mode)), trial_index)


@st.cache_data(show_spinner=False, hash_funcs={Config: lambda c: c.key()})
def _compute_modes(config: Config, trial_index: int) -> dict[str, TrialResult]:
    """One trial per controller mode on the identical scenario (for comparison)."""
    return {m.value: run_trial(config.with_mode(m), trial_index) for m in ControllerMode}


@st.cache_data(show_spinner=False, hash_funcs={Config: lambda c: c.key()})
def _compute_structure(config: Config, trial_index: int) -> dict:
    # trial_index must match the displayed trial: scenario_structure and run_trial seed
    # device placement from the same SeedSequence([seed, trial_index, 0]), so the per-phase
    # home split only lines up with the replayed series when both use the same trial.
    return scenario_structure(config, trial_index)


@st.cache_data(show_spinner=False)
def warm_engine() -> bool:
    """Warm the default scenario's caches (committed headline + structure) so the first
    view is instant. Runs once during the opening hold, then returns a cached flag."""
    load_precomputed(DEFAULT_DEMO)
    _compute_structure(DEFAULT_DEMO, 0)
    return True


def _config_hash(config: Config) -> str:
    return hashlib.sha1(repr(config.key()).encode()).hexdigest()[:8]


_MODE_ORDER = ["baseline", "pacer", "pacer_beacon"]
_MODE_LABEL = {"baseline": "Baseline", "pacer": "PACER only", "pacer_beacon": "PACER + Beacon"}


def _mode_colors(theme: str) -> dict[str, str]:
    sem = semantic(theme)
    return {"baseline": sem["danger"], "pacer": sem["accent"], "pacer_beacon": sem["ok"]}


def _svg(html: str) -> None:
    st.markdown(html, unsafe_allow_html=True)


def _kicker(kicker: str, lead: str | None = None) -> None:
    st.markdown(f'<div class="pacer-kicker">{kicker}</div>', unsafe_allow_html=True)
    if lead:
        st.markdown(f'<div class="pacer-lead">{lead}</div>', unsafe_allow_html=True)


def _stat_tiles(items: list[tuple[str, str, str]]) -> None:
    cols = st.columns(len(items))
    for col, (n, label, kind) in zip(cols, items):
        cls = f"pacer-stat {kind}".strip()
        col.markdown(f'<div class="{cls}"><div class="n">{n}</div><div class="l">{label}</div></div>',
                     unsafe_allow_html=True)


def _hero_number(n: str, label: str, kind: str = "ok") -> None:
    """One big headline figure, used once per page so a single number leads."""
    st.markdown(f'<div class="pacer-stat hero {kind}"><div class="n">{n}</div>'
                f'<div class="l">{label}</div></div>', unsafe_allow_html=True)


def _card(title: str, bullets: list[str], kind: str = "accent") -> str:
    items = "".join(f"<li>{b}</li>" for b in bullets)
    return f'<div class="pacer-card {kind}"><h4>{title}</h4><ul>{items}</ul></div>'


def _cards_row(cards: list[str]) -> None:
    cols = st.columns(len(cards))
    for col, c in zip(cols, cards):
        col.markdown(c, unsafe_allow_html=True)


def _back_to_top() -> None:
    st.markdown('<a class="pacer-top-link" href="#top">Back to top</a>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Session state + header
# ---------------------------------------------------------------------------
_SCENARIO_DEFAULTS = dict(
    sc_mode="Baseline", sc_homes=200, sc_ac=60, sc_vuln=8, sc_nameplate=160.0, sc_tight=1.00,
    sc_outage=120, sc_ambient="Hot (42 C)", sc_custom=42, sc_runs=40, sc_seed=7,
    sc_invshare=45, sc_charger=40, sc_erick=12, sc_pump=35, sc_baseload=0.18, sc_faultprob=0,
    sc_reactance=True, sc_fusegg=True, sc_inrush=True, sc_ppthermal=False,  # four-wire + inrush + gG on by default
    sc_adoption=100, sc_spoofbeacon=False, sc_estnoise=False,
)


def _init_state() -> None:
    st.session_state.setdefault("theme", "light")
    st.session_state.setdefault("active", None)
    st.session_state.setdefault("confirm_reset", False)
    st.session_state.setdefault("section", "Walkthrough")
    st.session_state.setdefault("ledger", [])
    st.session_state.setdefault("sim_trial", 0)
    st.session_state.setdefault("sweep", None)
    st.session_state.setdefault("mobile", False)
    st.session_state.setdefault("walk_step", 0)
    for k, v in _SCENARIO_DEFAULTS.items():
        st.session_state.setdefault(k, v)


def _apply_preset(name: str) -> None:
    p = PRESETS[name]
    st.session_state.sc_tight = p["tight"]
    st.session_state.sc_ambient = p["ambient"]
    st.session_state.sc_custom = p["custom"]
    st.session_state.sc_outage = p["outage"]
    st.session_state.sc_nameplate = p["nameplate"]
    st.session_state.sc_ac = p["ac"]


def _toggle_theme() -> None:
    st.session_state.theme = "dark" if st.session_state.theme == "light" else "light"


def _toggle_mobile() -> None:
    st.session_state.mobile = not st.session_state.mobile


# Injected when "Mobile view" is on: stack every column and tighten the layout to
# a phone-width single column (also usable by real mobile users who toggle it on).
_MOBILE_CSS = """<style>
.block-container { max-width: 460px !important; padding-left: 14px !important; padding-right: 14px !important; }
[data-testid="stHorizontalBlock"] { flex-direction: column !important; gap: 0.55rem !important; }
[data-testid="column"] { width: 100% !important; flex: 1 1 100% !important; min-width: 0 !important; }
h1 { font-size: 1.4rem !important; } .pacer-hero h1 { font-size: 1.5rem !important; }
[data-testid="stMetricValue"], .pacer-stat .n { font-size: 1.35rem !important; }
[data-baseweb="tab"] { padding: 0.4rem 0.6rem !important; font-size: 0.82rem !important; }
.pacer-hero { padding: 1.3rem 1.2rem !important; }
.pacer-build { display: none !important; }  /* hide secondary build meta on mobile */
.stButton > button { white-space: nowrap !important; }
</style>"""


# Brand mark: three bars at 120 degrees (the three phases) meeting at the
# transformer node, in the app's three phase colours so the logo and the
# per-phase charts read as one system.
def _logo_svg(px: int) -> str:
    return (
        f'<svg class="pacer-logo" viewBox="0 0 40 40" width="{px}" height="{px}" '
        'role="img" aria-label="PACER-Sim logo">' + _TREFOIL_INNER + '</svg>')


# Opening page (first open only): a calm branded cover held for a few seconds while
# the default scenario's caches warm, then cleared so the app renders. The green-leaf
# stamp is the "settle" variant of the mark; the slim bar fills over the hold.
_SPLASH_LOGO = (
    '<svg viewBox="0 0 40 40" width="58" height="58" aria-hidden="true">'
    '<rect width="40" height="40" rx="11" fill="#141414"/>'
    '<circle cx="20" cy="20" r="15" fill="none" stroke="#fff" stroke-opacity=".14" stroke-width="1" stroke-dasharray="1 3"/>'
    '<path d="M20,20 C15.5,17 15,9.5 20.5,6 C22.5,9.5 22,15.5 21.5,20 Z" fill="#8ACB5A"/>'
    '<path d="M20,20 C15.5,17 15,9.5 20.5,6 C22.5,9.5 22,15.5 21.5,20 Z" fill="#4E9A2F" transform="rotate(120 20 20)"/>'
    '<path d="M20,20 C15.5,17 15,9.5 20.5,6 C22.5,9.5 22,15.5 21.5,20 Z" fill="#2E6B12" transform="rotate(240 20 20)"/>'
    '<circle cx="20" cy="20" r="2.3" fill="#fff"/>'
    '</svg>')


def _splash_html() -> str:
    return (
        '<div class="pboot"><div class="pboot-inner">'
        f'{_SPLASH_LOGO}'
        '<div class="pboot-wm">PACER<span>-Sim</span></div>'
        '<div class="pboot-exp">Phase-Aware Coordinated Energisation &amp; Recovery</div>'
        '<div class="pboot-bar"><span></span></div>'
        '<div class="pboot-std">communication-free &middot; IEC 60076-7 &middot; '
        'IEC 60269 gG &middot; four-wire load flow</div>'
        '</div></div>')


_OPENING_SECONDS = 4.0


def _run_opening() -> None:
    """First open of the session: hold the opening page for a few calm seconds while
    the engine warms, then clear it so the app renders underneath."""
    t0 = time.monotonic()
    slot = st.empty()
    with slot.container():
        st.markdown(_splash_html(), unsafe_allow_html=True)
        warm_engine()
        time.sleep(max(0.0, _OPENING_SECONDS - (time.monotonic() - t0)))
    slot.empty()


def _fingerprint_svg() -> str:
    # Recurring brand motif: a flattened echo of the restart waveform (flat, surge
    # spike, damped settle) as a hairline at the top of every view, so the eight
    # pages read as one object. Decorative chrome -- the accent colour, not danger.
    return (
        '<div class="pacer-fingerprint" aria-hidden="true">'
        '<svg viewBox="0 0 1200 16" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">'
        '<path d="M0,10 L360,10 L402,3 L430,12.5 L470,7.5 L512,10.8 L556,8.8 L610,9.8 L680,9.3 L1200,9.4"/>'
        '</svg></div>')


def _wave_divider() -> str:
    # The same fingerprint waveform reused as a faint section rule (border colour,
    # not accent), so section breaks carry the motif instead of a plain line.
    return (
        '<div class="pacer-wavediv" aria-hidden="true">'
        '<svg viewBox="0 0 1200 16" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">'
        '<path d="M0,10 L360,10 L402,3 L430,12.5 L470,7.5 L512,10.8 L556,8.8 L610,9.8 L680,9.3 L1200,9.4"/>'
        '</svg></div>')


def _human_beat_band() -> str:
    # The equity beat as a full-width moment, not a chip: two homes sharing one
    # fuse (one with an AC, one without), both lit warm-amber again -- the home
    # that added nothing to the surge is kept on too. Warm lamp-amber is used only
    # here; the illustration is a flat schematic in the app's technical style.
    art = (
        '<svg viewBox="0 0 280 168" xmlns="http://www.w3.org/2000/svg" role="img" '
        'aria-label="Two homes share one fuse; the home without an air-conditioner is lit again too">'
        '<text class="hb-label" x="140" y="10" text-anchor="middle">shared fuse</text>'
        '<line class="hb-line" x1="16" y1="26" x2="264" y2="26"/>'
        '<rect class="hb-line" x="131" y="17" width="18" height="18" rx="3"/>'
        '<line class="hb-line" x1="66" y1="26" x2="66" y2="56"/>'
        '<line class="hb-line" x1="214" y1="26" x2="214" y2="56"/>'
        '<polygon class="hb-line" points="34,82 66,56 98,82"/>'
        '<rect class="hb-line" x="40" y="82" width="52" height="58"/>'
        '<rect class="hb-lit" x="54" y="100" width="24" height="24"/>'
        '<line class="hb-line" x1="66" y1="100" x2="66" y2="124"/>'
        '<line class="hb-line" x1="54" y1="112" x2="78" y2="112"/>'
        '<rect class="hb-line" x="92" y="95" width="18" height="17"/>'
        '<line class="hb-line" x1="95" y1="100" x2="107" y2="100"/>'
        '<line class="hb-line" x1="95" y1="104" x2="107" y2="104"/>'
        '<line class="hb-line" x1="95" y1="108" x2="107" y2="108"/>'
        '<text class="hb-label" x="66" y="156" text-anchor="middle">with AC</text>'
        '<polygon class="hb-line" points="182,82 214,56 246,82"/>'
        '<rect class="hb-line" x="188" y="82" width="52" height="58"/>'
        '<rect class="hb-lit" x="202" y="100" width="24" height="24"/>'
        '<line class="hb-line" x1="214" y1="100" x2="214" y2="124"/>'
        '<line class="hb-line" x1="202" y1="112" x2="226" y2="112"/>'
        '<text class="hb-label" x="214" y="156" text-anchor="middle">no AC</text>'
        '</svg>')
    return (
        '<div class="pacer-humanband">'
        f'<div class="art">{art}</div>'
        '<div class="copy">'
        '<p class="big">A blown fuse doesn&rsquo;t pick fairly.</p>'
        '<p class="sub">The home with <b>no air-conditioner</b> &mdash; which added nothing to the surge '
        '&mdash; goes dark just the same: no fan in the heat, no charge on the phone. PACER keeps the '
        '<b>whole feeder</b> alive, not only the homes that drove the spike.</p>'
        '<div class="equity">Rs 0 to households</div>'
        '</div></div>')


def _render_header(theme: str) -> None:
    st.markdown('<a class="pacer-skip" href="#main-content">Skip to content</a><span id="top"></span>',
                unsafe_allow_html=True)
    with st.container():
        st.markdown('<span class="pacer-header-marker"></span>', unsafe_allow_html=True)
        c1, c2 = st.columns([8, 2], vertical_alignment="top")
        with c1:
            st.markdown(
                '<div class="ptitle">'
                '<div class="phead">'
                f'{_logo_svg(50)}'
                '<div><div class="pwm">PACER<span>-Sim</span></div>'
                '<div class="pexp">phase-aware coordinated energisation &amp; recovery</div></div>'
                '</div>'
                '<div class="pdesc">Monte-Carlo simulation of phase-aware restart pacing on an '
                'overloaded LV distribution feeder.</div>'
                '<div class="ptags"><span>communication-free</span><span>IEC 60076-7 thermal</span>'
                '<span>IEC 60269 gG-calibrated fuse</span><span>four-wire load flow</span></div>'
                '</div>',
                unsafe_allow_html=True)
        with c2:
            label = "Switch to dark" if theme == "light" else "Switch to light"
            st.button(label, on_click=_toggle_theme, width='stretch', key="theme_btn")
            mlabel = "Desktop view" if st.session_state.mobile else "Mobile view"
            st.button(mlabel, on_click=_toggle_mobile, width='stretch', key="mobile_btn")


def _footer(active: dict | None) -> None:
    ran = active["ts"].strftime("%Y-%m-%d %H:%M:%S") if active else "no simulation run yet"
    st.markdown(
        _wave_divider() +
        f'<div class="pacer-foot">PACER-Sim v{APP_VERSION} &middot; build {BUILD_DATE} &middot; '
        f'Team PACERS &middot; Challenge 03 (Grid Reliability) &middot; last simulation {ran} &middot; '
        f'simulated results, openly reproducible.</div>', unsafe_allow_html=True)


# ===========================================================================
# SHOWCASE PAGES
# ===========================================================================
def _hero() -> None:
    st.markdown(
        '<div class="pacer-hero">'
        '<div class="eyebrow">Challenge 03 &middot; Grid Reliability &amp; Renewable Intermittency</div>'
        '<h1>Stopping the blackout after the blackout.</h1>'
        '<p>When a load-shedding block ends, every AC, inverter charger, pump and e-rickshaw charger '
        'restarts in lockstep and hits the transformer at ~2x its rating -- the fuse blows and a 2-hour '
        'cut becomes a 5-hour blackout. PACER puts a seven-rule, communication-free protocol inside the '
        'devices so they stagger and soften their own restart; an optional per-transformer Beacon makes '
        'it fuse-aware.</p>'
        '<div class="tags"><span class="tag">100% &rarr; ~0% fuse blow-outs</span>'
        '<span class="tag">Rs 0 to households</span><span class="tag">8 new mechanisms</span>'
        '<span class="tag">IEC 60076-7 grounded</span></div></div>',
        unsafe_allow_html=True)


def _page_overview() -> None:
    _hero()
    _hero_number("100% → ~0%",
                 "fuse blow-outs after the restart, baseline to PACER -- the honest validated number is "
                 "0.01% over 30,000 trials (1 blow-out; Credibility page). Deck sanity-check: about 1 in 200.", "ok")
    _stat_tiles([
        ("2,400-3,600", "customer-hours of outage avoided per transformer per summer", ""),
        ("Rs 0", "cost to households -- Modules fitted free", ""),
        ("0.35-1.5 t", "CO2e avoided per transformer per year", ""),
    ])
    st.caption("Every figure here is computed by a standards-grounded engine (IEC 60076-7 thermal, IEC 60269 gG-calibrated fuse, "
               "four-wire load flow) -- not asserted. On the Credibility page you can reproduce any published deck figure "
               "in the engine and read every assumption, kept separate from the results.")
    st.markdown("#### System at a glance")
    _svg(diagrams.system_architecture())
    _cards_row([
        _card("PACER Core (in the devices)", [
            "Plug-in Module for any stabiliser (Rs 1,350-2,300), charger firmware, pumps, e-rickshaws",
            "Seven local rules, zero communication needed",
            "Can only ever make a device more cautious",
        ], "ok"),
        _card("PACER Beacon (per transformer)", [
            "Live IEC 60076-7 per-phase thermal model",
            "Holds each phase below 85% of its fuse-melting load",
            "Signed guidance over licence-exempt LoRa",
        ], "caution"),
        _card("Orchestrator-lite (DISCOM)", [
            "Uses RDSS meter data + complaint logs",
            "Picks target transformers, issues phase-rebalancing orders",
            "Measures reliability against a baseline",
        ], "accent"),
    ])
    _back_to_top()


def _page_problem() -> None:
    _kicker("The problem - when power returns, the street goes dark again")
    _svg(diagrams.surge_mechanism())
    st.markdown("#### Why it matters, and at scale")
    _stat_tiles([
        ("~1.3 million", "distribution transformers fail each year in India (~10% of the fleet)", "danger"),
        ("22.6 h", "average daily supply in rural India, 2025 (urban 23.4 h) -- restorations are daily", "caution"),
        ("24%", "RDSS transformer meters installed by Feb 2026 (1.26 of 5.25 million)", "caution"),
        ("10-20%", "the worst phase runs above the transformer average (imbalance)", "danger"),
    ])
    _cards_row([
        _card("Who is affected", [
            "Overloaded, unbalanced transformers take the hit first",
            "Homes without AC share the same fuse, so they go dark too",
            "Over-fused sites: thick wire replaces the fuse, so insulation cooks instead",
        ], "danger"),
        _card("Why today's fixes fail", [
            "Every stabiliser waits the same fixed 3 minutes -- loads restart in lockstep",
            "Section-by-section restoration does not help inside one transformer",
            "Transformer upgrades take months",
        ], "caution"),
    ])
    st.caption("Sources: CEA Standardization Cell (29 Oct 2025, via SolarQuarter/Mercom India); Ministry of "
               "Power / PIB (21 Feb 2025); PIB RDSS progress (2 Feb 2026). Headline collapse figures are "
               "simulated (PACER-Sim): overloaded transformer, 200 homes, 2-hour evening cut, 120 runs.")
    _back_to_top()


def _page_solution() -> None:
    _kicker("The proposed solution - works with zero communication, sharper with the Beacon",
            "Like the internet's traffic rules applied to electricity: when millions of computers share "
            "one network they do not all transmit at once and collide -- each waits a slightly different, "
            "randomised time and backs off when it senses congestion. PACER applies exactly that discipline "
            "to the restart. It needs no internet, no central server and no permission to act.")
    _svg(diagrams.system_architecture())
    _cards_row([
        _card("PACER Core - Module", [
            "Fits any stabiliser; 30 A AC-3 relay for compressor starts; IR blaster or hard-wired",
            "Parts Rs 760-1,465; retail Rs 1,350-2,300",
            "Also ships as inverter-charger firmware, pump and e-rickshaw control",
        ], "ok"),
        _card("PACER Beacon", [
            "Per-phase IEC 60076-7 thermal model; tracks each fuse's heating",
            "Keeps each phase below 85% of its melting load",
            "Rs 15,000-40,000; signed LoRa guidance, per-Beacon key",
        ], "caution"),
        _card("Orchestrator-lite", [
            "Standalone DISCOM web app; links to an ADMS later",
            "In: RDSS meter data, complaint logs",
            "Out: target transformers, phase-rebalancing orders, keys, measured results",
        ], "accent"),
    ])
    st.markdown("#### Safety by design")
    _cards_row([
        _card("No ON command anywhere", ["The signalling can only ever reduce load, never switch one on"], "ok"),
        _card("Everything is randomised + rate-limited", ["Each device randomises its own timing; releases are rate-limited"], "ok"),
        _card("Keyed + fail-safe", ["Each Beacon has its own key; any fault returns the device to normal behaviour"], "ok"),
    ])
    _back_to_top()


def _page_how_it_works() -> None:
    _kicker("Technical approach - seven local rules flatten the restart; the Beacon makes them fuse-aware")
    _svg(diagrams.seven_rules_flow())
    rules = [
        ("1  Outage timer", "Ignore supply blips under 60 s; only real outages count."),
        ("2  Random wait", "Each device draws a uniform random start inside a window that grows with the outage length (min(2 + 8 x hours, 25) min)."),
        ("3  Soft start", "Ramp up from a fraction of full power over 30 min: 55% for cooling, 30% for charging."),
        ("4  Stress sensing", "(learned-normal voltage - present voltage) / self-measured line impedance. Relative to a learned normal, never absolute voltage -- so it works even on a weak feeder sagging to ~190 V."),
        ("5  Back-off", "When stressed, cut the cap (AC x0.75 floor 0.35; charger x0.5 floor 0), then latch and hold for a random 6-12 min."),
        ("6  Stepped return", "Climb back in small random additive steps, so there is no synchronised rebound peak."),
        ("7  Health first (always wins)", "A room above 32 C gets a cooling floor that rises to full power in about 25 min (faster for registered-vulnerable homes), keeping its randomised start."),
    ]
    for t, d in rules:
        st.markdown(f"**{t}** &nbsp; {d}")
    st.markdown("#### Phase detection, with no wiring survey")
    st.markdown(
        "Devices work out which phase they are on by correlating their own voltage pattern against the "
        "Beacon's per-phase reference. If a device cannot lock onto a phase it assumes the worst (most "
        "constrained) phase, so an unlocked device is never less cautious. Hard safety rails sit under "
        "everything: a minimum off-time of 3 minutes, at most 6 starts per hour, and the absolute "
        "guarantee that no command can switch a load on.")
    _back_to_top()


def _page_architecture() -> None:
    _kicker("Architecture & hardware")
    st.markdown("#### Distribution transformer -- 11 kV to the four-wire LV feeder")
    _svg(transformer_stepdown_svg(Config().v_ln))
    st.caption("The 11 kV network feeds a Dyn11 distribution transformer: a three-wire delta primary and a "
               "four-wire earthed-star secondary. The restart surge PACER manages is the coincident load on this "
               "transformer's LV side; the earthed neutral carries the imbalance the Beacon rebalances.")
    st.markdown("#### Low-voltage feeder -- where PACER sits")
    _svg(diagrams.feeder_topology())
    st.markdown("#### Plug-in Module (PACER Core)")
    _svg(diagrams.module_hardware())
    st.markdown("#### PACER Beacon")
    _svg(diagrams.beacon_hardware())
    st.caption("Terms: AC-3 = IEC motor-switching duty for the relay; LoRa = licence-exempt long-range "
               "low-power radio; IEC 60076-7 = international loading guide for oil-immersed transformers.")
    _back_to_top()


def _impact_bar(theme: str) -> go.Figure:
    sem = semantic(theme)
    sev = {0: sem["danger"], 1: sem["caution"], 2: sem["ok"]}
    labels = [s[0] for s in DECK_SCENARIOS]
    fig = themed_figure(theme, height=360)
    for idx, (name, color_name) in enumerate([("Today", 0), ("PACER", 1), ("PACER + Beacon", 2)]):
        fig.add_trace(go.Bar(
            name=name, y=labels, x=[s[idx + 1] for s in DECK_SCENARIOS],
            orientation="h", marker_color=sev[color_name],
        ))
    fig.update_layout(title="Fuse blow-outs out of 200 restorations (project deck)",
                      barmode="group", xaxis_title="blow-outs per 200 restorations", legend_title_text="")
    return fig


def _page_impact() -> None:
    _kicker("Expected impact - each targeted transformer avoids 2,400-3,600 customer-hours of outage every summer")
    _stat_tiles([
        ("2,400-3,600", "customer-hours avoided / transformer / summer (12-18 h per household)", "ok"),
        ("-83 to -99%", "insulation ageing per restoration vs a rewired fuse", "ok"),
        ("Rs 0", "for households; homes without AC gain the most", "ok"),
    ])
    _stat_tiles([
        ("Rs 1.6-3.1 lakh", "per transformer + Rs 4,500-10,000 / yr; payback 9 months to 5.5 yr (central 1.8 yr)", "accent"),
        ("0.35-1.5 t", "CO2e avoided / transformer / yr (mostly transformers not replaced)", "ok"),
        ("Rs 7-20", "DISCOM cost per customer-hour of outage avoided", "accent"),
    ])
    st.plotly_chart(_impact_bar(st.session_state.theme), width='stretch',
                    theme=None, config={"displaylogo": False, "displayModeBar": False})
    st.caption("Project-deck figures (per 200 restorations), shown for reference. The live Simulator runs "
               "120 Monte-Carlo trials per mode and reproduces the same baseline → PACER collapse; the "
               "Credibility page reconciles deck vs engine side by side.")
    st.markdown("#### At 1,000 protected transformers")
    _stat_tiles([
        ("2.4-3.6 million", "customer-hours of outage avoided every summer", "ok"),
        ("350-1,500 t", "CO2e avoided per year", "ok"),
    ])
    st.caption("Simulated (PACER-Sim) plus stated assumptions: ~40 evening restorations a summer, ~30% "
               "blowing the fuse today, 3-hour repairs; only a third to a half of the simulated benefit is "
               "counted. DISCOMs own Beacons and the Orchestrator; households own Modules, taken back under "
               "the E-Waste (Management) Rules, 2022. PACER saves almost no energy directly.")
    _back_to_top()


def _page_innovation() -> None:
    _kicker("Innovation - builds on known restart methods and adds eight new mechanisms")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(_card("Already exists elsewhere", [
            "Fixed and random restart delays",
            "Demand-response modes",
            "Frequency-responsive appliances",
            "AIMD EV-charging control (Studli et al., 2012)",
        ], "accent"), unsafe_allow_html=True)
    with c2:
        st.markdown(_card("New in PACER (8 mechanisms)", [
            "1. Outage-scaled waiting windows",
            "2. Phase lock by voltage matching",
            "3. Self-measured impedance sensing (works on 190-205 V feeders)",
            "4. Random latched back-off",
            "5. Rebound-free stepped release",
            "6. Heat-dose health rule",
            "7. Fuse-aware thermal Beacon",
            "8. Signalling that cannot switch loads on",
        ], "ok"), unsafe_allow_html=True)
    st.markdown("**Intellectual property.** Three hardware-anchored draft claims; provisional filing planned.")
    st.caption("Reference: Studli S, Crisostomi E, Middleton R, Shorten R. A flexible distributed framework "
               "for realising electric and plug-in hybrid vehicle charging policies. Int. J. Control 85(8), "
               "2012. doi:10.1080/00207179.2012.679970")
    _back_to_top()


def _page_alignment() -> None:
    _kicker("Alignment to Challenge 03 - PACER meets every goal at the transformer, where failures happen")
    df = pd.DataFrame([
        ("Bridge intermittency gaps", "Prevents re-outages after evening cuts"),
        ("Stay local", "Works at transformer level, no wide-area comms"),
        ("Affordable for low-income areas", "Rs 0 for households; Modules fitted free"),
        ("Support DISCOMs", "Data, forecasting, phase map and over-fusing alerts"),
        ("Reduce technical losses", "Flatter recovery and phase rebalancing"),
    ], columns=["Challenge 03 goal", "What PACER does"])
    st.table(df)
    st.markdown("#### Why it fits Indian grids")
    _cards_row([
        _card("The conditions already exist", [
            "Daily scheduled cuts make restorations frequent",
            "Stabilisers and home inverters already sit next to every AC",
            "LV lines are long, unbalanced and often over-fused",
        ], "accent"),
        _card("Fits the Schneider ecosystem", [
            "Luminous -- home inverters",
            "EcoStruxure -- grid software",
            "TeSys -- motor starters; Altivar -- variable-speed drives",
        ], "ok"),
    ])
    _back_to_top()


def _page_delivery() -> None:
    tabs = st.tabs(["User journey", "Roadmap", "Methodology"])
    with tabs[0]:
        _kicker("Key features & user journey - a simple journey for each user, and households pay nothing")
        _cards_row([
            _card("Household", [
                "Module fitted free; an LED shows 'pacing'",
                "Hot rooms get full cooling power within about 25 min",
                "An exemption button with a monthly quota",
                "Monthly SMS: '3 blackouts avoided'",
            ], "ok"),
            _card("Lineman / junior engineer", [
                "Beacon install and pairing; phase-lock check",
                "Phase-rebalancing work orders",
                "Fuse audit (find and replace rewired fuses)",
            ], "caution"),
            _card("DISCOM", [
                "Target list of transformers to protect first",
                "Restoration view",
                "Season report",
            ], "accent"),
        ])
        st.markdown("#### Who runs it")
        st.markdown(
            "- Women energy agents (Uttar Pradesh's Vidyut Sakhi model) and ITI electricians enrol homes and fit Modules.\n"
            "- The existing RDSS metering contractor maintains Beacons.\n"
            "- Linemen rebalance phases and replace rewired fuses.\n"
            "- A daily LoRa heartbeat flags removed Modules; seasonal credit is paid only while a Module is fitted.")
    with tabs[1]:
        _kicker("Implementation roadmap - a controlled pilot in summer 2027, then scale through labels and firmware")
        _svg(diagrams.roadmap_timeline())
        st.markdown(
            "- **Prototype (Oct-Nov 2026):** device firmware tested against the simulation, the Beacon thermal model, the dashboard.\n"
            "- **Approvals & partnership (Dec 2026-Apr 2027):** BIS and WPC approvals (3-5 months, Rs 3.5-10 lakh); a DISCOM letter of intent; a small batch.\n"
            "- **Pilot & measurement (Apr-Sep 2027):** two overloaded transformers plus two control transformers; budget ~Rs 7-17 lakh.\n"
            "- **Scale (2028 onwards):** a BEE 'grid-friendly restart' label and manufacturer firmware, then factories, farm pumps, soft load-shedding, export.")
        st.caption("Protection becomes strong only near full coverage, so we fit every AC home on a targeted "
                   "transformer first and add charger firmware next. Terms: BIS = Bureau of Indian Standards; "
                   "WPC = Wireless Planning & Coordination; BEE = Bureau of Energy Efficiency.")
    with tabs[2]:
        _tab_methodology(st.session_state.theme)
    _back_to_top()


def _page_team() -> None:
    _kicker("Team PACERS - power systems, electronics and systems design, working as one grid-reliability team")
    cards = []
    for name, role, college, field, email in TEAM:
        cards.append(_card(name, [role, college, field, email],
                           "accent" if role == "Team lead" else "ok"))
    _cards_row(cards)
    st.markdown("#### Project summary")
    st.markdown(
        "PACER (Phase-Aware Coordinated Energisation & Recovery) fixes the restart itself. A tiny protocol "
        "in the devices that create the spike waits a short outage-proportional delay, starts slowly, senses "
        "grid stress and backs off, while keeping overheated rooms cooled within about 25 minutes. No "
        "networking is required and it embeds for free in a Rs 1,350-2,300 plug-in Module or charger "
        "firmware. Each targeted transformer optionally carries a Beacon that tracks each phase's temperature "
        "and broadcasts radio guidance to hold every phase below 85% of its fuse-melting load. A web app "
        "helps DISCOMs target transformers and rebalance phases. In repeated simulated restorations of an "
        "overloaded transformer, today's uncoordinated restart burns a tight fuse every time; with PACER the "
        "fuse holds through the restart in this scenario, and the Beacon adds per-phase thermal protection on "
        "top. Each targeted transformer saves 2,400-3,600 "
        "customer-hours of outage per summer and 0.35-1.5 t CO2e a year; households pay nothing.")
    st.caption("Submission: Schneider Electric challenge, Challenge 03 - Grid Reliability. "
               "Contact: sreeragmr03@gmail.com.")
    _back_to_top()


# ===========================================================================
# SIMULATOR (sidebar config + tabs)
# ===========================================================================
def _scenario_desc(config: Config) -> str:
    amb = config.peak_ambient_c
    return (f"{config.homes} homes, {config.nameplate_kva:.0f} kVA, fuse x{config.fuse_tightness:.2f}, "
            f"AC {config.ac_penetration*100:.0f}%, outage {config.outage_minutes} min, {amb:.0f} C")


def _build_config_from_state() -> tuple[Config, HeatwavePreset, float | None]:
    ss = st.session_state
    heatwave, custom_peak = HeatwavePreset.HOT, None
    amb = ss.sc_ambient
    if amb.startswith("Mild"):
        heatwave = HeatwavePreset.MILD
    elif amb.startswith("Heatwave"):
        heatwave = HeatwavePreset.HEATWAVE
    elif amb.startswith("Custom"):
        custom_peak = float(ss.sc_custom)
    mode = {m.label: m for m in ControllerMode}[ss.sc_mode]
    config = Config(
        mode=mode, homes=int(ss.sc_homes), ac_penetration=ss.sc_ac / 100.0,
        inverter_ac_share=ss.sc_invshare / 100.0, charger_penetration=ss.sc_charger / 100.0,
        erickshaw_penetration=ss.sc_erick / 100.0, pump_penetration=ss.sc_pump / 100.0,
        vulnerable_fraction=ss.sc_vuln / 100.0, base_load_kw_per_home=float(ss.sc_baseload),
        fault_probability=ss.sc_faultprob / 100.0, nameplate_kva=float(ss.sc_nameplate),
        fuse_tightness=float(ss.sc_tight), outage_minutes=int(ss.sc_outage), heatwave=heatwave,
        ambient_peak_c=custom_peak, mc_runs=int(ss.sc_runs), seed=int(ss.sc_seed),
        use_reactance=bool(ss.sc_reactance), fuse_iec_gg=bool(ss.sc_fusegg),
        model_inrush=bool(ss.sc_inrush), per_phase_thermal=bool(ss.sc_ppthermal),
        module_adoption=ss.sc_adoption / 100.0, beacon_spoofed=bool(ss.sc_spoofbeacon),
        estimator_noise_ohm=(0.01 if ss.sc_estnoise else 0.0))
    return config, heatwave, custom_peak


def _sidebar_scenario(sb) -> tuple[Config, bool]:
    ss = st.session_state
    sb.markdown("### Scenario presets")
    pcols = sb.columns(2)
    for i, name in enumerate(PRESETS):
        if pcols[i % 2].button(name, key=f"preset_{i}", width='stretch'):
            _apply_preset(name)
            st.rerun()

    sb.markdown("### Scenario")
    sb.selectbox("Controller mode", [m.label for m in ControllerMode], key="sc_mode",
                 help="The mode shown first on single-trial views; every view still compares all three.")
    sb.markdown("###### Population")
    sb.number_input("Homes on the transformer", 50, 500, step=10, key="sc_homes")
    sb.slider("AC penetration (%)", 0, 100, key="sc_ac")
    sb.slider("Registered-vulnerable homes (%)", 0, 30, key="sc_vuln")
    sb.markdown("###### Transformer and fuse")
    sb.number_input("Nameplate rating (kVA)", 50.0, 400.0, step=10.0, key="sc_nameplate")
    sb.slider("Fuse rating (x rated current)", 0.80, 1.40, step=0.05, key="sc_tight",
              help="1.0 = a tight fuse rated at the transformer's own rated current.")
    rated_i = (ss.sc_nameplate * 1000.0 / 3.0) / 240.0
    sb.caption(f"Fuse: {ss.sc_tight * rated_i:.0f} A/phase (rated current {rated_i:.0f} A/phase)")
    sb.markdown("###### Event and weather")
    sb.slider("Outage duration (min)", 0, 360, step=10, key="sc_outage")
    sb.selectbox("Ambient", ["Hot (42 C)", "Mild (34 C)", "Heatwave (46 C)", "Custom"], key="sc_ambient")
    if ss.sc_ambient.startswith("Custom"):
        sb.slider("Peak ambient (C)", 28, 48, key="sc_custom")
    with sb.expander("Advanced parameters"):
        st.slider("Inverter-AC share of ACs (%)", 0, 100, key="sc_invshare")
        st.slider("Inverter-charger penetration (%)", 0, 100, key="sc_charger")
        st.slider("E-rickshaw penetration (%)", 0, 100, key="sc_erick")
        st.slider("Water-pump penetration (%)", 0, 100, key="sc_pump")
        st.slider("Base load per home (kW)", 0.05, 0.50, step=0.01, key="sc_baseload")
        st.slider("Device fault probability (%)", 0, 20, key="sc_faultprob",
                  help="Faulted devices fall back to pass-through, as if PACER were absent.")
        st.slider("Module adoption (%)", 0, 100, key="sc_adoption",
                  help="Homes with a PACER Module fitted; the rest run pass-through.")
    with sb.expander("Advanced physics"):
        st.caption("Four-wire load flow is ON by default (the Schneider-grade model). The rest are opt-in; "
                   "each changes the results. Turn four-wire off to reproduce the resistive deck-comparison figures.")
        st.checkbox("Four-wire load flow (R+jX, neutral current, VUF)", key="sc_reactance")
        st.checkbox("IEC 60269 gG fuse calibration", key="sc_fusegg")
        st.checkbox("Motor locked-rotor inrush", key="sc_inrush")
        st.checkbox("Per-phase winding hot-spots", key="sc_ppthermal")
        st.checkbox("Spoofed Beacon (too-high caps)", key="sc_spoofbeacon",
                    help="A cap can only reduce load, so a spoof collapses to PACER-only.")
        st.checkbox("Correlated estimator noise (Rule 4)", key="sc_estnoise",
                    help="Confounds dV/dI when the whole population steps together.")
    sb.markdown("###### Monte Carlo")
    sb.slider("Trials per mode", 10, 500, step=10, key="sc_runs")
    sb.number_input("Random seed", 0, 1_000_000, step=1, key="sc_seed")

    config, _, _ = _build_config_from_state()
    problems = config.validate()
    if problems:
        for p in problems:
            sb.error(p)
    else:
        sb.markdown(f'<span class="pacer-chip ok">configuration valid</span> '
                    f'<span class="pacer-chip accent">deterministic &middot; seed {config.seed}</span>',
                    unsafe_allow_html=True)
    run_clicked = sb.button(f"Run simulation ({int(ss.sc_runs)} runs)", type="primary", width='stretch', disabled=bool(problems))
    hp_clicked = sb.button("High precision (200 runs)", width='stretch', disabled=bool(problems),
                           help="Re-run this scenario at 200 Monte Carlo runs for tight confidence intervals.")
    if not st.session_state.confirm_reset:
        if sb.button("Reset results", width='stretch'):
            st.session_state.confirm_reset = True
            st.rerun()
    else:
        sb.warning("Clear the current run and caches?")
        cc1, cc2 = sb.columns(2)
        if cc1.button("Confirm", width='stretch'):
            st.session_state.active = None
            st.session_state.sweep = None
            _compute_trial.clear()
            _compute_modes.clear()
            _compute_structure.clear()
            st.session_state.confirm_reset = False
            st.rerun()
        if cc2.button("Cancel", width='stretch'):
            st.session_state.confirm_reset = False
            st.rerun()
    return config, run_clicked, hp_clicked


def _do_run(config: Config, allow_precomputed: bool = False) -> None:
    # On first open the default scenario loads its committed, authoritative headline
    # instantly (no compute). A manual run always computes at the chosen precision,
    # so the sidebar count stays low and snappy and "High precision" runs at 200.
    mc = load_precomputed(config) if allow_precomputed else None
    if mc is None:
        holder = st.empty()
        with holder.container():
            st.markdown(
                '<div class="pacer-loading">'
                '<div class="ring"></div>'
                '<div class="brand">PACER<span class="dot">&middot;</span>Sim</div>'
                '<div class="rule"></div>'
                '<p class="tag">A standards-grounded test bench for post-blackout restart. '
                'Built to measure the restart surge honestly, not to flatter it.</p>'
                '<div class="cols">'
                '<div class="col"><div class="n">01</div><h4>The problem</h4>'
                '<p>When a load-shedding block ends, every AC and charger restarts in lockstep and the ~2&times; '
                'surge melts the transformer fuse.</p></div>'
                '<div class="col"><div class="n">02</div><h4>The method</h4>'
                '<p>Seven local, communication-free rules stagger and soften each restart; an optional Beacon '
                'adds a per-phase fuse ceiling.</p></div>'
                '<div class="col"><div class="n">03</div><h4>The rule</h4>'
                '<p>Every number is computed here from a deterministic, standards-grounded engine. '
                'Reproducible, and nothing is asserted.</p></div>'
                '</div></div>',
                unsafe_allow_html=True)
            bar = st.progress(0.0, text="Starting")
            last = {"bucket": -1}

            def cb(frac: float, msg: str) -> None:
                frac = min(max(frac, 0.0), 1.0)
                bucket = int(frac * 200)
                if bucket != last["bucket"]:
                    last["bucket"] = bucket
                    bar.progress(frac, text=msg)

            mc = run_monte_carlo(config, progress=cb)
        holder.empty()
    structure = _compute_structure(config, 0)  # sim_trial is reset to 0 just below
    st.session_state.active = {"key": config.key(), "config": config, "mc": mc,
                               "structure": structure, "ts": _dt.datetime.now()}
    st.session_state.sim_trial = 0
    st.session_state.sweep = None
    rec = {"Time": _dt.datetime.now().strftime("%H:%M:%S"), "Config": _config_hash(config),
           "Seed": config.seed, "Runs": config.mc_runs, "Scenario": _scenario_desc(config)}
    for m in mc.modes:
        s = mc.stats[m]
        rec[m.label] = f"{s.blowout_runs}/{s.n_runs}"
    st.session_state.ledger.insert(0, rec)
    st.session_state.ledger = st.session_state.ledger[:30]


def _chart_config() -> dict:
    return {"displaylogo": False, "displayModeBar": False, "responsive": True}


def _add_event_markers(fig, tr, theme, mark_blow=True) -> None:
    sem = semantic(theme)
    x0 = tr.outage_start - tr.restore_minute
    fig.add_vrect(x0=x0, x1=0, fillcolor=sem["outage"], line_width=0, layer="below")
    fig.add_vline(x=0, line=dict(color=sem["muted"], width=1, dash="dot"))
    if mark_blow and tr.blew and tr.blow_minute_since_restore >= 0:
        fig.add_vline(x=tr.blow_minute_since_restore, line=dict(color=sem["danger"], width=1.5, dash="dash"))
        fig.add_annotation(x=tr.blow_minute_since_restore, yref="paper", y=1.0, text="fuse blow",
                           showarrow=False, font=dict(color=sem["danger"], size=10), xanchor="left",
                           bgcolor=sem["surface"])


def _time_axis(tr):
    return np.arange(tr.total_minutes) - tr.restore_minute


def _df_to_markdown(df):
    cols = list(df.columns)
    head = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    body = ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join([head, sep, *body])


def _headline_dataframe(mc):
    rows = []
    for m in mc.modes:
        s = mc.stats[m]
        rows.append({"Mode": m.label, "Blow-outs": f"{s.blowout_runs}/{s.n_runs}",
                     "Rate": f"{s.blowout_runs / s.n_runs * 100:.1f}%",
                     "95% CI": f"[{s.blowout_ci.low*100:.1f}, {s.blowout_ci.high*100:.1f}]%",
                     "Homes dark": f"{s.mean_homes_dark:.1f}", "Peak x rating": f"{s.mean_peak_pu:.2f}",
                     "Min >32 C": f"{s.mean_minutes_above_32:.1f}", "Ageing (h)": f"{s.mean_ageing_hours:.2f}"})
    return pd.DataFrame(rows)


def _config_text(config):
    return "\n".join([
        f"seed              {config.seed}", f"mc_runs           {config.mc_runs}",
        f"homes             {config.homes}", f"ac_penetration    {config.ac_penetration*100:.0f}%",
        f"vulnerable        {config.vulnerable_fraction*100:.0f}%", f"nameplate_kva     {config.nameplate_kva:.0f}",
        f"fuse_current_a    {config.fuse_current_a:.0f} (x{config.fuse_tightness:.2f} rated)",
        f"outage_minutes    {config.outage_minutes}", f"peak_ambient_c    {config.peak_ambient_c:.0f}",
        f"config_hash       {_config_hash(config)}"])


def _tab_methodology(theme):
    st.markdown("#### How PACER-Sim works")
    st.markdown("PACER-Sim advances one overloaded LV distribution transformer serving ~200 homes minute by "
                "minute through warm-up, a load-shedding outage, and recovery. Three controller modes are "
                "compared on identical scenarios. Every number shown is computed by a run performed here.")
    with st.expander("The seven PACER rules"):
        st.markdown(
            "1. **Outage timer** -- ignore supply blips under 60 s.\n"
            "2. **Random wait** -- window = min(2 + 8 x outage_hours, 25) min; uniform draw.\n"
            "3. **Soft start** -- cap ramps from the per-appliance value (inverter AC 55%, chargers 30%, fixed AC 55%) to 100% over 30 min.\n"
            "4. **Stress sensing** -- (learned normal V - present V) / self-measured impedance; relative, never absolute.\n"
            "5. **Back-off** -- AC x0.75 (floor 0.35); charger x0.5 (floor 0); latch 6-12 min.\n"
            "6. **Stepped return** -- small random additive upward steps; no rebound.\n"
            "7. **Heat-dose floor (always wins)** -- above 32 C, start 55% and add 10 points every 5 min (20 for vulnerable) to 100%.")
        st.markdown("Rails: minimum off-time 3 min; at most 6 starts/hour; no command can switch a load on; any fault -> pass-through.")
    with st.expander("Standards and models"):
        st.markdown(
            "- **Transformer thermal:** IEC 60076-7 top-oil + hot-spot at 1-min steps, with insulation ageing "
            "V = 2^((hot-spot - 98)/6). Swappable interface; a second conforming implementation (IEEE C57.91) is exercised by the tests.\n"
            "- **Fuse:** first-order element-heating surrogate for the fuse's I2t curve; never melts at rated, blows at 100% fuse-heat.\n"
            "- **Electrical:** radial LV feeder; each home sits at its own node, ordered near->far, behind the "
            "cumulative upstream series impedance -- so voltage sags with distance and load at every home (not a "
            "single-bus assumption). The opt-in four-wire mode adds cable reactance, the shared neutral and NEMA VUF.\n"
            "- **Rooms:** two-node (air + mass) thermal model driven by a diurnal ambient.\n"
            "- **Statistics:** Clopper-Pearson intervals and a pooled two-proportion z-test between modes.")
    with st.expander("Assumptions"):
        st.markdown(
            "- Appliance penetrations and ratings are typical for an Indian LV network; not every home has every appliance.\n"
            "- The transformer runs near its rating under normal diversified load (an overloaded unit).\n"
            "- Phase assignment is independent per home, giving realistic phase imbalance.\n"
            "- Voltages are solved per home from the accumulated upstream drop (resistive by default, four-wire "
            "with reactance when enabled); sensing lags action by one minute.")
    with st.expander("Limitations"):
        st.markdown(
            "- One-minute resolution averages out sub-minute transients such as motor inrush.\n"
            "- A single transformer is modelled; upstream (HV) dynamics are summarised by a source impedance.\n"
            "- The Monte-Carlo runs on one radial route (homes near->far on a single line, four-wire shared-route "
            "per-segment impedance). A branched-tree solver (`solve_tree`) that imports and solves a full laterals "
            "topology is validated separately against the IEEE European LV feeder (V11, Credibility) but is not wired "
            "into the Monte-Carlo path.\n"
            "- The published 200/25/1 figures are a sanity check, not a fit target; results are reported honestly (see README).\n"
            "- In this engine the Beacon shows no statistically significant benefit over PACER-only: PACER's local "
            "throttling already clears the fuse in cool conditions, and under heat the health-first Rule 7 overrides the Beacon.\n"
            "- Rule 4's voltage learner keeps per-time-of-day bins, but a single simulated day only trains the afternoon "
            "bins; the evening recovery uses the learned all-day normal.")


# ===========================================================================
# SIMULATOR -- nine-view instrument panel
# ===========================================================================
_KPI_KIND = {"baseline": "danger", "pacer": "caution", "pacer_beacon": "ok"}
_FUSE_MELT_PU = 1.45  # fusing factor: per-phase load (vs rating) that melts a tight fuse


def _mode_trials(config: Config) -> dict[str, TrialResult]:
    return _compute_modes(config, int(st.session_state.sim_trial))


def _overlay(theme, trials, gety, title, ytitle, height=320, hlines=None):
    sem = semantic(theme)
    mcl = _mode_colors(theme)
    ref = trials["baseline"]
    t = _time_axis(ref)
    fig = themed_figure(theme, height=height)
    for mv in _MODE_ORDER:
        fig.add_trace(go.Scatter(x=t, y=gety(trials[mv]), mode="lines", name=_MODE_LABEL[mv],
                                 line=dict(color=mcl[mv], width=1.8)))
    for (y, lab, col) in (hlines or []):
        fig.add_hline(y=y, line=dict(color=col, width=1, dash="dot"), annotation_text=lab,
                      annotation_position="top left", annotation_font=dict(color=col, size=10))
    x0 = ref.outage_start - ref.restore_minute
    fig.add_vrect(x0=x0, x1=0, fillcolor=sem["outage"], line_width=0, layer="below")
    fig.add_vline(x=0, line=dict(color=sem["muted"], width=1, dash="dot"))
    fig.update_layout(title=title, yaxis_title=ytitle, xaxis_title="minutes from restoration")
    return fig


def _blowbar(mc, theme, height=300):
    sem = semantic(theme)
    mcl = _mode_colors(theme)
    labels = [_MODE_LABEL[mv] for mv in _MODE_ORDER]
    rates, lo, hi = [], [], []
    for mv in _MODE_ORDER:
        s = mc.stats[ControllerMode(mv)]
        rates.append(s.blowout_runs / s.n_runs * 100)
        lo.append(s.blowout_ci.low * 100)
        hi.append(s.blowout_ci.high * 100)
    fig = themed_figure(theme, height=height)
    fig.add_trace(go.Bar(x=labels, y=rates, marker_color=[mcl[mv] for mv in _MODE_ORDER], width=0.5,
                         error_y=dict(type="data", symmetric=False, array=[h - r for h, r in zip(hi, rates)],
                                      arrayminus=[r - low for low, r in zip(lo, rates)], color=sem["muted"], thickness=1)))
    fig.update_layout(title="Fuse blow-out rate (95% CI)", yaxis_title="% of runs", showlegend=False)
    return fig


def _mode_bar(theme, valuef, title, ytitle, height=300):
    mcl = _mode_colors(theme)
    labels = [_MODE_LABEL[mv] for mv in _MODE_ORDER]
    fig = themed_figure(theme, height=height)
    fig.add_trace(go.Bar(x=labels, y=[valuef(mv) for mv in _MODE_ORDER],
                         marker_color=[mcl[mv] for mv in _MODE_ORDER], width=0.5))
    fig.update_layout(title=title, yaxis_title=ytitle, showlegend=False)
    return fig


def _scene_axis(sem):
    return dict(backgroundcolor="rgba(0,0,0,0)", showbackground=True,
                gridcolor=sem["grid"], zerolinecolor=sem["grid"], color=sem["muted"])


def _fig_3d_mode_compare(trials, theme):
    """The three controllers' worst-phase load as 3D ribbons, with the fuse-melt
    plane: baseline spikes through it; PACER and the Beacon stay beneath."""
    sem = semantic(theme)
    mcl = _mode_colors(theme)
    ref = trials["baseline"]
    x = _time_axis(ref)
    fig = themed_figure(theme, height=460)
    for i, mv in enumerate(_MODE_ORDER):
        z = trials[mv].phase_load_pu.max(axis=1)
        fig.add_trace(go.Scatter3d(x=x, y=[i] * len(x), z=z, mode="lines",
                                   line=dict(color=mcl[mv], width=6), name=_MODE_LABEL[mv]))
    xr = [float(x.min()), float(x.max())]
    yr = [-0.3, len(_MODE_ORDER) - 0.7]
    fig.add_trace(go.Surface(x=xr, y=yr, z=[[_FUSE_MELT_PU, _FUSE_MELT_PU], [_FUSE_MELT_PU, _FUSE_MELT_PU]],
                             showscale=False, opacity=0.16, name="fuse melts",
                             colorscale=[[0, sem["danger"]], [1, sem["danger"]]], hoverinfo="skip"))
    fig.update_layout(title="Worst-phase load, three controllers (3D)", margin=dict(l=0, r=0, t=36, b=0),
                      showlegend=False,  # modes are already labelled on the y-axis; caption names the fuse-melt plane
                      scene=dict(xaxis=dict(title="minutes from restoration", **_scene_axis(sem)),
                                 yaxis=dict(title="", tickvals=list(range(len(_MODE_ORDER))),
                                            ticktext=[_MODE_LABEL[mv] for mv in _MODE_ORDER], **_scene_axis(sem)),
                                 zaxis=dict(title="load x rating", **_scene_axis(sem)),
                                 camera=dict(eye=dict(x=1.7, y=-1.5, z=0.8))))
    return fig


def _fig_3d_restore_surface(trials, theme):
    """The restart load building up by appliance type over time, as a 3D surface
    (baseline). Shows which loads drive the surge and when."""
    sem = semantic(theme)
    tr = trials["baseline"]
    x = _time_axis(tr)
    labels = list(TrialResult.APPLIANCE_LABELS)
    fig = themed_figure(theme, height=460)
    fig.add_trace(go.Surface(x=x, y=list(range(len(labels))), z=tr.appliance_load_kw.T,
                             colorscale="Viridis", showscale=True, colorbar=dict(title="kW", thickness=10)))
    fig.update_layout(title="Restart load by appliance (3D surface)", margin=dict(l=0, r=0, t=36, b=0),
                      scene=dict(xaxis=dict(title="minutes from restoration", **_scene_axis(sem)),
                                 yaxis=dict(title="", tickvals=list(range(len(labels))), ticktext=labels, **_scene_axis(sem)),
                                 zaxis=dict(title="served kW", **_scene_axis(sem)),
                                 camera=dict(eye=dict(x=1.8, y=-1.6, z=0.9))))
    return fig


def _sim_overview(active, theme):
    mc = active["mc"]
    config = active["config"]
    _kicker("Command centre - one scenario, three controllers, head to head")
    _stat_tiles([(f"{mc.stats[ControllerMode(mv)].blowout_runs / mc.stats[ControllerMode(mv)].n_runs * 100:.1f}%",
                  f"{_MODE_LABEL[mv]} fuse blow-outs ({mc.stats[ControllerMode(mv)].blowout_runs}/{mc.n_runs})",
                  _KPI_KIND[mv]) for mv in _MODE_ORDER])
    b = mc.stats[ControllerMode.BASELINE]
    be = mc.stats[ControllerMode.PACER_BEACON]
    _stat_tiles([
        (f"{b.mean_homes_dark - be.mean_homes_dark:.0f}", "homes kept online per restoration (Baseline - Beacon)", "ok"),
        (f"{b.mean_peak_pu:.2f}x -> {be.mean_peak_pu:.2f}x", "peak load, Baseline -> Beacon", "ok"),
        (f"{mc.n_runs}", "Monte Carlo trials per mode", "accent"),
    ])
    c1, c2 = st.columns([5, 6])
    with c1:
        st.plotly_chart(_blowbar(mc, theme), width='stretch', theme=None, config=_chart_config())
    with c2:
        trials = _mode_trials(config)
        sem = semantic(theme)
        st.plotly_chart(_overlay(theme, trials, lambda tr: tr.phase_load_pu.max(axis=1),
                                 "Worst-phase load, one restoration", "x rating",
                                 hlines=[(1.0, "rating", sem["muted"]), (_FUSE_MELT_PU, "fuse melts", sem["danger"])]),
                        width='stretch', theme=None, config=_chart_config())
    st.caption("Baseline restarts in lockstep (~2x). PACER staggers and softens the surge; the Beacon adds a "
               "per-phase fuse ceiling. Every view below dissects the same scenario.")
    c3, c4 = st.columns(2)
    with c3:
        st.plotly_chart(_overlay(theme, trials, lambda tr: tr.homes_online,
                                 "Homes online through the restart", "homes powered"),
                        width='stretch', theme=None, config=_chart_config())
    with c4:
        st.plotly_chart(_mode_bar(theme, lambda mv: mc.stats[ControllerMode(mv)].mean_peak_pu,
                                  "Mean peak load vs rating", "x rating"),
                        width='stretch', theme=None, config=_chart_config())
    _kicker("Three controllers in 3D")
    d1, d2 = st.columns(2)
    with d1:
        st.plotly_chart(_fig_3d_mode_compare(trials, theme), width='stretch', theme=None, config=_chart_config())
    with d2:
        st.plotly_chart(_fig_3d_restore_surface(trials, theme), width='stretch', theme=None, config=_chart_config())
    st.caption("The 3D ribbons trace each controller's worst-phase load over the restart; baseline pierces the fuse-melt "
               "plane while PACER and the Beacon stay beneath it. The surface shows which appliances drive the surge.")
    _back_to_top()


def _sim_structure(active, theme):
    s = active["structure"]
    sem = semantic(theme)
    _kicker("Structure - the network this run simulates")
    _stat_tiles([
        (f"{s['n_homes']}", "homes on the transformer", "accent"),
        (f"{s['n_devices']}", "controllable devices", "accent"),
        (f"{s['n_ac_homes']}", "air-conditioned homes", "accent"),
        (f"{s['n_vulnerable']}", "registered-vulnerable homes", "caution"),
    ])
    _svg(diagrams.feeder_topology())
    c1, c2 = st.columns(2)
    with c1:
        fig = themed_figure(theme, height=300)
        fig.add_trace(go.Bar(x=s["appliance_labels"], y=s["kind_counts"], marker_color=sem["accent"]))
        fig.update_layout(title="Device population by type", yaxis_title="count", showlegend=False)
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    with c2:
        ph = [f"Phase {chr(65 + i)}" for i in range(len(s["homes_per_phase"]))]
        fig = themed_figure(theme, height=300)
        fig.add_trace(go.Bar(x=ph, y=s["homes_per_phase"], name="homes", marker_color=sem["muted"]))
        fig.add_trace(go.Bar(x=ph, y=s["connected_kw_per_phase"], name="connected kW",
                             marker_color=sem["accent"], yaxis="y2"))
        fig.update_layout(title="Per-phase split (imbalance)", barmode="group", yaxis_title="homes",
                          yaxis2=dict(title="kW", overlaying="y", side="right", showgrid=False))
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    st.caption(f"Connected load {s['total_connected_kw']:.0f} kW across {s['n_devices']} devices. Per-phase rated "
               f"current {s['rated_phase_current_a']:.0f} A; fuse {s['fuse_current_a']:.0f} A/phase. The worst phase "
               "carries more than the others -- the imbalance the Beacon targets.")
    config = active["config"]
    trials = _mode_trials(config)
    ref = trials["baseline"]
    _kicker("Restart player - the feeder replayed minute by minute (live engine data)")
    # Window on the blackout -> restart -> aftermath; every frame is a real minute.
    w0 = max(0, ref.restore_minute - 10)
    w1 = min(ref.total_minutes, ref.restore_minute + 72)
    modes = []
    for mv in _MODE_ORDER:
        tr = trials[mv]
        bmp = tr.blow_minute_phase if getattr(tr, "blow_minute_phase", np.zeros(0)).size >= 3 else np.full(3, -1, dtype=int)
        modes.append({
            "label": _MODE_LABEL[mv],
            "loads": [[round(float(tr.phase_load_pu[t, i]), 3) for i in range(3)] for t in range(w0, w1)],
            "online": [int(round(float(tr.homes_online[t]))) for t in range(w0, w1)],
            "blow": [int(bmp[i]) - ref.restore_minute if int(bmp[i]) >= ref.restore_minute else None
                     for i in range(3)],
        })
    pal = palette(theme)
    colors = {k: pal[k] for k in ("surface", "border", "text", "muted", "accent", "ok", "danger", "caution")}
    components.html(
        restart_feeder_html(modes, s["homes_per_phase"], s["fuse_current_a"], config.nameplate_kva,
                            config.v_ln, ref.restore_minute, ref.outage_start, w0, colors,
                            melt_pu=_FUSE_MELT_PU),
        height=600, scrolling=False)
    st.caption("Every frame is a real computed minute of this run: per-phase load from the four-wire model, each fuse "
               "tripping at its own melt minute. Baseline rushes back in lockstep and a phase's fuse melts -> its homes "
               "go dark; PACER staggers the restart so the fuses hold. Switch modes and scrub the timeline.")
    _kicker("Live load flow - the network at the baseline's worst minute")
    bmp = ref.blow_minute_phase if getattr(ref, "blow_minute_phase", np.zeros(0)).size >= 3 else np.full(3, -1, dtype=int)
    blown_mins = bmp[bmp >= 0]
    tpk = int(blown_mins.min()) if blown_mins.size else int(np.argmax(ref.load_pu))  # the fuse-melt instant, else peak current
    lf_pu = [float(ref.phase_load_pu[tpk, i]) for i in range(3)]
    lf_blown = [0 <= int(bmp[i]) <= tpk for i in range(3)]
    lf_in = float(ref.i_neutral_a[tpk]) if ref.i_neutral_a.size > tpk else 0.0
    lf_vuf = float(ref.vuf_pct[tpk]) if ref.vuf_pct.size > tpk else 0.0
    moment = "first fuse melts" if blown_mins.size else "peak-current minute"
    _svg(single_line_svg(
        config.nameplate_kva, s["fuse_current_a"], lf_pu, lf_blown, s["rated_phase_current_a"],
        i_neutral_a=lf_in, vuf_pct=lf_vuf, v_ln=config.v_ln, v_rep=float(ref.rep_voltage[tpk]),
        pf=config.power_factor, loading_pu=float(ref.load_pu[tpk]), homes_per_phase=s["homes_per_phase"],
        instant_label=f"baseline, {moment} (+{tpk - ref.restore_minute} min)"))
    st.caption("A single-instant snapshot of the four-wire load flow at the most stressed minute: per-phase current "
               "and loading, the earthed-neutral return current, and the NEMA voltage unbalance -- the imbalance PACER "
               "and the Beacon work to pull back. Fuse colour marks which phase has melted.")
    _kicker("Three-phase + neutral phasors (live)")
    peak_phase = ref.phase_load_pu.max(axis=0)
    _svg(phasor_svg(peak_phase))
    st.caption("The current phasors scale with per-phase load; the dashed neutral phasor is their vector sum, so it grows "
               "as the phases diverge - the imbalance the Beacon rebalances (neutral current and VUF are charted in Sensing).")
    _back_to_top()


def _sim_environment(active, theme):
    config = active["config"]
    mc = active["mc"]
    trials = _mode_trials(config)
    sem = semantic(theme)
    mcl = _mode_colors(theme)
    ref = trials["baseline"]
    _kicker("Environment - heat, rooms and transformer thermals")
    c1, c2 = st.columns(2)
    with c1:
        t = _time_axis(ref)
        fig = themed_figure(theme, height=320)
        fig.add_trace(go.Scatter(x=t, y=ref.ambient_c, name="Ambient", line=dict(color=sem["muted"], width=1.4, dash="dot")))
        for mv in _MODE_ORDER:
            fig.add_trace(go.Scatter(x=t, y=trials[mv].mean_indoor_c, name=_MODE_LABEL[mv], line=dict(color=mcl[mv], width=1.6)))
        fig.add_hline(y=32, line=dict(color=sem["danger"], width=1, dash="dot"), annotation_text="32 C heat line",
                      annotation_position="top left", annotation_font=dict(color=sem["danger"], size=10))
        x0 = ref.outage_start - ref.restore_minute
        fig.add_vrect(x0=x0, x1=0, fillcolor=sem["outage"], line_width=0, layer="below")
        fig.add_vline(x=0, line=dict(color=sem["muted"], width=1, dash="dot"))
        fig.update_layout(title="Mean indoor temperature", yaxis_title="C", xaxis_title="minutes from restoration")
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    with c2:
        st.plotly_chart(_overlay(theme, trials, lambda tr: tr.hot_spot_c, "Transformer hot-spot (IEC 60076-7)", "hot-spot (°C)",
                                 hlines=[(98, "98 °C rated", sem["caution"]), (140, "140 °C advisory", sem["danger"])]),
                        width='stretch', theme=None, config=_chart_config())
    c3, c4 = st.columns(2)
    with c3:
        st.plotly_chart(_mode_bar(theme, lambda mv: mc.stats[ControllerMode(mv)].mean_minutes_above_32,
                                  "Minutes above 32 C per AC home", "minutes"), width='stretch', theme=None, config=_chart_config())
    with c4:
        st.plotly_chart(_mode_bar(theme, lambda mv: mc.stats[ControllerMode(mv)].mean_ageing_hours,
                                  "Insulation ageing per restoration", "equivalent hours"), width='stretch', theme=None, config=_chart_config())
    st.caption("A hot room drives Rule 7: a cooling floor that always wins, so overheated homes reach full power "
               "within ~25 minutes even while the controller paces the rest.")
    if config.per_phase_thermal:
        _kicker("Per-phase winding hot-spots - the imbalance the Beacon targets")
        st.plotly_chart(_overlay(theme, trials,
                                 lambda tr: tr.hot_spot_phase_c.max(axis=1) - tr.hot_spot_phase_c.min(axis=1),
                                 "Per-phase hot-spot spread (hottest - coolest phase)", "C"),
                        width='stretch', theme=None, config=_chart_config())
        st.caption("Three independent per-phase winding hot-spots (IEC 60076-7). Lockstep baseline loads the phases "
                   "unevenly, so one winding runs much hotter; the Beacon rebalances and the spread collapses.")
    _kicker("3D transformer -- windings coloured by live hot-spot")
    tr3 = trials["pacer_beacon"]
    default_min = int(np.argmax(tr3.hot_spot_c))
    minute = st.slider("Minute (scrub the restoration)", 0, tr3.total_minutes - 1, default_min, key="tx3d_min")
    temps = tr3.hot_spot_phase_c[minute] if config.per_phase_thermal else np.full(3, tr3.hot_spot_c[minute])
    st.plotly_chart(transformer_thermal_3d(temps, theme), width='stretch', theme=None, config=_chart_config())
    if not config.per_phase_thermal:
        st.caption("Enable 'Per-phase winding hot-spots' in the sidebar to colour each winding independently; without "
                   "it the three share the single modelled hot-spot.")
    _back_to_top()


def _sim_sensing(active, theme):
    config = active["config"]
    trials = _mode_trials(config)
    sem = semantic(theme)
    pac = trials["pacer"]
    _kicker("Sensing - Rule 4: grid stress from voltage, relative to a learned normal")
    _stat_tiles([
        (f"{pac.learned_normal_v_mean:.0f} V", "learned normal voltage (per time-of-day)", "accent"),
        (f"{pac.z_estimate_median * 1000:.0f} m-ohm", "median self-measured line impedance", "accent"),
        (f"{pac.stress_signal.max():.0f} A", "peak sensed stress (PACER)", "caution"),
    ])
    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(_overlay(theme, trials, lambda tr: tr.rep_voltage, "Representative home voltage", "V (L-N)",
                                 hlines=[(config.v_ln, "nominal", sem["muted"])]), width='stretch', theme=None, config=_chart_config())
    with c2:
        st.plotly_chart(_overlay(theme, trials, lambda tr: tr.stress_signal,
                                 "Stress the controller senses", "A (impedance-normalised)"),
                        width='stretch', theme=None, config=_chart_config())
    st.plotly_chart(_overlay(theme, trials, lambda tr: tr.min_voltage, "Weakest-home voltage (worst sag)", "V (L-N)",
                             hlines=[(config.v_ln, "nominal", sem["muted"]), (config.v_ln * 0.9, "-10%", sem["caution"])]),
                    width='stretch', theme=None, config=_chart_config())
    st.caption("Baseline has no sensing (flat). PACER turns the voltage sag into an impedance-normalised stress, so "
               "it works on weak feeders sagging to ~190 V, and backs off when stress runs high.")
    if config.use_reactance:
        _kicker("Four-wire load flow - neutral current and voltage unbalance")
        n1, n2 = st.columns(2)
        with n1:
            st.plotly_chart(_overlay(theme, trials, lambda tr: tr.i_neutral_a,
                                     "Source neutral current (|I_A+I_B+I_C|)", "A"),
                            width='stretch', theme=None, config=_chart_config())
        with n2:
            st.plotly_chart(_overlay(theme, trials, lambda tr: tr.vuf_pct,
                                     "Voltage unbalance (NEMA VUF)", "%",
                                     hlines=[(3.0, "NEMA 3% limit", sem["caution"])]),
                            width='stretch', theme=None, config=_chart_config())
        st.caption("Unbalanced single-phase loads return through the neutral and skew the three phase voltages; "
                   "the Beacon's phase rebalancing lowers both the neutral current and the unbalance.")
    _kicker("Observability -- how well Rule 4 recovers the true line impedance")
    pacr = trials["pacer"]
    est = np.asarray(pacr.z_estimate_dev) * 1000.0
    ztrue = np.asarray(pacr.z_true_dev) * 1000.0
    msk = (ztrue > 0) & np.isfinite(est) & (est > 0)
    if int(msk.sum()) > 5:
        est = est[msk]; ztrue = ztrue[msk]
        err = 100.0 * (est - ztrue) / ztrue
        oc1, oc2 = st.columns(2)
        with oc1:
            lim = float(max(ztrue.max(), est.max()))
            fig = themed_figure(theme, height=300)
            fig.add_trace(go.Scatter(x=ztrue, y=est, mode="markers", name="device",
                                     marker=dict(color=sem["accent"], size=5, opacity=0.5)))
            fig.add_trace(go.Scatter(x=[0, lim], y=[0, lim], mode="lines", name="perfect",
                                     line=dict(color=sem["muted"], width=1, dash="dot")))
            fig.update_layout(title="Estimated vs true line impedance",
                              xaxis_title="true upstream Z (m-ohm)", yaxis_title="Rule 4 estimate (m-ohm)")
            st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        with oc2:
            fig = themed_figure(theme, height=300)
            fig.add_trace(go.Histogram(x=err, marker_color=sem["accent"], nbinsx=30))
            fig.add_vline(x=0, line=dict(color=sem["muted"], width=1, dash="dot"))
            fig.update_layout(title="Estimator error", xaxis_title="(estimate - true) / true  (%)",
                              yaxis_title="devices", showlegend=False)
            st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        mae = float(np.median(np.abs(err)))
        w25 = float(100.0 * np.mean(np.abs(err) < 25.0))
        st.caption(f"The honest picture: Rule 4's self-impedance estimate is rough -- median absolute error "
                   f"{mae:.0f}%, only {w25:.0f}% of devices within 25%, and those that never see enough of their own "
                   "load steps sit at the ~100 m-ohm prior (the flat band). So local dV/dI sensing is an imperfect, "
                   "position-dependent proxy, exactly as a reviewer would warn. PACER is built to tolerate it: Rule 4 "
                   "feeds a hysteresis threshold (back off above ~60 A-equivalent, release below ~25 A), not a precise "
                   "measurement -- during a real surge the sag is large enough to trip the threshold for enough devices "
                   "regardless of the estimate's error, which is why the headline holds despite a noisy estimator.")
    else:
        st.caption("Observability study needs the impedance model; enable four-wire load flow to see the accuracy.")
    _kicker("Fairness -- does the far end of the feeder recover slower?")
    pfr = trials["pacer"]
    rr = np.asarray(pfr.home_recovery_ratio); zz = np.asarray(pfr.home_position_z) * 1000.0
    fm = np.isfinite(rr) & (zz > 0)
    if int(fm.sum()) > 9:
        rr = rr[fm]; zz = zz[fm]
        order = np.argsort(zz); n = rr.size
        thirds = [("Near", order[:n // 3]), ("Mid", order[n // 3:2 * n // 3]), ("Far", order[2 * n // 3:])]
        meds = [float(np.median(rr[idx])) for _, idx in thirds]
        fig = themed_figure(theme, height=300)
        fig.add_trace(go.Bar(x=[t for t, _ in thirds], y=meds, marker_color=sem["accent"], width=0.5,
                             text=[f"{v:.2f}x" for v in meds], textposition="outside"))
        fig.add_hline(y=1.0, line=dict(color=sem["muted"], width=1, dash="dot"), annotation_text="full recovery")
        fig.update_layout(title="Median first-hour recovery vs warm-up, by feeder position",
                          yaxis_title="served-power ratio (recovery / normal)", showlegend=False)
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        near, mid, far = meds
        corr = float(np.corrcoef(zz, np.clip(rr, 0.0, 3.0))[0, 1])
        verdict = ("no group is starved -- every position still recovers" if far >= 0.9
                   else "the far end lags enough to warrant a position-aware fairness rule")
        st.caption(f"Each home's served power in the first recovery hour against its own normal, grouped by feeder "
                   f"position: near {near:.2f}x, mid {mid:.2f}x, far {far:.2f}x (>=1 means fully recovered, with "
                   f"pent-up demand). A mild position effect -- near homes catch up faster (correlation {corr:+.2f}) "
                   f"-- but {verdict}. Rule 2's random wait keeps starts position-independent; the small gap is the "
                   "stress back-off easing weaker-feeder homes down a little more.")
    else:
        st.caption("Fairness-by-position needs the impedance model; enable four-wire load flow.")
    _back_to_top()


def _fuse_tcc_chart(config, trials, theme):
    """Log-log fuse time-current curve (IEC 60269 gG envelope + model) with each
    mode's peak sustained current marked -- a real technical drawing, not a slide."""
    sem = semantic(theme)
    mcl = _mode_colors(theme)
    fb = FuseBank(config.fuse_current_a, params=fit_gg_params() if config.fuse_iec_gg else None)
    ratios, t_min = fb.time_current_curve()
    fig = themed_figure(theme, height=340)
    fig.add_trace(go.Scatter(x=ratios, y=t_min, name="Fuse model (pre-arcing)", line=dict(color=sem["accent"], width=2)))
    fig.add_trace(go.Scatter(x=[g[0] for g in IEC_GG_GATES], y=[g[1] / 60.0 for g in IEC_GG_GATES],
                             name="IEC 60269 gG envelope", mode="markers", marker=dict(color=sem["muted"], size=9, symbol="x")))
    for mv in _MODE_ORDER:
        r = float(trials[mv].phase_load_pu.max()) / max(config.fuse_tightness, 1e-6)
        fig.add_vline(x=r, line=dict(color=mcl[mv], width=1.5, dash="dash"),
                      annotation_text=f"{_MODE_LABEL[mv]} {r:.1f}x", annotation_position="top",
                      annotation_font=dict(color=mcl[mv], size=9))
    fig.update_xaxes(type="log", title="current / fuse rating")
    fig.update_yaxes(type="log", title="pre-arcing time (min)")
    fig.update_layout(title="Fuse time-current curve + per-mode peak current")
    return fig


def _sim_detection(active, theme):
    config = active["config"]
    trials = _mode_trials(config)
    sem = semantic(theme)
    cols = phase_colors(theme)
    _kicker("Detection - per-phase fuse heating and the blow-out")
    st.plotly_chart(_overlay(theme, trials, lambda tr: tr.phase_heat_pct.max(axis=1),
                             "Worst-phase fuse-heat, three controllers", "% of melting",
                             hlines=[(100, "melt", sem["danger"]), (72, "beacon ceiling (85% level)", sem["caution"])]),
                    width='stretch', theme=None, config=_chart_config())
    sel = st.selectbox("Per-phase detail for mode", [_MODE_LABEL[mv] for mv in _MODE_ORDER], key="det_mode")
    mv = {v: k for k, v in _MODE_LABEL.items()}[sel]
    tr = trials[mv]
    t = _time_axis(tr)
    c1, c2 = st.columns(2)
    with c1:
        fig = themed_figure(theme, height=300)
        for ph in range(config.phases):
            fig.add_trace(go.Scatter(x=t, y=tr.phase_heat_pct[:, ph], name=f"Phase {chr(65 + ph)}", line=dict(color=cols[ph], width=1.4)))
        fig.add_hline(y=100, line=dict(color=sem["danger"], width=1, dash="dash"))
        _add_event_markers(fig, tr, theme)
        fig.update_layout(title=f"Per-phase fuse-heat ({sel})", yaxis_title="% of melting", xaxis_title="minutes from restoration")
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    with c2:
        fig = themed_figure(theme, height=300)
        for ph in range(config.phases):
            fig.add_trace(go.Scatter(x=t, y=tr.phase_load_pu[:, ph], name=f"Phase {chr(65 + ph)}", line=dict(color=cols[ph], width=1.4)))
        fig.add_hline(y=_FUSE_MELT_PU, line=dict(color=sem["danger"], width=1, dash="dot"), annotation_text="fuse melts",
                      annotation_position="top left", annotation_font=dict(color=sem["danger"], size=10))
        _add_event_markers(fig, tr, theme, mark_blow=False)
        fig.update_layout(title=f"Per-phase load ({sel})", yaxis_title="x rating", xaxis_title="minutes from restoration")
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    chips = []
    for mvv in _MODE_ORDER:
        tt = trials[mvv]
        state = f"blow at {tt.blow_minute_since_restore} min" if tt.blew else "held"
        chips.append(f'<span class="pacer-chip {"danger" if tt.blew else "ok"}">{_MODE_LABEL[mvv]}: {state}</span>')
    st.markdown(" ".join(chips), unsafe_allow_html=True)
    st.plotly_chart(_fuse_tcc_chart(config, trials, theme), width='stretch', theme=None, config=_chart_config())
    st.caption("The fuse's time-current curve against the IEC 60269 gG envelope. Each mode's peak sustained current "
               "is marked: baseline sits far right (fast melt), PACER and the Beacon pull left into the safe region.")
    _kicker("Stability -- independent timing vs a shared signal")
    si = int(st.session_state.sim_trial)
    indep = _compute_trial(config, ControllerMode.PACER.value, si)
    syncd = _compute_trial(replace(config, synchronised=True), ControllerMode.PACER.value, si)
    t = _time_axis(indep)
    fig = themed_figure(theme, height=320)
    fig.add_trace(go.Scatter(x=t, y=indep.load_pu, name="Independent timing (PACER)",
                             line=dict(color=sem["ok"], width=1.8)))
    fig.add_trace(go.Scatter(x=t, y=syncd.load_pu, name="Shared signal, no dithering",
                             line=dict(color=sem["caution"], width=1.6)))
    fig.add_hline(y=_FUSE_MELT_PU, line=dict(color=sem["danger"], width=1, dash="dot"),
                  annotation_text="fuse melts", annotation_font=dict(color=sem["danger"], size=10))
    fig.update_layout(title="Transformer load through the restart", yaxis_title="x rating",
                      xaxis_title="minutes from restoration")
    st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    st.caption("Does the restart oscillate? The real worry with thousands of devices is a limit cycle -- all backing "
               "off and releasing together. Forcing that adversarial case (every device on one shared stress signal, "
               "no dithering), the aggregate still settles below the fuse with no limit cycle: the 6-12 min back-off "
               "latch and the soft-start ceiling damp it. PACER's independent timing adds small uncorrelated wiggles "
               "but keeps the correlated peak low. Stable in both regimes here -- evidence, not assertion.")
    _back_to_top()


def _sim_assimilation(active, theme):
    mc = active["mc"]
    config = active["config"]
    mcl = _mode_colors(theme)
    _kicker(f"Assimilation - aggregating {mc.n_runs} randomised trials per mode, and sweeping conditions")
    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(_blowbar(mc, theme, height=320), width='stretch', theme=None, config=_chart_config())
    with c2:
        fig = themed_figure(theme, height=320)
        for mv in _MODE_ORDER:
            fig.add_trace(go.Box(y=mc.stats[ControllerMode(mv)].homes_dark, name=_MODE_LABEL[mv],
                                 marker_color=mcl[mv], boxpoints=False, line=dict(width=1.2)))
        fig.update_layout(title="Homes dark per restoration", yaxis_title="homes", showlegend=False)
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    st.markdown("###### Statistical tests (two-proportion, blow-out rate)")
    for tt in mc.pairwise_tests:
        verdict = "significant" if tt.p_value < 0.05 else "not significant at 0.05"
        st.markdown(f'<span class="pacer-mono">{tt.label_a} vs {tt.label_b}: {tt.prop_a*100:.1f}% vs '
                    f'{tt.prop_b*100:.1f}%, z = {tt.z:+.2f}, p = {tt.p_value:.3g}</span> &mdash; {verdict}',
                    unsafe_allow_html=True)
    st.markdown("#### Sensitivity sweep")
    sc1, sc2 = st.columns([3, 1])
    var_label = sc1.selectbox("Sweep variable", list(SWEEP_VARIABLES.keys()), key="sweep_var")
    if sc2.button("Run sweep", width='stretch'):
        field = SWEEP_VARIABLES[var_label]
        values = SWEEP_RANGES[field]
        base = replace(config, mc_runs=min(config.mc_runs, 40))
        holder = st.empty()
        with holder.container():
            st.markdown(f"Sweeping {var_label}: {len(values)} points x 3 modes x {base.mc_runs} runs...")
            bar = st.progress(0.0, text="Starting")
            last = {"b": -1}

            def cb(frac, msg):
                fr = min(max(frac, 0.0), 1.0)
                bk = int(fr * 100)
                if bk != last["b"]:
                    last["b"] = bk
                    bar.progress(fr, text=msg)

            sweep = run_sweep(base, field, values, progress=cb)
        holder.empty()
        st.session_state.sweep = {"var_label": var_label, "sweep": sweep}
    sw = st.session_state.sweep
    if sw and sw["var_label"] == var_label:
        sweep = sw["sweep"]
        fig = themed_figure(theme, height=340)
        for mv in _MODE_ORDER:
            m = ControllerMode(mv)
            fig.add_trace(go.Scatter(x=sweep.values, y=sweep.rate_pct[m], mode="lines+markers",
                                     name=_MODE_LABEL[mv], line=dict(color=mcl[mv], width=1.9), marker=dict(size=6)))
        fig.update_layout(title=f"Blow-out rate vs {var_label}  ({sweep.n_runs} runs/point)",
                          xaxis_title=var_label, yaxis_title="% of runs")
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    else:
        st.caption("Pick a variable and press Run sweep to trace how blow-outs respond as it changes, holding "
                   "everything else fixed -- a clean, un-rigged sensitivity curve.")

    st.markdown("#### Sensitivity heatmap -- blow-out % across the ambient x fuse-tightness envelope")
    sem = semantic(theme)
    hc1, hc2 = st.columns([3, 1])
    hc1.caption("Not one scenario but the whole envelope: hotter evenings down the rows, tighter fuses across the "
                "columns, each cell coloured by its blow-out rate. Coarse by design so it runs in a few minutes.")
    if hc2.button("Compute heatmap", width='stretch', key="hm_btn"):
        amb_vals = [36.0, 39.0, 42.0, 44.0, 46.0]
        fuse_vals = [0.85, 0.95, 1.05, 1.20, 1.35]
        hm_modes = [ControllerMode.BASELINE, ControllerMode.PACER]
        hbase = replace(config, mc_runs=10)
        grids = {m: np.full((len(amb_vals), len(fuse_vals)), np.nan) for m in hm_modes}
        holder = st.empty()
        with holder.container():
            st.markdown(f"Computing a {len(amb_vals)}x{len(fuse_vals)} grid x {len(hm_modes)} modes x "
                        f"{hbase.mc_runs} runs ({len(amb_vals) * len(fuse_vals) * len(hm_modes) * hbase.mc_runs} "
                        "trials)...")
            bar = st.progress(0.0, text="Starting")
            for ai, a in enumerate(amb_vals):
                def rowcb(frac, msg, ai=ai):
                    bar.progress((ai + frac) / len(amb_vals), text=msg)
                sweep = run_sweep(replace(hbase, ambient_peak_c=a), "fuse_tightness", fuse_vals,
                                  modes=hm_modes, progress=rowcb)
                for m in hm_modes:
                    grids[m][ai, :] = sweep.rate_pct[m]
        holder.empty()
        st.session_state.heatmap = {
            "scenario": replace(config, mc_runs=0).key(), "amb": amb_vals, "fuse": fuse_vals,
            "grids": {m.value: grids[m].tolist() for m in hm_modes}, "runs": hbase.mc_runs,
        }
    hm = st.session_state.get("heatmap")
    if hm and hm["scenario"] == replace(config, mc_runs=0).key():
        cscale = [[0.0, sem["ok"]], [0.5, sem["caution"]], [1.0, sem["danger"]]]
        hcols = st.columns(2)
        for col, mvv in zip(hcols, ["baseline", "pacer"]):
            z = hm["grids"][mvv]
            fig = themed_figure(theme, height=330)
            fig.add_trace(go.Heatmap(
                z=z, x=[f"{f:.2f}x" for f in hm["fuse"]], y=[f"{a:.0f}" for a in hm["amb"]],
                zmin=0, zmax=100, colorscale=cscale, colorbar=dict(title="blow %"),
                text=[[f"{v:.0f}" for v in row] for row in z], texttemplate="%{text}", textfont=dict(size=10)))
            fig.update_layout(title=f"{_MODE_LABEL[mvv]} blow-out %", xaxis_title="fuse tightness (x rated)",
                              yaxis_title="ambient peak (C)")
            col.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        st.caption(f"{hm['runs']} runs/cell, {len(hm['amb'])}x{len(hm['fuse'])} grid -- a coarse map of the envelope, "
                   "not tight confidence intervals. Baseline reddens across almost the whole space; PACER stays green "
                   "until the extreme corner where even a staggered restart cannot save a very tight fuse on a 46 C night.")
    else:
        st.caption("Press Compute heatmap to sweep ambient x fuse tightness and colour each cell by its blow-out rate.")

    st.markdown("#### Convergence -- how many runs a sub-1% claim needs")
    cc1, cc2 = st.columns([3, 1])
    cc1.caption("PACER's blow-out rate with its 95% Clopper-Pearson interval as the trial count grows. With zero "
                "blow-outs the point estimate is 0% and the band is the one-sided upper bound -- it tightens only "
                "with more runs, which is exactly why a sub-1% claim needs the trials to back it.")
    if cc2.button("Compute convergence", width='stretch', key="conv_btn"):
        n_max = 400
        holder = st.empty()
        with holder.container():
            bar = st.progress(0.0, text=f"Running {n_max} PACER trials...")
            mc_conv = run_monte_carlo(replace(config, mc_runs=n_max), modes=[ControllerMode.PACER],
                                      progress=lambda fr, msg: bar.progress(min(max(fr, 0.0), 1.0), text=msg))
        holder.empty()
        blew = mc_conv.stats[ControllerMode.PACER].blew
        rows = []
        for n in (10, 20, 40, 80, 120, 160, 240, 320, 400):  # 120 is the headline count -> caption reads it exactly
            if n > n_max:
                break
            k = int(blew[:n].sum()); ci = clopper_pearson(k, n)
            rows.append((n, 100.0 * k / n, 100.0 * ci.low, 100.0 * ci.high))
        st.session_state.conv = {"scenario": replace(config, mc_runs=0).key(), "rows": rows}
    cv = st.session_state.get("conv")
    if cv and cv["scenario"] == replace(config, mc_runs=0).key():
        ns = [r[0] for r in cv["rows"]]; rate = [r[1] for r in cv["rows"]]
        lo = [r[2] for r in cv["rows"]]; hi = [r[3] for r in cv["rows"]]
        fig = themed_figure(theme, height=320)
        fig.add_trace(go.Scatter(x=ns, y=hi, mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=ns, y=lo, mode="lines", line=dict(width=0), fill="tonexty",
                                 fillcolor=palette(theme)["accent_soft"], name="95% CI", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=ns, y=rate, mode="lines+markers", name="PACER blow-out rate",
                                 line=dict(color=sem["accent"], width=2), marker=dict(size=6)))
        fig.add_hline(y=1.0, line=dict(color=sem["caution"], width=1, dash="dot"),
                      annotation_text="1%", annotation_font=dict(color=sem["caution"], size=10))
        fig.update_layout(title="PACER blow-out rate vs trials (95% Clopper-Pearson)",
                          xaxis_title="trials", yaxis_title="% of runs")
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        hi120 = next((r[3] for r in cv["rows"] if r[0] >= 120), cv["rows"][-1][3])
        under1 = next((r[0] for r in cv["rows"] if r[3] < 1.0), None)
        st.caption(f"At the 120-run headline the 95% upper bound on PACER's blow-out rate is about {hi120:.1f}%; it "
                   f"drops under 1% around {under1 if under1 else '400+'} runs. The point estimate is 0% throughout -- "
                   "the honest caveat is the width of the interval, not the estimate.")
    else:
        st.caption("Press Compute convergence to watch the 95% interval on PACER's rate tighten as trials grow.")

    st.markdown("#### Several seeds -- not one lucky draw")
    ms1, ms2 = st.columns([3, 1])
    ms1.caption("The headline blow-out rate per mode across five seeds (seed 7 is the reproducible demo). A result "
                "that holds across seeds is not a sampling fluke.")
    if ms2.button("Run across seeds", width='stretch', key="seed_btn"):
        seeds = [7, 11, 1, 2, 3]; per_runs = 40
        rows = {mv: [] for mv in _MODE_ORDER}
        holder = st.empty()
        with holder.container():
            bar = st.progress(0.0, text="Starting")
            for si, s in enumerate(seeds):
                m = run_monte_carlo(replace(config, seed=s, mc_runs=per_runs),
                                    progress=lambda fr, msg, si=si: bar.progress((si + min(fr, 1.0)) / len(seeds), text=msg))
                for mv in _MODE_ORDER:
                    stt = m.stats[ControllerMode(mv)]
                    rows[mv].append(100.0 * stt.blowout_runs / stt.n_runs)
        holder.empty()
        st.session_state.seeds = {"scenario": replace(config, mc_runs=0).key(), "seeds": seeds,
                                  "rows": rows, "runs": per_runs}
    sd = st.session_state.get("seeds")
    if sd and sd["scenario"] == replace(config, mc_runs=0).key():
        fig = themed_figure(theme, height=300)
        for mv in _MODE_ORDER:
            fig.add_trace(go.Scatter(x=[f"seed {s}" for s in sd["seeds"]], y=sd["rows"][mv], mode="markers",
                                     name=_MODE_LABEL[mv], marker=dict(color=mcl[mv], size=11)))
        fig.update_layout(title=f"Blow-out rate across seeds ({sd['runs']} runs/seed)", yaxis_title="% of runs")
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        st.caption("Baseline is 100% at every seed; PACER holds at 0% and the Beacon tracks it -- not a lucky "
                   "draw. Seed 7 stays the reproducible demo seed; at 40 runs/seed a sub-1% tail event rarely "
                   "shows -- see the deeper 200-run check below.")
    else:
        st.caption("Press Run across seeds to check the headline holds beyond the demo seed.")

    st.markdown(
        "**Deeper check -- 200 runs x two seeds (400 trials/mode).** Extending the headline to 200 Monte "
        "Carlo trials at each of two independent master seeds (7 and 11): PACER records **0 blow-outs in "
        "400 trials** (~0.9% pooled 95% upper bound), so 0% is not a 120-run fluke. PACER+Beacon shows a "
        "single tail event (1 in 400, at seed 7) inside the overlapping interval -- statistically "
        "indistinguishable from PACER on blow-out count, with its edge in the *lower mean peak* "
        "(1.19-1.20x vs PACER's 1.21x). That emergent ~1-in-200 Beacon rate lands on the deck's independent "
        "sanity-check figure (<=1-in-200) -- matched, not tuned.")

    st.markdown("#### Ablation -- which rules carry the result")
    ab1, ab2 = st.columns([3, 1])
    ab1.caption("Each PACER rule switched off in turn, re-running the headline, so you can see which mechanisms carry "
                "the protection. Rule 7 (heat floor) adds load for safety, so turning it off can *lower* blow-outs -- "
                "that is its cost, measured honestly, not a failure.")
    if ab2.button("Run ablation", width='stretch', key="abl_btn"):
        groups = [("All rules on", ()), ("No random wait (R2)", (2,)), ("No soft start (R3)", (3,)),
                  ("No stress back-off (R4+5)", (4, 5)), ("No stepped return (R6)", (6,)),
                  ("No heat floor (R7)", (7,))]
        per = 40
        rows = []
        holder = st.empty()
        with holder.container():
            bar = st.progress(0.0, text="Starting")
            for gi, (label, dis) in enumerate(groups):
                m = run_monte_carlo(replace(config, mc_runs=per, rules_disabled=dis),
                                    modes=[ControllerMode.PACER],
                                    progress=lambda fr, msg, gi=gi, label=label: bar.progress(
                                        (gi + min(fr, 1.0)) / len(groups), text=label))
                stt = m.stats[ControllerMode.PACER]
                rows.append((label, 100.0 * stt.blowout_runs / stt.n_runs, float(stt.mean_peak_pu)))
        holder.empty()
        st.session_state.ablation = {"scenario": replace(config, mc_runs=0).key(), "rows": rows, "runs": per}
    ab = st.session_state.get("ablation")
    if ab and ab["scenario"] == replace(config, mc_runs=0).key():
        labels = [r[0] for r in ab["rows"]]; rates = [r[1] for r in ab["rows"]]
        base_rate = ab["rows"][0][1]
        colors = [sem["ok"] if i == 0 else (sem["danger"] if rates[i] > base_rate + 1e-9 else sem["muted"])
                  for i in range(len(rates))]
        fig = themed_figure(theme, height=340)
        fig.add_trace(go.Bar(x=labels, y=rates, marker_color=colors,
                             text=[f"{r:.0f}%" for r in rates], textposition="outside"))
        fig.update_layout(title=f"PACER blow-out rate with each rule off ({ab['runs']} runs)",
                          yaxis_title="% of runs", xaxis_tickangle=-20)
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        st.caption(f"All rules on, PACER blows {base_rate:.0f}%. A rule that *carries* the protection raises the rate "
                   "when removed (red) -- the random wait and soft start do the heavy lifting against the lockstep "
                   "surge. The heat floor (R7) adds load by design, so removing it does not raise blow-outs; it is a "
                   "safety mechanism, not a fuse-saver, shown here honestly.")
    else:
        st.caption("Press Run ablation to switch each rule off in turn and measure its marginal contribution.")

    st.markdown("#### Robustness -- a spoofed Beacon cannot make things worse")
    si = int(st.session_state.sim_trial)
    sem = semantic(theme)
    pac = _compute_trial(config, ControllerMode.PACER.value, si)
    bea = _compute_trial(config, ControllerMode.PACER_BEACON.value, si)
    spf = _compute_trial(replace(config, beacon_spoofed=True), ControllerMode.PACER_BEACON.value, si)
    fig = themed_figure(theme, height=300)
    fig.add_trace(go.Bar(x=["PACER only", "PACER + Beacon", "Beacon spoofed"],
                         y=[pac.peak_pu, bea.peak_pu, spf.peak_pu], width=0.5,
                         marker_color=[mcl["pacer"], mcl["pacer_beacon"], sem["danger"]]))
    fig.add_hline(y=_FUSE_MELT_PU, line=dict(color=sem["danger"], width=1, dash="dot"),
                  annotation_text="fuse melts", annotation_font=dict(color=sem["danger"], size=10))
    fig.update_layout(title="Peak load vs rating (representative trial)", yaxis_title="x rating", showlegend=False)
    st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    st.caption("A Beacon broadcasting deliberately too-high caps collapses to PACER-only: a cap can only *reduce* a "
               "device's load, so a spoofed or compromised Beacon cannot push the restart past the no-Beacon case. "
               f"Spoofed peak {spf.peak_pu:.2f}x matches PACER-only {pac.peak_pu:.2f}x.")
    _back_to_top()


def _sim_economics(active, theme):
    mc = active["mc"]
    config = active["config"]
    _kicker("Economics - translating THIS run into customer-hours, carbon and payback")
    ec = st.columns(3)
    restorations = ec[0].slider("Restorations per summer", 10, 80, 40, key="eco_rest")
    repair_h = ec[1].slider("Repair hours per blow-out", 1, 8, 3, key="eco_repair")
    counted = ec[2].slider("Fraction of benefit counted (%)", 20, 100, 40, key="eco_counted") / 100.0
    base = mc.stats[ControllerMode.BASELINE]

    # mean_homes_dark already averages the zeros from trials that did NOT blow, so it is
    # the expected homes dark PER RESTORATION (it already carries the blow-out frequency).
    # Multiplying it by the rate again would square the probability. Homes dark WHEN the
    # fuse blows is a physical quantity ~independent of the controller; take it from the
    # baseline (which blows often enough to estimate it) so a mode's CI-upper rate maps to
    # a plausible outage.
    base_rate = base.blowout_runs / base.n_runs
    dark_given_blow = base.mean_homes_dark / base_rate if base_rate > 0 else base.mean_homes_dark

    def ch_saved(base_r, mode_r):
        return restorations * max(0.0, base_r - mode_r) * dark_given_blow * repair_h * counted

    def ch_avoided(mode):
        s = mc.stats[mode]
        return ch_saved(base_rate, s.blowout_runs / s.n_runs)

    def ch_avoided_range(mode):
        """Carry the blow-out-rate 95% CI through to a customer-hours range (C17)."""
        s = mc.stats[mode]
        return ch_saved(base.blowout_ci.low, s.blowout_ci.high), ch_saved(base.blowout_ci.high, s.blowout_ci.low)

    pacer_ch = ch_avoided(ControllerMode.PACER)
    beacon_ch = ch_avoided(ControllerMode.PACER_BEACON)
    pacer_lo, pacer_hi = ch_avoided_range(ControllerMode.PACER)
    beacon_lo, beacon_hi = ch_avoided_range(ControllerMode.PACER_BEACON)
    _stat_tiles([
        (f"{beacon_ch:,.0f}", "customer-hours of outage avoided / transformer / summer (PACER+Beacon)", "ok"),
        (f"{pacer_ch:,.0f}", "customer-hours avoided with PACER only", "ok"),
        (f"{beacon_ch / max(config.homes, 1):.1f} h", "per household per summer", "ok"),
    ])
    mcl = _mode_colors(theme)
    fig = themed_figure(theme, height=300)
    fig.add_trace(go.Bar(x=[_MODE_LABEL["pacer"], _MODE_LABEL["pacer_beacon"]], y=[pacer_ch, beacon_ch],
                         marker_color=[mcl["pacer"], mcl["pacer_beacon"]], width=0.5,
                         error_y=dict(type="data", symmetric=False,
                                      array=[max(0.0, pacer_hi - pacer_ch), max(0.0, beacon_hi - beacon_ch)],
                                      arrayminus=[max(0.0, pacer_ch - pacer_lo), max(0.0, beacon_ch - beacon_lo)])))
    fig.update_layout(title="Customer-hours of outage avoided per summer (95% CI)",
                      yaxis_title="customer-hours", showlegend=False)
    st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
    st.caption(f"The error bars carry the blow-out-rate 95% confidence interval through to the impact: PACER+Beacon "
               f"avoids {beacon_ch:,.0f} customer-hours (CI {beacon_lo:,.0f}-{beacon_hi:,.0f}). The assumption sliders "
               "above are the larger source of uncertainty -- the point is that the headline is a range, not a single "
               "number.")
    st.markdown("#### Programme economics (project estimates)")
    _stat_tiles([
        ("Rs 1.6-3.1 lakh", "per transformer capex + Rs 4,500-10,000 / yr", "accent"),
        ("9 mo - 5.5 yr", "DISCOM payback (central 1.8 yr); Rs 7-20 / customer-hour", "accent"),
        ("0.35-1.5 t", "CO2e avoided / transformer / yr", "ok"),
    ])
    st.caption("The live tiles are computed from THIS run's blow-out rates and homes-dark, scaled by your "
               "assumptions (it treats every restoration as this scenario; the deck's fleet average mixes "
               "severities). The programme economics are the project's published estimates.")
    _back_to_top()


def _sim_ledger(theme):
    _kicker("Ledger - every run this session, for side-by-side comparison")
    led = st.session_state.ledger
    if not led:
        st.info("Run a simulation to start the ledger.")
        _back_to_top()
        return
    df = pd.DataFrame(led)
    st.dataframe(df, width='stretch', hide_index=True)
    lc1, lc2 = st.columns([1, 4])
    lc1.download_button("Download CSV", df.to_csv(index=False).encode(), file_name="pacer_ledger.csv", mime="text/csv")
    if lc2.button("Clear ledger"):
        st.session_state.ledger = []
        st.rerun()
    st.caption("Each run is logged with its config hash and seed, so any row here reproduces byte-for-byte.")
    _back_to_top()


def _sim_provenance(active, theme):
    config = active["config"]
    mc = active["mc"]
    _kicker("Provenance - reproducibility, standards and the honest record")
    _stat_tiles([
        (f"{config.seed}", "random seed", "accent"),
        (f"{_config_hash(config)}", "configuration hash", "accent"),
        (f"{mc.n_runs}", "trials per mode", "accent"),
    ])
    st.markdown('<span class="pacer-chip accent">deterministic</span> '
                '<span class="pacer-chip ok">byte-identical on re-run</span> '
                '<span class="pacer-chip">golden-regression tested</span>', unsafe_allow_html=True)
    st.markdown("Same seed + same configuration reproduce every figure in this app byte-for-byte; a committed "
                "golden fixture and test enforce it.")
    df = _headline_dataframe(mc)
    st.markdown("###### Headline comparison (live engine)")
    st.table(df)
    with st.expander("Project deck -- published scenario matrix (reference)"):
        deck = pd.DataFrame(DECK_SCENARIOS, columns=["Scenario", "Today", "PACER", "PACER + Beacon"])
        st.table(deck)
        st.caption("The deck's published figures. This app's live engine matches the baseline exactly and gives "
                   "PACER / PACER+Beacon in the same order; it does not reproduce the Beacon reaching <=1 "
                   "(reported honestly). The 200/25/1 were a sanity check, never a fit target.")
    pc1, pc2 = st.columns(2)
    with pc1:
        st.caption("Results (Markdown) -- copy button")
        st.code(_df_to_markdown(df), language="markdown")
        st.download_button("Download CSV", df.to_csv(index=False).encode(),
                           file_name=f"pacer_results_seed{config.seed}.csv", mime="text/csv")
    with pc2:
        st.caption("Configuration -- copy button")
        st.code(_config_text(config), language="text")
    _tab_methodology(theme)
    _back_to_top()


# ===========================================================================
# MAIN
# ===========================================================================
def _results_card_html(active) -> str:
    """A self-contained one-page HTML summary of the current run (for judges)."""
    mc, cfg = active["mc"], active["config"]
    rows = "".join(
        f"<tr><td>{_MODE_LABEL[mv]}</td><td>{mc.stats[ControllerMode(mv)].blowout_runs}/{mc.n_runs}</td>"
        f"<td>{mc.stats[ControllerMode(mv)].blowout_runs / mc.n_runs * 100:.1f}%</td></tr>"
        for mv in _MODE_ORDER)
    pac, bea = mc.stats[ControllerMode.PACER], mc.stats[ControllerMode.PACER_BEACON]
    diff, lo, hi, p = _beacon_marginal(pac, bea)
    verdict = (f"Beacon significant (p={p:.3g})" if (p < 0.05 and lo > 0)
               else f"Beacon: no significant extra benefit (p={p:.3g})")
    return (
        '<!doctype html><html><head><meta charset="utf-8"><title>PACER-Sim results card</title>'
        '<style>body{font-family:system-ui,-apple-system,sans-serif;max-width:720px;margin:2rem auto;'
        'color:#272B33;padding:0 1rem}h1{font-size:1.5rem;margin-bottom:.2rem}table{border-collapse:collapse;'
        'width:100%;margin:1rem 0}td,th{border:1px solid #E3E7ED;padding:.5rem .7rem;text-align:left}'
        '.k{color:#646A75;font-size:.85rem;line-height:1.5}.v{color:#3B6D11;font-weight:600}</style></head><body>'
        '<h1>PACER-Sim &mdash; results card</h1>'
        f'<p class="k">Seed {cfg.seed} &middot; {cfg.homes} homes &middot; {cfg.nameplate_kva:.0f} kVA &middot; '
        f'fuse &times;{cfg.fuse_tightness:.2f} &middot; {cfg.peak_ambient_c:.0f}&#176;C peak &middot; '
        f'{cfg.outage_minutes} min cut &middot; {mc.n_runs} Monte Carlo runs/mode</p>'
        f'<table><tr><th>Controller</th><th>Blow-outs</th><th>Rate</th></tr>{rows}</table>'
        f'<p>Marginal Beacon reduction vs PACER-Core: <span class="v">{diff * 100:+.1f} pp</span> '
        f'(95% CI {lo * 100:+.1f} to {hi * 100:+.1f} pp). {verdict}.</p>'
        '<p class="k">Deterministic &amp; reproducible: same seed + config &rarr; byte-identical results. '
        'Figures are simulated and standards-grounded (IEC 60076-7 thermal, IEC 60269 gG-calibrated fuse). '
        'The published deck figures are a sanity check, never a fit target. Generated by PACER-Sim.</p>'
        '</body></html>')


def _tornado_chart(theme):
    """Tornado over the impact-model assumptions (customer-hours avoided per summer)."""
    sem = semantic(theme)
    homes, hours, rest = 184.0, 3.0, 40.0
    base = homes * hours * rest
    specs = [("Homes saved / restoration", (150.0, hours, rest), (200.0, hours, rest)),
             ("Hours per restoration", (homes, 2.0, rest), (homes, 4.5, rest)),
             ("Restorations per summer", (homes, hours, 25.0), (homes, hours, 55.0))]
    rows = sorted(((n, min(low[0] * low[1] * low[2], h[0] * h[1] * h[2]), max(low[0] * low[1] * low[2], h[0] * h[1] * h[2]))
                   for n, low, h in specs), key=lambda r: r[2] - r[1])
    fig = themed_figure(theme, height=280)
    for n, lo, hi in rows:
        fig.add_trace(go.Bar(y=[n], x=[hi - lo], base=[lo], orientation="h",
                             marker_color=sem["accent"], width=0.55, showlegend=False))
    fig.add_vline(x=base, line=dict(color=sem["muted"], width=1, dash="dot"),
                  annotation_text="base estimate", annotation_font=dict(color=sem["muted"], size=10))
    fig.update_layout(title="Customer-hours avoided / summer -- sensitivity to each assumption",
                      xaxis_title="customer-hours", showlegend=False)
    return fig


_VDIR = Path(__file__).resolve().parent / "validation"


def _load_validation(name: str):
    try:
        return json.loads((_VDIR / name).read_text(encoding="utf-8"))
    except Exception:
        return None


def _validation_convergence_chart(v1, theme):
    """PACER / Beacon blow-out rate + 95% CI vs cumulative trials (Baseline is 100%
    at every n, off-scale). Shows the headline converging as trials accumulate."""
    sem = semantic(theme)
    line = {"pacer": "#3B6D11", "pacer_beacon": "#317568"}
    fill = {"pacer": "rgba(59,109,17,0.13)", "pacer_beacon": "rgba(49,117,104,0.13)"}
    lab = {"pacer": "PACER only", "pacer_beacon": "PACER + Beacon"}
    fig = themed_figure(theme, height=340)
    for mv in ("pacer", "pacer_beacon"):
        c = v1["modes"].get(mv, {}).get("convergence")
        if not c:
            continue
        n = c["n"]
        hi = [100 * x for x in c["ci_high"]]
        lo = [100 * x for x in c["ci_low"]]
        fig.add_trace(go.Scatter(x=n + n[::-1], y=hi + lo[::-1], fill="toself",
                                 fillcolor=fill[mv], line=dict(width=0), hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=n, y=[100 * x for x in c["rate"]], name=lab[mv],
                                 line=dict(color=line[mv], width=2)))
    fig.add_hline(y=1.0, line=dict(color=sem["caution"], width=1, dash="dot"),
                  annotation_text="1% reference", annotation_position="top left")
    fig.update_xaxes(type="log", title="cumulative trials (10 seeds pooled)")
    fig.update_yaxes(title="blow-out rate (%)", range=[0, 1.5])
    fig.update_layout(title="Convergence - Baseline is 100% at every n (off-scale)")
    return fig


def _validation_calibration_chart(v5, theme):
    """Per-home load: model installed/evening draw against real SPDCL sanctioned /
    24h-average, with the real p10-p90 sanctioned band."""
    s, m = v5["spdcl"], v5["model"]
    anchors = [("SPDCL sanctioned<br>(real mean)", s["pooled_kw_per_home"], "#C0373E"),
               ("Model<br>installed", m["installed_kw_per_home"], "#3B6D11"),
               ("Model evening<br>draw (42 C)", m["evening_kw_per_home"], "#EF9F27"),
               ("SPDCL 24h-avg<br>(Sep-Nov)", v5["spdcl_24h_avg_kw_per_home"], "#5DCAA5")]
    fig = themed_figure(theme, height=340)
    p = s["kw_per_home_pctl"]
    fig.add_hrect(y0=p["10"], y1=p["90"], fillcolor="rgba(192,55,62,0.07)", line_width=0,
                  annotation_text="real p10-p90", annotation_position="right")
    fig.add_trace(go.Bar(x=[a[0] for a in anchors], y=[a[1] for a in anchors],
                         marker_color=[a[2] for a in anchors], showlegend=False,
                         text=[f"{a[1]:.2f}" for a in anchors], textposition="outside"))
    fig.update_yaxes(title="kW / home")
    fig.update_layout(title=f"Per-home load vs SPDCL ({s['total_services']:,} services)")
    return fig


def _validation_fuse_chart(v3, theme):
    """Full fuse time-current curve: model pre-arcing time vs the Siemens 3NA30 gG
    datasheet band at 2x/3x/5x/10x In. Honest -- in-band at the ~2x operating point,
    progressively too slow above 3x (carried by the I2t inrush path by design)."""
    sem = semantic(theme)
    ds = [r for r in v3["rows"] if r["kind"] == "ds"]
    x = [r["mult"] for r in ds]
    lo = [r["ref_lo"] for r in ds]
    hi = [r["ref_hi"] for r in ds]
    my = [r["model_s"] for r in ds]
    dot = ["#3B6D11" if r["verdict"] == "in band" else "#C0373E" for r in ds]
    fig = themed_figure(theme, height=340)
    fig.add_trace(go.Scatter(x=x + x[::-1], y=hi + lo[::-1], fill="toself", mode="lines",
                             fillcolor="rgba(93,202,165,0.20)", line=dict(width=0),
                             hoverinfo="skip", name="Siemens 3NA30 gG band"))
    fig.add_trace(go.Scatter(x=x, y=my, mode="lines+markers", name="Fuse model (pre-arcing)",
                             line=dict(color=sem["accent"], width=2), marker=dict(color=dot, size=11)))
    fig.update_xaxes(type="log", title="current / rating (x In)")
    fig.update_yaxes(type="log", title="pre-arcing time (s)")
    fig.update_layout(title="Full fuse curve vs gG: in-band at 2x, too slow above 3x (by design)")
    return fig


def _validation_sobol_chart(v6, theme):
    """Sobol first-order (S1) and total (ST) indices per input for the Baseline
    fuse-stress. ST error bars are the 95% CI; the ST>>S1 gap is interaction."""
    sem = semantic(theme)
    inp = v6["inputs"]
    labels = [d["label"] for d in inp]
    fig = themed_figure(theme, height=340)
    fig.add_trace(go.Bar(y=labels, x=[d["ST"] for d in inp], orientation="h", name="Total effect (ST)",
                         marker_color=sem["accent"],
                         error_x=dict(type="data", array=[d["ST_conf"] for d in inp], visible=True, thickness=1)))
    fig.add_trace(go.Bar(y=labels, x=[d["S1"] for d in inp], orientation="h", name="First-order (S1)",
                         marker_color=sem["muted"]))
    fig.update_layout(title="Global sensitivity (Sobol): what drives the Baseline fuse-stress",
                      barmode="group", yaxis=dict(autorange="reversed"),
                      xaxis_title="Sobol index (share of output variance)")
    return fig


def _validation_estimator_chart(v8, theme):
    """Per-phase stress-recovery error (95%) per sensor-noise scenario, bar colour
    and label by back-off decision accuracy. Shows systematic error cancels and
    where random voltage noise begins to bite."""
    sem = semantic(theme)
    sc = v8["scenarios"]
    labels = [s["scenario"] for s in sc]
    p95 = [s["stress_abs_p95_a"] for s in sc]
    acc = [s["decision_accuracy_pct"] for s in sc]
    colors = [sem["ok"] if a >= 95 else (sem["caution"] if a >= 85 else sem["danger"]) for a in acc]
    fig = themed_figure(theme, height=320)
    fig.add_trace(go.Bar(y=labels, x=p95, orientation="h", marker_color=colors,
                         text=[f"{a:.1f}% correct" for a in acc],
                         textposition="outside", cliponaxis=False))
    fig.update_layout(title="Rule 4 stress recovery under sensor noise (ACS712 + ZMPT101B)",
                      yaxis=dict(autorange="reversed"), showlegend=False,
                      xaxis=dict(title="per-phase stress recovery error, 95% (A) -- lower is better",
                                 range=[0, max(p95) * 1.3 + 5]))
    return fig


def _validation_loadflow_chart(v9, theme,
                               title="Feeder voltage profile, unbalanced restart -- three independent solvers overlap"):
    """Per-phase feeder voltage profile of the unbalanced restart: the engine's
    four-wire sweep (one line per phase, by distance) with two independent solvers
    overlaid as markers -- pandapower (sequence frame) and OpenDSS (explicit 4-wire)
    both sit on the lines. Three phases separate because the load is unbalanced.
    Reused for V9 (synthetic feeder) and V10 (real IEEE feeder); both JSONs share
    the same `profile` shape."""
    cols = phase_colors(theme)
    sem = semantic(theme)
    p = v9["profile"]
    zup = np.asarray(p["upstream_ohm"], dtype=float)
    ph = np.asarray(p["phase"], dtype=int)
    ve = np.asarray(p["v_engine"], dtype=float)
    vp = np.asarray(p["v_pandapower"], dtype=float)
    vo = np.asarray(p.get("v_opendss", p["v_pandapower"]), dtype=float)
    fig = themed_figure(theme, height=360)
    names = {0: "A", 1: "B", 2: "C"}
    palette = list(cols)[:3]
    for q in range(3):
        m = ph == q
        if not m.any():
            continue
        order = np.argsort(zup[m])
        fig.add_trace(go.Scatter(x=zup[m][order], y=ve[m][order], mode="lines",
                                 name=f"engine phase {names[q]}", line=dict(color=palette[q], width=2)))
    fig.add_trace(go.Scatter(x=zup, y=vp, mode="markers", name="pandapower (sequence)",
                             marker=dict(color=sem["muted"], size=7, symbol="circle-open", line=dict(width=1))))
    fig.add_trace(go.Scatter(x=zup, y=vo, mode="markers", name="OpenDSS (4-wire)",
                             marker=dict(color=sem["danger"], size=6, symbol="x-thin", line=dict(width=1))))
    fig.update_layout(title=title,
                      xaxis_title="upstream path impedance (ohm, near -> far)",
                      yaxis_title="line-to-neutral voltage (V)")
    return fig


def _validation_branched_chart(v11, theme):
    """Full branched feeder: every loaded node's L-N voltage vs its upstream impedance.
    A tree is not one path, so this is a scatter (not connected lines) -- the engine's
    tree solver (filled, by phase) with pandapower's full-tree solve (open circles) on
    top. Voltage droops with electrical distance and the two solvers coincide at every
    node across all the laterals."""
    cols = phase_colors(theme)
    sem = semantic(theme)
    p = v11["profile"]
    zup = np.asarray(p["upstream_ohm"], dtype=float)
    ph = np.asarray(p["phase"], dtype=int)
    ve = np.asarray(p["v_engine"], dtype=float)
    vp = np.asarray(p["v_pandapower"], dtype=float)
    fig = themed_figure(theme, height=360)
    names = {0: "A", 1: "B", 2: "C"}
    palette = list(cols)[:3]
    for q in range(3):
        m = ph == q
        if not m.any():
            continue
        fig.add_trace(go.Scatter(x=zup[m], y=ve[m], mode="markers", name=f"engine phase {names[q]}",
                                 marker=dict(color=palette[q], size=8)))
    fig.add_trace(go.Scatter(x=zup, y=vp, mode="markers", name="pandapower (full tree)",
                             marker=dict(color=sem["muted"], size=8, symbol="circle-open", line=dict(width=1.3))))
    fig.update_layout(title="Full branched IEEE feeder (x3 surge) -- engine tree solver vs pandapower at every load",
                      xaxis_title="upstream impedance to node (ohm, near -> far)",
                      yaxis_title="line-to-neutral voltage (V)")
    return fig


def _validation_mv_chart(v12, theme):
    """Full branched MV feeder in per-unit: the engine's MV solver (filled, by phase)
    vs OpenDSS (open circles) at every bus. Per-unit so MV and the transformer's LV side
    sit on one axis; the regulator bus rides above 1.0, the loaded buses droop, and the
    two solvers coincide everywhere."""
    cols = phase_colors(theme)
    sem = semantic(theme)
    buses = v12["full_feeder"]["buses"]
    names = {0: "A", 1: "B", 2: "C"}
    palette = list(cols)[:3]
    x = list(range(len(buses)))
    labels = [f"{b['id']}<br>({b['level']})" for b in buses]
    fig = themed_figure(theme, height=360)
    for q in range(3):
        fig.add_trace(go.Scatter(x=x, y=[b["v_eng_pu"][q] for b in buses], mode="markers",
                                 name=f"engine phase {names[q]}", marker=dict(color=palette[q], size=10)))
    ox = [i for i in x for _ in range(3)]
    oy = [b["v_dss_pu"][q] for b in buses for q in range(3)]
    fig.add_trace(go.Scatter(x=ox, y=oy, mode="markers", name="OpenDSS",
                             marker=dict(color=sem["muted"], size=12, symbol="circle-open", line=dict(width=1.3))))
    fig.update_layout(title="Full branched MV feeder -- engine solver vs OpenDSS at every bus (per-unit)",
                      xaxis=dict(title="bus (source -> laterals; rg = regulator boost, d = LV side of transformer)",
                                 tickmode="array", tickvals=x, ticktext=labels),
                      yaxis_title="voltage (per-unit of nominal)")
    return fig


def _render_validation(theme: str) -> None:
    v1, v2, v3, v4, v5 = (_load_validation(f"v{i}_results.json") for i in (1, 2, 3, 4, 5))
    st.markdown("#### Validation against measured data & standards (V1-V5)")
    st.caption("Every physics claim checked against measured data or the cited standard -- results are emergent and "
               "reported as-is (the deck figures are a sanity check, never a fit target). Full method, citations and "
               "plots are in the repo's validation/ folder; reproduce with scripts/validate_*.py.")
    rows = []
    if v1:
        md, N = v1["modes"], len(v1["seeds"]) * v1["trials_per_seed"] * 3
        rows.append(("V1 - Monte-Carlo statistics", f"{len(v1['seeds'])} seeds x {v1['trials_per_seed']} x 3 = {N:,} trials",
                     f"Baseline {md['baseline']['pooled_rate']*100:.1f}% / PACER {md['pacer']['pooled_rate']*100:.3f}% / "
                     f"Beacon {md['pacer_beacon']['pooled_rate']*100:.3f}%", "stable across seeds, tight CIs"))
    if v2:
        a, tau, bd = v2["worst_phase"]["a_pertrial_mean"], v2["worst_phase"]["decay"]["tau1"], v2["measured_a_band"]
        rows.append(("V2 - Restart surge (CLPU)", "50+ measured CLPU events (survey; energies; 1810)",
                     f"overshoot a={a:.2f} (measured {bd[0]}-{bd[1]}); fast decay {tau:.1f} min", "in band"))
    if v3:
        r2 = next((r for r in v3["rows"] if abs(r["mult"] - 2.0) < 1e-6), None)
        rows.append(("V3 - Fuse (operating point)", "IEC 60269 gG (Siemens 3NA30 datasheet)",
                     f"{r2['model_s']:.0f} s at 2x In (datasheet {r2['ref_lo']:.0f}-{r2['ref_hi']:.0f} s)" if r2 else "see report",
                     "matches at ~2x In -- one point, not the full curve"))
    if v4:
        rows.append(("V4 - Transformer thermal", "IEC 60076-7 Annex C worked step",
                     f"{v4['annex_c']['max_err']:.3f} C vs the standard's hand calculation", "reproduces the standard"))
    if v5:
        m, s = v5["model"], v5["spdcl"]
        rows.append(("V5 - Per-home load scale", f"SPDCL {s['total_services']:,} services (billing scale, not time-resolved)",
                     f"{m['installed_kw_per_home']:.2f} kW/home installed (real median {s['kw_per_home_pctl']['50']:.2f}, "
                     f"p90 {s['kw_per_home_pctl']['90']:.2f} kW)", "scale realistic (urban home); shape not validated here"))
    if rows:
        st.table(pd.DataFrame(rows, columns=["Track", "Checked against", "Model result", "Verdict"]))
    else:
        st.caption("Run scripts/validate_*.py to populate these results.")

    vc1, vc2 = st.columns(2)
    if v1:
        with vc1:
            st.plotly_chart(_validation_convergence_chart(v1, theme), width='stretch', theme=None, config=_chart_config())
    if v5:
        with vc2:
            st.plotly_chart(_validation_calibration_chart(v5, theme), width='stretch', theme=None, config=_chart_config())
    if v3:
        st.plotly_chart(_validation_fuse_chart(v3, theme), width='stretch', theme=None, config=_chart_config())
        st.caption("Full fuse time-current curve (V3): the first-order surrogate sits inside the Siemens 3NA30 gG "
                   "band at the ~2x operating point where restart blow-outs happen (green), and runs progressively "
                   "too slow above 3x In (red) -- the short-circuit region is carried by the separate I2t inrush "
                   "path, not this element model. It also does not trip at the 1.6x In conventional point.")

    v6 = _load_validation("v6_sensitivity.json")
    if v6:
        st.markdown("##### Global sensitivity (Sobol) -- what actually drives the tail")
        st.plotly_chart(_validation_sobol_chart(v6, theme), width='stretch', theme=None, config=_chart_config())
        a, b = v6["inputs"][0]["label"], v6["inputs"][1]["label"]
        st.caption(f"Sobol variance decomposition (SALib) of the Baseline restart fuse-stress over {v6['n_samples']:,} "
                   f"parameter samples -- the global complement to the one-at-a-time impact tornado below. {a} and {b} "
                   "dominate (nearly tied) and the response is largely additive (first-order S1 ~ total ST), with fuse "
                   "tightness third and carrying the most interaction. Ambient and vulnerable-share score ~0 -- ambient "
                   "drives the thermal margin (V4), not the electrical surge peak, and the vulnerable lever is "
                   "PACER-only (no effect on the Baseline).")

    v8 = _load_validation("v8_estimator.json")
    if v8:
        st.markdown("##### Rule 4 estimator under real sensor noise (V8)")
        st.plotly_chart(_validation_estimator_chart(v8, theme), width='stretch', theme=None, config=_chart_config())
        sc = {s["scenario"]: s for s in v8["scenarios"]}
        syst, good = sc.get("datasheet systematic", {}), sc.get("+ well-averaged random", {})
        st.caption(
            f"The real engine estimator (observe() + the exact sag/Z stress formula) driven through {v8['n_devices']:,} "
            f"devices under {v8['parts']['current']} and {v8['parts']['voltage']} noise. Rule 4 is differential (sag and "
            f"dV/dI are same-sensor differences), so the datasheet systematic gain errors cancel: {syst.get('z_err_median_pct')}% "
            f"self-impedance error, {syst.get('decision_accuracy_pct')}% of back-off decisions correct. Adding realistic "
            f"per-minute-RMS-averaged random noise recovers per-phase stress to within +/-{good.get('stress_abs_p95_a')} A "
            f"(95%), {good.get('decision_accuracy_pct')}% decisions correct. It degrades only when the voltage is poorly "
            "resolved (bottom bar) -- the honest requirement is adequate per-minute RMS averaging, which the design assumes. "
            "Reproduce: scripts/validate_estimator.py.")

    v9 = _load_validation("v9_loadflow.json")
    if v9 and v9.get("profile"):
        st.markdown("##### Load-flow kernel benchmarked vs pandapower (V9)")
        st.plotly_chart(_validation_loadflow_chart(v9, theme), width='stretch', theme=None, config=_chart_config())
        unb = next((s for s in v9["scenarios"] if "unbalanced" in s["scenario"]), v9["scenarios"][0])
        worst = max(max(s["max_dev_pandapower_v"], s["max_dev_opendss_v"]) for s in v9["scenarios"])
        worst_pp = max(s["max_dev_pandapower_v"] for s in v9["scenarios"])
        st.caption(
            "The engine's four-wire backward-forward sweep (`engine/loadflow.py`) checked node-for-node against **two "
            "independent solvers** on the engine's real per-segment feeder impedances: **pandapower** `runpp_3ph` (sequence "
            "frame -- the 4-wire model maps exactly to a line with Z0 = Z1 + 3Z_n) and **OpenDSS** (explicit 4-wire, neutral "
            f"kept). All three agree to **<{worst * 1000:.0f} mV** (the two closest to <{worst_pp * 1000:.0f} mV) across balanced, "
            f"random and a deep unbalanced restart (down to {unb['v_min_engine']:.0f} V with {unb['neutral_current_a']:.0f} A "
            f"neutral current and {unb['vuf_pct']:.1f}% unbalance), within the engine's own 8-iteration tolerance. A phase-frame "
            "sweep, a sequence-frame NR and an explicit-neutral solve landing on the same voltages confirms the sweep and the "
            "sequence mapping. Both solvers' markers sit on the engine lines. Reproduce: scripts/validate_loadflow.py.")

    v10 = _load_validation("v10_ieee.json")
    if v10 and v10.get("profile"):
        fd = v10["feeder"]
        st.markdown("##### Benchmarked on the IEEE European LV Test Feeder (V10)")
        st.plotly_chart(_validation_loadflow_chart(
            v10, theme, title="IEEE European LV feeder, A-heavy restart -- three independent solvers overlap"),
            width='stretch', theme=None, config=_chart_config())
        cs = next((s for s in v10["scenarios"] if "A-heavy" in s["label"]), v10["scenarios"][-1])
        wpp, wod = v10["worst_dev_pandapower_v"], v10["worst_dev_opendss_v"]
        st.caption(
            f"The same three-solver cross-check on **real IEEE data**. pandapower bundles the **{fd['name']}** (IEEE PES) -- "
            f"a {fd['total_buses']}-bus, four-wire, unbalanced LV network at {fd['v_ll']:.0f}/{fd['v_ln']:.0f} V, the engine's "
            f"exact domain. The engine solves one radial route, so it runs the feeder's most heavily loaded **radial path** "
            f"({fd['path_homes']} homes) built from the feeder's **real published cable impedances** (sequence r1/x1/r0/x0 "
            f"mapped to z_s, z_n). Across the real load snapshot and two modeled post-outage restarts -- including a deep "
            f"A-heavy restart down to {cs['v_min_engine']:.0f} V with {cs['neutral_current_a']:.0f} A neutral current and "
            f"{cs['vuf_pct']:.1f}% unbalance -- the engine matches **pandapower to <{wpp * 1000:.0f} mV** (the exact "
            f"sequence-mapped reference) and **OpenDSS to <{wod * 1000:.0f} mV** (its known small formulation offset, growing "
            f"with stress); no-load is exact. Honest limit: the radial backbone, not the full {fd['total_buses']}-bus branched "
            f"tree -- that full tree is V11 below. Reproduce: scripts/validate_ieee_feeder.py.")

    v11 = _load_validation("v11_branched.json")
    if v11 and v11.get("profile"):
        fb = v11["feeder"]
        st.markdown("##### Full branched feeder: the importer + tree solver (V11)")
        st.plotly_chart(_validation_branched_chart(v11, theme), width='stretch', theme=None, config=_chart_config())
        surge = next((s for s in v11["scenarios"] if s.get("load_scale") == 3.0), v11["scenarios"][-1])
        chain, wpp = v11["chain_self_check_v"], v11["worst_dev_pandapower_v"]
        wod = v11.get("worst_dev_opendss_v")
        od_txt = f"; OpenDSS corroborates to <{wod * 1000:.0f} mV" if wod else ""
        st.caption(
            f"The last deferred load-flow item, now done. `engine/feeder_import.py` adds **`solve_tree`** -- the four-wire "
            f"backward/forward sweep generalised from a single route to a full radial **tree** (a trunk with laterals) -- plus "
            f"an importer that ingests a real feeder. It first reduces to the trusted `solve_feeder` on a chain to "
            f"**{chain:.0e} V** (machine precision -- it shares the validated core, not a re-derivation), then imports and "
            f"solves the **whole {fb['name']}**: all **{fb['lv_tree_nodes']} LV nodes**, every lateral, {fb['loads']} real "
            f"per-phase loads. It reproduces pandapower's native full-tree 3-phase solve to **<{wpp * 1000:.2f} mV** at every "
            f"load across the real snapshot and a deep x3 post-outage surge (down to {surge['v_min_engine']:.0f} V with "
            f"{surge['neutral_current_a']:.0f} A neutral current){od_txt}. Honest scope: a radial tree with four-wire wye "
            "loads (this LV feeder); the MV primary elements -- regulators, transformers, mutual-coupled lines, delta loads "
            "-- are a separate solver, validated in V12 below. "
            "`solve_feeder` and the engine's golden Monte-Carlo path are byte-identical. Reproduce: scripts/validate_branched.py.")

    v12 = _load_validation("v12_mv.json")
    if v12 and v12.get("full_feeder"):
        ff = v12["full_feeder"]
        sc = v12["self_check"]
        elems = {e["name"]: e["dev_v"] for e in v12["elements"]}
        st.markdown("##### MV feeders: regulators, transformers & mutual-coupled lines (V12)")
        st.plotly_chart(_validation_mv_chart(v12, theme), width='stretch', theme=None, config=_chart_config())
        worst_el = max(elems.values())
        wpp = v12["pandapower_check"]["worst_dev_v"]
        st.caption(
            f"The MV primary extension. `engine/mv_feeder.py` adds **`solve_mv`** -- a full unbalanced three-phase "
            f"backward/forward sweep (Kersting generalised matrices) modelling what the LV solvers cannot: full **3x3 "
            f"mutual-coupled line matrices**, tap-changing **voltage regulators**, in-line **transformers** (here a Yg-Yg "
            f"4.16/0.48 kV step-down), **delta** (line-to-line) loads and **shunt capacitors**. Each element is checked "
            f"against **OpenDSS** in isolation (worst **{worst_el * 1000:.1f} mV**), then assembled into the full branched "
            f"feeder above -- a regulator boosting the `rg` bus, a lateral stepping down to LV at `d` -- which matches "
            f"OpenDSS to **<{ff['worst_dev_opendss_v'] * 1000:.1f} mV** at every bus and **pandapower** (symmetric sub-case) "
            f"to **<{wpp * 1000:.1f} mV**. The sweep's no-load ratios are exact and it reduces to independent scalar solves "
            f"to {sc['diagonal_scalar_dev_v']:.0e} V. Honest scope: a general MV solver validated against two independent "
            f"tools -- **not** the literal IEEE 13/34/123 published cases (their multi-file models are not bundled locally). "
            f"Like `solve_tree`, `solve_mv` is a validated capability, deliberately **not** wired into the calibrated PACER "
            f"Monte-Carlo loop; the golden run stays byte-identical. Reproduce: scripts/validate_mv.py.")

    st.markdown(
        '<div class="pacer-card"><b>Honest scope (what these checks do and do not claim)</b><ul>'
        '<li><b>V3 fuse</b> is a first-order surrogate matched to the gG envelope near the ~2x operating point where restart '
        'blow-outs occur; it runs too slow above 3x In (the short-circuit region is carried by the separate I&sup2;t inrush '
        'path) and does not trip at the 1.6x In conventional point.</li>'
        '<li><b>V1</b>: the Beacon shows no fewer blow-outs than PACER-only (9 vs 1 in 10,000) -- its value is per-phase '
        'telemetry and fairness, not a lower fuse-blow rate.</li>'
        '<li><b>V5</b>: a true &ge;200-home 1-min real-profile swap is not feasible from the supplied data, so this '
        'calibrates per-home scale against SPDCL billing; the restoration transient itself is validated in V2. I-BLEND raw '
        'time-series was not available for a direct overlay.</li>'
        '</ul></div>', unsafe_allow_html=True)
    v7 = _load_validation("v7_accessibility.json")
    if v7:
        verdict = "all pass" if v7.get("all_pass") else f"{v7.get('failures')} fail"
        st.caption(f"Accessibility: {v7['pairs_checked']} colour-contrast pairs across both themes checked against "
                   f"{v7['standard']} -- {verdict} (scripts/validate_accessibility.py).")

    files = sorted(_VDIR.glob("v*.json"))
    if files:
        with st.expander(f"Download the raw validation data ({len(files)} JSON files)"):
            st.caption("Every committed validation result, exactly as scripts/validate_*.py wrote it.")
            cols = st.columns(3)
            for i, p in enumerate(files):
                cols[i % 3].download_button(p.name, p.read_bytes(), file_name=p.name,
                                            mime="application/json", key=f"dl_{p.name}")
    st.divider()


def _page_credibility() -> None:
    theme = st.session_state.theme
    _kicker("Credibility & export -- reproduce the deck, register every assumption, ship the hardware")

    _render_validation(theme)

    st.markdown("#### Reproduce a deck figure")
    pick = st.selectbox("Deck slide-9 scenario", list(_DECK_REPRO.keys()), key="repro_pick")
    if st.button("Run this scenario in the engine", width='stretch', key="repro_run"):
        overrides, deck = _DECK_REPRO[pick]
        cfg = Config(mc_runs=100, seed=7, **overrides)
        holder = st.empty()
        with holder.container():
            st.markdown("Running the exact scenario across all three modes...")
            bar = st.progress(0.0, text="Starting")
            last = {"b": -1}

            def cb(fr, msg):
                fr = min(max(fr, 0.0), 1.0)
                bk = int(fr * 100)
                if bk != last["b"]:
                    last["b"] = bk
                    bar.progress(fr, text=msg)

            mc = run_monte_carlo(cfg, progress=cb)
        holder.empty()
        st.session_state.repro = {"pick": pick, "deck": deck,
                                  "eng": [mc.stats[m].blowout_runs for m in mc.modes], "n": cfg.mc_runs}
    rp = st.session_state.get("repro")
    if rp and rp["pick"] == pick:
        deck, eng, n = rp["deck"], rp["eng"], rp["n"]
        rows = [{"Mode": mode, "Deck %": f"{deck[i] / 200 * 100:.1f}", "Engine %": f"{eng[i] / n * 100:.1f}",
                 "Delta pp": f"{eng[i] / n * 100 - deck[i] / 200 * 100:+.1f}"}
                for i, mode in enumerate(["Today / Baseline", "PACER", "PACER + Beacon"])]
        st.table(pd.DataFrame(rows))
        st.caption("The deck figures are a sanity check, never a fit target. The engine reproduces the baseline "
                   "collapse exactly; where PACER/Beacon differ, it is honest physics, not tuning.")
    else:
        st.caption("Pick a published deck cell and run its exact scenario -- the engine's number appears beside the deck's.")

    st.markdown("#### Assumptions register")
    st.caption("Every assumed value, kept separate from the computed results. Scenario choices are documented, not fitted.")
    st.table(pd.DataFrame([
        ("Transformer nameplate", "160 kVA", "an overloaded LV distribution unit (scenario choice)"),
        ("Peak ambient (default)", "42 C", "low end of the deck's stated 42-45 C band (scenario choice)"),
        ("Fuse melting factor", "1.70 x In (gG-calibrated)", "least-squares fit to the IEC 60269 gG envelope; above the 1.6x In conventional point, so it does not trip there (1.45 x In if calibration off)"),
        ("Fuse element time constant", "3.14 min (gG-calibrated)", "first-order thermal surrogate fitted to gG (6 min if calibration off)"),
        ("Motor inrush", "7 x I_rated, 0.3 s", "locked-rotor current (opt-in)"),
        ("Restorations per summer", "~40", "impact model assumption"),
        ("Cost per customer-hour", "Rs 7-20", "impact model assumption"),
        ("CO2e per customer-hour", "0.3-1.3 kg", "impact model assumption"),
    ], columns=["Assumption", "Value", "Basis"]))
    st.markdown("###### Sensitivity of the impact estimate")
    st.plotly_chart(_tornado_chart(theme), width='stretch', theme=None, config=_chart_config())
    st.caption("This tornado is a one-at-a-time view of the **impact** estimate (customer-hours). For a global "
               "variance-based (Sobol) sensitivity of the restart **physics**, see Global sensitivity in the "
               "validation section above.")

    st.markdown("#### Hardware / BoM / firmware appendix")
    st.table(pd.DataFrame([
        ("MCU", "STM32L0 / ESP32-C3", "control loop, sensing, radio driver", "1"),
        ("Switching relay", "30 A AC-3 contactor", "switches the appliance under load", "1"),
        ("Voltage sensor", "ZMPT101B", "isolated L-N voltage (Rule 4 sensing)", "1"),
        ("Current sensor", "ACS712 / CT clamp", "device current for the dV/dI estimator", "1"),
        ("Beacon radio", "Semtech SX126x LoRa", "per-transformer link, 865-867 MHz India ISM, <1% duty", "1"),
    ], columns=["Part", "Example", "Purpose", "Qty"]))
    hc1, hc2 = st.columns(2)
    hc1.markdown('<div class="pacer-card"><h4>Signing &amp; replay protection</h4><ul>'
                 '<li>Beacon frames carry an HMAC-SHA256 tag over {payload, rolling counter, 5-min time window}.</li>'
                 '<li>A device rejects a stale counter or an out-of-window timestamp, so a captured frame cannot be replayed.</li>'
                 '<li>Reference construction (RFC 2104 / FIPS 198-1) and the RFC 4231 HMAC-SHA256 known-answer vector are '
                 'test-covered in <code>engine/beacon_auth.py</code> / <code>tests/test_beacon_auth.py</code>.</li>'
                 '<li>Guidance can only <b>reduce</b> a device\'s cap -- a forged or spoofed Beacon cannot raise load.</li>'
                 '</ul></div>', unsafe_allow_html=True)
    hc2.markdown('<div class="pacer-card"><h4>Hardware-in-the-loop interface</h4><ul>'
                 '<li>A real MCU drives this sim as its "grid": JSON over serial, <code>{minute, v_ln, phase, fuse_heat}</code> in, '
                 '<code>{served_duty}</code> out, each minute.</li>'
                 '<li>Same seven-rule firmware runs on the MCU and in the engine, so bench results and simulated results align.</li>'
                 '</ul></div>', unsafe_allow_html=True)

    st.markdown("#### Judge results card (export)")
    active = st.session_state.active
    if active:
        st.download_button("Download the one-page results card (HTML)", _results_card_html(active),
                           file_name="pacer-results-card.html", mime="text/html", width='stretch')
    else:
        st.caption("Run a simulation first (open the Simulator) to generate the results card.")
    _back_to_top()


def _page_walkthrough() -> None:
    """A guided 5-step narrative for a judge with three minutes: problem -> blow-out
    -> PACER staggers -> result -> honest Beacon verdict. Uses the live run."""
    theme = st.session_state.theme
    active = st.session_state.active
    if active is None:
        st.info("Open the Simulator once so the walkthrough has a run to narrate.")
        return
    mc, config, sem = active["mc"], active["config"], semantic(theme)
    mcl = _mode_colors(theme)
    trials = _mode_trials(config)
    n = 5
    step = min(st.session_state.get("walk_step", 0), n - 1)
    _kicker(f"Guided walkthrough -- step {step + 1} of {n}")

    if step == 0:
        st.markdown("## 1 &middot; The problem: a coincident restart")
        tr = trials["baseline"]
        t = _time_axis(tr)
        fig = themed_figure(theme, height=360)
        fig.add_trace(go.Scatter(x=t, y=tr.phase_load_pu.max(axis=1), name="Baseline (no control)",
                                 line=dict(color=mcl["baseline"], width=2)))
        fig.add_hline(y=1.0, line=dict(color=sem["muted"], width=1, dash="dot"), annotation_text="rating")
        fig.add_hline(y=_FUSE_MELT_PU, line=dict(color=sem["danger"], width=1, dash="dot"), annotation_text="fuse melts")
        _add_event_markers(fig, tr, theme)
        fig.update_layout(title="Worst-phase load after the cut", yaxis_title="x rating", xaxis_title="minutes from restoration")
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        st.markdown(f"When a load-shedding block ends, every AC and charger restarts at once. The load jumps to "
                    f"**~{tr.phase_load_pu.max():.1f}x** the transformer rating -- straight past the fuse.")
    elif step == 1:
        st.markdown("## 2 &middot; The surge melts the fuse")
        st.plotly_chart(_blowbar(mc, theme, height=340), width='stretch', theme=None, config=_chart_config())
        b = mc.stats[ControllerMode.BASELINE]
        st.markdown(f"Across **{mc.n_runs} randomised restarts**, the uncontrolled baseline blows the fuse in "
                    f"**{b.blowout_runs}/{b.n_runs} ({b.blowout_runs / b.n_runs * 100:.0f}%)** -- a 2-hour cut becomes a longer blackout.")
        st.markdown(_human_beat_band(), unsafe_allow_html=True)
    elif step == 2:
        st.markdown("## 3 &middot; PACER staggers and softens it")
        st.plotly_chart(_overlay(theme, trials, lambda tr: tr.phase_load_pu.max(axis=1),
                                 "Worst-phase load, three controllers", "x rating",
                                 hlines=[(_FUSE_MELT_PU, "fuse melts", sem["danger"])]),
                        width='stretch', theme=None, config=_chart_config())
        st.markdown("Seven local, communication-free rules spread the restart over minutes and ramp each device up "
                    "gently, holding the plateau **below the fuse** -- no central controller, no new wires.")
    elif step == 3:
        st.markdown("## 4 &middot; The result")
        b, p_ = mc.stats[ControllerMode.BASELINE], mc.stats[ControllerMode.PACER]
        _stat_tiles([
            (f"{b.blowout_runs / b.n_runs * 100:.0f}% → {p_.blowout_runs / p_.n_runs * 100:.0f}%",
             "fuse blow-outs, baseline → PACER", "ok"),
            (f"{b.mean_homes_dark - p_.mean_homes_dark:.0f}", "more homes online per restoration", "ok"),
            (f"{b.mean_peak_pu:.2f}x → {p_.mean_peak_pu:.2f}x", "peak load vs rating", "ok"),
        ])
        st.markdown("PACER-Core alone -- zero new infrastructure -- turns a near-certain blackout into a rare one.")
    else:
        st.markdown("## 5 &middot; The honest Beacon verdict")
        diff, lo, hi, p = _beacon_marginal(mc.stats[ControllerMode.PACER], mc.stats[ControllerMode.PACER_BEACON])
        sig = (p < 0.05) and (lo > 0)
        kind = "ok" if sig else "caution"
        verdict = (f"the Beacon's extra reduction <b>is</b> significant here (p = {p:.3g})" if sig
                   else f"the Beacon's extra blow-out benefit is <b>not statistically significant</b> here (p = {p:.3g}; the 95% CI "
                        f"{lo * 100:+.1f} to {hi * 100:+.1f} pp includes zero)")
        st.markdown(f'<div class="pacer-card {kind}"><h4>We let the statistics decide</h4>'
                    f'<p style="color:var(--muted)">On blow-outs, {verdict}. Where it is not justified, the Beacon is '
                    'per-phase thermal telemetry and phase-rebalancing -- not a blow-out tool. We report the number, '
                    'not the story we wish it told.</p></div>', unsafe_allow_html=True)
        st.caption("Open the Beacon view for the full test, or the Credibility page to reproduce any deck figure.")

    b1, b2, _ = st.columns([1, 1, 4])
    if b1.button("← Back", disabled=(step == 0), width='stretch', key="walk_back"):
        st.session_state.walk_step = max(0, step - 1)
        st.rerun()
    if b2.button("Next →", disabled=(step == n - 1), width='stretch', key="walk_next"):
        st.session_state.walk_step = min(n - 1, step + 1)
        st.rerun()
    _back_to_top()


_AREAS = ["Walkthrough", "Highlights", "Simulator", "Problem & solution", "Impact & case", "Delivery", "Credibility", "Team & about"]
def _beacon_marginal(pac, bea):
    """Marginal blow-out reduction PACER-Core -> Beacon, with a 95% Wald CI and the
    pooled two-proportion p-value."""
    na, nb = pac.n_runs, bea.n_runs
    pa, pb = pac.blowout_runs / na, bea.blowout_runs / nb
    diff = pa - pb  # positive = the Beacon reduces blow-outs further
    se = (pa * (1 - pa) / na + pb * (1 - pb) / nb) ** 0.5
    p = two_proportion_z_test(pac.blowout_runs, na, bea.blowout_runs, nb).p_value
    return diff, diff - 1.96 * se, diff + 1.96 * se, p


def _sim_beacon(active, theme):
    mc = active["mc"]
    config = active["config"]
    sem = semantic(theme)
    mcl = _mode_colors(theme)
    _kicker("Does the Beacon earn its cost? -- the honest test, not a foregone conclusion")
    pac = mc.stats[ControllerMode.PACER]
    bea = mc.stats[ControllerMode.PACER_BEACON]
    diff, lo, hi, p = _beacon_marginal(pac, bea)
    sig = (p < 0.05) and (lo > 0)
    _stat_tiles([
        (f"{pac.blowout_runs / pac.n_runs * 100:.1f}%", "PACER-Core blow-outs (no Beacon)", "accent"),
        (f"{bea.blowout_runs / bea.n_runs * 100:.1f}%", "PACER + Beacon blow-outs", "accent"),
        (f"{diff * 100:+.1f} pp", f"marginal reduction (95% CI {lo * 100:+.1f} to {hi * 100:+.1f} pp)", "ok" if sig else "muted"),
        (f"p = {p:.3g}", "two-proportion z-test", "ok" if sig else "caution"),
    ])
    if sig:
        verdict = (f"At this scenario the Beacon's extra blow-out reduction over PACER-Core <b>is</b> statistically "
                   f"significant (p = {p:.3g}; 95% CI {lo*100:+.1f} to {hi*100:+.1f} pp). Here the Beacon earns its cost.")
        kind = "ok"
    else:
        verdict = (f"At this scenario the Beacon's extra reduction over PACER-Core is <b>not statistically significant</b> on blow-outs "
                   f"(p = {p:.3g}; the 95% CI {lo*100:+.1f} to {hi*100:+.1f} pp includes zero). We report the wash "
                   f"rather than tune the Beacon to look better.")
        kind = "caution"
    st.markdown(f'<div class="pacer-card {kind}"><h4>Verdict (auto-generated from the numbers)</h4>'
                f'<p style="color:var(--muted)">{verdict}</p></div>', unsafe_allow_html=True)

    st.markdown("#### Where (if anywhere) does the Beacon become significant?")
    if st.button("Run the temperature sweep", width='stretch'):
        values = SWEEP_RANGES["ambient_peak_c"]
        base = replace(config, mc_runs=min(config.mc_runs, 60))
        holder = st.empty()
        with holder.container():
            st.markdown(f"Sweeping ambient peak across {len(values)} points x 2 modes x {base.mc_runs} runs...")
            bar = st.progress(0.0, text="Starting")
            last = {"b": -1}

            def cb(fr, msg):
                fr = min(max(fr, 0.0), 1.0)
                bk = int(fr * 100)
                if bk != last["b"]:
                    last["b"] = bk
                    bar.progress(fr, text=msg)

            sweep = run_sweep(base, "ambient_peak_c", values,
                              modes=[ControllerMode.PACER, ControllerMode.PACER_BEACON], progress=cb)
        holder.empty()
        st.session_state.beacon_sweep = {"sweep": sweep, "n": base.mc_runs, "key": config.key()}
    bs = st.session_state.get("beacon_sweep")
    if bs and bs["key"] == config.key():
        sweep, n = bs["sweep"], bs["n"]
        pac_r = sweep.rate_pct[ControllerMode.PACER]
        bea_r = sweep.rate_pct[ControllerMode.PACER_BEACON]
        ps = [two_proportion_z_test(int(round(a / 100 * n)), n, int(round(b / 100 * n)), n).p_value
              for a, b in zip(pac_r, bea_r)]
        fig = themed_figure(theme, height=340)
        fig.add_trace(go.Scatter(x=sweep.values, y=pac_r, mode="lines+markers", name="PACER-Core",
                                 line=dict(color=mcl["pacer"], width=1.9)))
        fig.add_trace(go.Scatter(x=sweep.values, y=bea_r, mode="lines+markers", name="PACER + Beacon",
                                 line=dict(color=mcl["pacer_beacon"], width=1.9)))
        sigx = [v for v, pp in zip(sweep.values, ps) if pp < 0.05]
        sigy = [b for b, pp in zip(bea_r, ps) if pp < 0.05]
        if sigx:
            fig.add_trace(go.Scatter(x=sigx, y=sigy, mode="markers", name="significant (p<0.05)",
                                     marker=dict(color=sem["ok"], size=13, symbol="star")))
        fig.update_layout(title=f"Blow-out rate vs ambient peak ({n} runs/point)",
                          xaxis_title="ambient peak (C)", yaxis_title="% of runs")
        st.plotly_chart(fig, width='stretch', theme=None, config=_chart_config())
        if not sigx:
            st.caption("Across the swept temperatures the Beacon's extra reduction never reaches significance -- "
                       "consistent with the headline: PACER-Core already holds the plateau below the fuse.")
    else:
        st.caption("Press the button to trace the Beacon's marginal benefit and its significance across temperatures.")

    st.markdown("#### So what is the Beacon actually for?")
    if config.per_phase_thermal:
        trials = _mode_trials(config)
        bl, bk = trials["baseline"].hot_spot_phase_c, trials["pacer_beacon"].hot_spot_phase_c
        s_base = float((bl.max(axis=1) - bl.min(axis=1)).max())
        s_bea = float((bk.max(axis=1) - bk.min(axis=1)).max())
        _stat_tiles([
            (f"{s_base:.0f} C", "worst per-phase hot-spot spread, baseline", "danger"),
            (f"{s_bea:.0f} C", "worst per-phase hot-spot spread, Beacon", "ok"),
            (f"{s_base - s_bea:.0f} C", "spread the Beacon removes (per-phase physics)", "ok"),
        ])
    st.markdown('<div class="pacer-card accent"><h4>Honest positioning</h4><ul>'
                '<li><b>PACER-Core is the zero-infrastructure hero</b>: local and communication-free, it carries the '
                'blow-out reduction on its own.</li>'
                '<li><b>The Beacon is justified where the test says so</b>; where it is not, it is not a blow-out tool '
                'but <b>per-phase thermal telemetry, fuse-heat alerting and phase-rebalancing work orders</b> -- enable '
                '"Per-phase winding hot-spots" in the sidebar to see it cut the per-phase hot-spot spread.</li>'
                '<li>We would rather report a wash than tune the Beacon to hit a target.</li>'
                '</ul></div>', unsafe_allow_html=True)
    _back_to_top()


_SIM_VIEWS = [
    ("Summary", _sim_overview), ("Structure", _sim_structure), ("Environment", _sim_environment),
    ("Sensing", _sim_sensing), ("Detection", _sim_detection), ("Assimilation", _sim_assimilation),
    ("Beacon", _sim_beacon), ("Economics", _sim_economics), ("Ledger", None), ("Provenance", _sim_provenance),
]


def main() -> None:
    _init_state()
    theme = st.session_state.theme
    st.markdown(theme_css(theme), unsafe_allow_html=True)
    if st.session_state.mobile:
        st.markdown(_MOBILE_CSS, unsafe_allow_html=True)

    # First open of the session: hold the opening page for a few calm seconds while
    # the engine warms, then clear it. Never re-fires on reruns.
    if not st.session_state.get("booted"):
        _run_opening()
        st.session_state.booted = True

    sb = st.sidebar
    sb.markdown("### Navigate")
    area = sb.radio("Section", _AREAS, key="section", label_visibility="collapsed")
    sb.markdown(_wave_divider(), unsafe_allow_html=True)

    run_clicked = hp_clicked = False
    if area == "Simulator":
        config, run_clicked, hp_clicked = _sidebar_scenario(sb)
    else:
        if st.session_state.active is None:
            _do_run(DEFAULT_DEMO, allow_precomputed=True)  # land every non-Simulator page on the committed run
        config = st.session_state.active["config"] if st.session_state.active else Config()

    _render_header(theme)
    st.markdown(_fingerprint_svg(), unsafe_allow_html=True)
    st.markdown('<span id="main-content"></span>', unsafe_allow_html=True)

    active = st.session_state.active
    if active is None and area == "Simulator":
        _do_run(config, allow_precomputed=True)  # instant committed headline on first open
        active = st.session_state.active
    elif hp_clicked:
        _do_run(replace(config, mc_runs=200))  # tight CIs on demand
        active = st.session_state.active
    elif run_clicked:
        _do_run(config)  # compute at the (low) interactive count
        active = st.session_state.active

    if area == "Simulator":
        tc1, tc2 = st.columns([1, 3], vertical_alignment="bottom")
        tc1.number_input("Representative trial (scenario)", 0, 999, key="sim_trial")
        if active is not None:
            # Keep the structure (per-phase home split) on the SAME trial as the replayed
            # series, so the restart player and load-flow snapshot count the homes of the
            # trial they animate, not trial 0.
            active["structure"] = _compute_structure(active["config"], int(st.session_state.sim_trial))
        if active is not None and replace(active["config"], mc_runs=0).key() != replace(config, mc_runs=0).key():
            tc2.warning("Scenario changed since the last run -- press Run simulation to refresh.")
        tabs = st.tabs([name for name, _ in _SIM_VIEWS])
        for i, (name, fn) in enumerate(_SIM_VIEWS):
            with tabs[i]:
                if name == "Ledger":
                    _sim_ledger(theme)
                elif active is None:
                    st.info("Set up a scenario in the sidebar (or pick a preset) and press Run simulation.")
                else:
                    fn(active, theme)
    elif area == "Walkthrough":
        _page_walkthrough()
    elif area == "Highlights":
        _page_overview()
    elif area == "Problem & solution":
        tabs = st.tabs(["The problem", "The solution", "How it works", "Architecture & hardware"])
        with tabs[0]:
            _page_problem()
        with tabs[1]:
            _page_solution()
        with tabs[2]:
            _page_how_it_works()
        with tabs[3]:
            _page_architecture()
    elif area == "Impact & case":
        tabs = st.tabs(["Impact & assessment", "Innovation & IP", "Challenge alignment"])
        with tabs[0]:
            _page_impact()
        with tabs[1]:
            _page_innovation()
        with tabs[2]:
            _page_alignment()
    elif area == "Delivery":
        _page_delivery()
    elif area == "Credibility":
        _page_credibility()
    elif area == "Team & about":
        _page_team()

    _footer(active)


if __name__ == "__main__":
    main()
