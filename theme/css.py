"""Injected CSS for the app's flat, bordered design system.

Cards, inputs and the active nav item are defined by a hairline border and a
faint drop shadow -- no heavy fills or extrusions. One toggle flips the whole set
between the light and dark palettes. Type is IBM Plex Sans for text and headings,
IBM Plex Mono for numbers and code; SVG drawings fill against a dedicated
``--panel`` tone so they stay legible against same-coloured cards.
"""

from __future__ import annotations

from theme.palette import palette

_FONT_IMPORT = (
    "@import url('https://fonts.googleapis.com/css2?"
    "family=IBM+Plex+Sans:wght@400;500;600;700&"
    "family=IBM+Plex+Mono:wght@400;500;600&display=swap');"
)

_RULES = """
:root { --radius: 8px; --radius-sm: 6px; --radius-pill: 999px; }

html, body, [class*="css"], .stMarkdown, p, li, label, input, button, select, textarea {
  font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif;
}
.stApp { background: var(--bg); color: var(--text); }
.block-container { padding-top: 0.6rem; padding-bottom: 4rem; max-width: 1180px; }

/* Headings -- a 30/22/16/13 scale anchored on the hero; consistent rhythm */
h1, h2, h3, h4, h5, h6, .pacer-display {
  font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; color: var(--text); letter-spacing: -0.005em;
  margin-top: 0.6rem; margin-bottom: 0.5rem; line-height: 1.3;
}
h1 { font-size: 1.375rem; font-weight: 600; }
h2 { font-size: 1.125rem; font-weight: 600; }
h3 { font-size: 1rem; font-weight: 600; }
h4 { font-size: 0.9375rem; font-weight: 600; }
h6 { font-size: 0.8125rem; font-weight: 600; color: var(--muted); letter-spacing: 0.01em; }
/* tabular figures everywhere data lines up in columns */
[data-testid="stTable"] td, [data-testid="stDataFrame"], .pacer-stat .n, [data-testid="stMetricValue"] {
  font-variant-numeric: tabular-nums; font-feature-settings: "tnum" 1;
}
p, li, label, .stMarkdown { color: var(--text); }
a { color: var(--accent-ink); text-decoration: none; }
a:hover { text-decoration: underline; }

/* Data / mono */
[data-testid="stMetricValue"], .pacer-mono, code, pre, [data-testid="stDataFrame"],
[data-testid="stTable"], .stDataFrame, .stCode {
  font-family: 'IBM Plex Mono', ui-monospace, monospace; font-variant-numeric: tabular-nums;
  font-feature-settings: "tnum" 1;
}
[data-testid="stMetricLabel"] { color: var(--muted); font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-size: 0.82rem; }
[data-testid="stMetricDelta"] { font-family: 'IBM Plex Mono', monospace; }

/* Metric -> one card style: hairline border + faint elevation */
[data-testid="stMetric"] {
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 1rem 1.1rem;
  box-shadow: var(--shadow);
}
[data-testid="stMetricValue"] {
  font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-size: 1.5rem; font-weight: 600; color: var(--text);
}

/* Sidebar -- flat, a single hairline divider */
[data-testid="stSidebar"] { background: var(--surface); border-right: 1px solid var(--border); }
[data-testid="stSidebar"] .block-container { padding-top: 1rem; }
/* config hierarchy: h3 = group (prominent, separated), h6 = sub-group (quiet) */
[data-testid="stSidebar"] h3 { font-size: 0.82rem; letter-spacing: 0.01em;
  color: var(--text); font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-weight: 700; margin: 1.2rem 0 0.4rem; }
[data-testid="stSidebar"] h6 { font-size: 0.76rem; letter-spacing: 0.01em;
  color: var(--muted); font-weight: 600; margin: 0.75rem 0 0.1rem; }
[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p { font-size: 0.86rem; }

/* Sidebar nav: a flat menu; the active item is tinted with an accent marker */
[data-testid="stSidebar"] div[role="radiogroup"] { gap: 0.15rem; }
[data-testid="stSidebar"] div[role="radiogroup"] > label {
  display: flex; align-items: center; width: 100%;
  padding: 0.5rem 0.75rem; margin: 0; border-radius: var(--radius-sm);
  cursor: pointer; transition: background 0.12s ease, color 0.12s ease;
  border-left: 2px solid transparent;
  color: var(--muted); font-weight: 500; font-size: 0.92rem; background: transparent;
}
[data-testid="stSidebar"] div[role="radiogroup"] > label:hover { color: var(--text); background: var(--surface-2); }
[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child { display: none; }  /* hide radio dot */
[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
  color: var(--text); font-weight: 600; background: var(--accent-soft); border-left-color: var(--accent);
}

/* Buttons -- flat bordered; primary is solid ink */
.stButton > button, .stDownloadButton > button {
  border: 1px solid var(--border); background: var(--surface); color: var(--text);
  border-radius: var(--radius-sm); font-weight: 600; font-size: 0.9rem; padding: 0.45rem 1.1rem; transition: all 0.12s ease;
}
.stButton > button:hover, .stDownloadButton > button:hover { color: var(--accent-ink); border-color: var(--accent); }
.stButton > button:active, .stDownloadButton > button:active { background: var(--surface-2); }
.stButton > button[kind="primary"] {
  background: var(--cta-bg); color: var(--cta-fg); border-color: var(--cta-bg);
}
.stButton > button[kind="primary"]:hover { filter: brightness(1.12); color: var(--cta-fg); }
.stButton > button[kind="primary"]:active { filter: brightness(0.92); }

/* Inputs -- flat, hairline border */
.stTextInput input, .stNumberInput input, [data-baseweb="input"], [data-baseweb="select"] > div,
.stTextArea textarea {
  background: var(--surface) !important; color: var(--text); border: 1px solid var(--border) !important; border-radius: var(--radius-sm);
}
[data-baseweb="input"], [data-baseweb="select"] > div { border-radius: var(--radius-sm); }
.stTextArea textarea { border-radius: var(--radius-sm); }
.stNumberInput button { background: var(--surface); border: 1px solid var(--border); color: var(--muted); }
.stNumberInput button:hover { color: var(--accent-ink); }
[data-baseweb="slider"] div[role="slider"] { background: var(--accent); }
[data-testid="stSlider"] [data-baseweb="slider"] > div > div > div { background: var(--accent); }

/* Tabs -- flat, the active tab carries an accent underline */
[data-baseweb="tab-list"] { border-bottom: 1px solid var(--border); gap: 0.1rem; flex-wrap: wrap; }
[data-baseweb="tab"] {
  color: var(--muted); font-weight: 600; font-size: 0.9rem; padding: 0.45rem 0.85rem;
  background: transparent; transition: color 0.12s ease;
}
[data-baseweb="tab"]:hover { color: var(--text); }
[data-baseweb="tab"][aria-selected="true"] { color: var(--text); }
[data-baseweb="tab-highlight"] { background: var(--accent); height: 2px; }
[data-baseweb="tab-border"] { background: transparent; height: 0; }

/* Expander -- one card style */
[data-testid="stExpander"] { border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface); overflow: hidden; box-shadow: var(--shadow); }
[data-testid="stExpander"] summary { color: var(--text); font-weight: 600; }
[data-testid="stExpander"] summary:hover { color: var(--accent-ink); }

/* DataFrame / table -- flat bordered */
[data-testid="stDataFrame"] { border: 1px solid var(--border); border-radius: var(--radius-sm); overflow: hidden; }
[data-testid="stTable"] table { border-color: var(--border); }
[data-testid="stTable"] thead th { background: var(--surface-2); color: var(--muted); font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-weight: 600; }

/* Progress -- flat track, accent fill */
[data-testid="stProgress"] > div { background: var(--surface-2); border: 1px solid var(--border); border-radius: var(--radius-pill); }
[data-testid="stProgress"] div[role="progressbar"] > div { background: var(--accent); border-radius: var(--radius-pill); }

/* Code blocks -- flat bordered */
pre, code, .stCode { background: var(--surface-2) !important; color: var(--text) !important; border: 1px solid var(--border); border-radius: var(--radius-sm); }

/* Alerts -- flat bordered */
[data-testid="stAlert"] { border-radius: var(--radius-sm); border: 1px solid var(--border); }

/* Hide default chrome */
#MainMenu, [data-testid="stToolbar"], [data-testid="stDecoration"], footer { display: none !important; }
[data-testid="stHeader"] { background: transparent; height: 0; }

/* Accessibility: visible keyboard focus (WCAG 2.4.7). The flat controls strip the
   default outline, so keyboard users need an explicit ring. */
.stButton > button:focus-visible, .stDownloadButton > button:focus-visible,
.stNumberInput button:focus-visible,
.stTextInput input:focus-visible, .stNumberInput input:focus-visible, .stTextArea textarea:focus-visible,
[data-baseweb="tab"]:focus-visible,
[data-baseweb="slider"] div[role="slider"]:focus-visible,
[data-testid="stExpander"] summary:focus-visible,
a:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 3px;
}
/* baseweb wraps inputs/selects -- ring the wrapper when the inner control is focused */
[data-baseweb="input"]:focus-within, [data-baseweb="select"] > div:focus-within {
  outline: 2px solid var(--accent); outline-offset: 2px;
}
/* the sidebar nav hides the radio dot, so surface focus on the label itself */
[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:focus-visible) {
  outline: 2px solid var(--accent); outline-offset: 2px; color: var(--text);
}

/* Respect reduced-motion (WCAG 2.3.3): drop the hover lifts and transitions */
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition-duration: 0.001ms !important; animation-duration: 0.001ms !important; }
  .pacer-stat:hover, .pacer-card:hover { transform: none !important; }
}

/* ---- custom components -------------------------------------------------- */

/* Technical title header -- a static masthead card leading with tool + standards */
div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"]:first-child .pacer-header-marker) {
  background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  padding: 20px 24px; margin: 0.4rem 0 1.3rem;
}
.phead { display: flex; align-items: center; gap: 14px; }
.pwm { font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-weight: 700; font-size: 1.9rem; color: var(--text); line-height: 1.05; letter-spacing: -0.025em; }
.pwm span { font-weight: 400; color: var(--accent); }
.pexp { font-family: 'IBM Plex Mono', monospace; font-size: 12px; color: var(--muted); margin-top: 3px; letter-spacing: 0.01em; }
.pdesc { font-size: 15px; color: var(--text); margin: 12px 0 14px; }
.ptags { display: flex; gap: 7px; flex-wrap: wrap; }
.ptags span { font-family: 'IBM Plex Mono', monospace; font-size: 11px; color: var(--muted); background: var(--surface-2); border-radius: 6px; padding: 4px 9px; }
.pacer-build { font-family: 'IBM Plex Mono', monospace; color: var(--muted); font-size: 0.74rem; text-align: right; line-height: 1.5; }
.pacer-build b { color: var(--text); font-weight: 600; }
.pacer-brand { display: flex; align-items: center; gap: 0.6rem; }
.pacer-logo { display: block; flex: none; }
/* Recurring waveform fingerprint -- a hairline at the top of every view */
.pacer-fingerprint { width: 100%; margin: -0.4rem 0 1.1rem; line-height: 0; }
.pacer-fingerprint svg { width: 100%; height: 13px; display: block; }
.pacer-fingerprint path { fill: none; stroke: var(--accent); stroke-width: 1.4; opacity: 0.5;
  stroke-linecap: round; stroke-linejoin: round; vector-effect: non-scaling-stroke; }

/* Hero -- a defined panel with a thin accent top rule */
.pacer-hero { position: relative; border-radius: var(--radius); overflow: hidden; padding: 2.1rem 2.1rem; margin: 0.2rem 0 1.4rem 0;
  background: var(--surface); color: var(--text); border: 1px solid var(--border); border-top: 2px solid var(--accent);
  box-shadow: var(--shadow); }
.pacer-hero .eyebrow { font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-size: 0.74rem; letter-spacing: 0.01em; color: var(--accent-ink); font-weight: 600; }
.pacer-hero h1 { color: var(--text); font-size: 1.875rem; font-weight: 600; margin: 0.4rem 0 0.3rem 0; line-height: 1.12; }
.pacer-hero p { color: var(--muted); font-size: 1.0rem; max-width: 760px; margin: 0; line-height: 1.55; }
.pacer-hero .tags { margin-top: 1.1rem; display: flex; gap: 0.5rem; flex-wrap: wrap; }
.pacer-hero .tag { font-family: 'IBM Plex Mono', monospace; font-size: 0.74rem; padding: 0.25rem 0.7rem; border-radius: var(--radius-pill);
  background: var(--surface-2); color: var(--muted); border: 1px solid var(--border); }

/* Section label + lead -- a quiet eyebrow, sentence case */
.pacer-kicker { font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-size: 0.74rem; letter-spacing: 0.01em; font-weight: 600;
  color: var(--muted); margin: 0.4rem 0 0.5rem; }
.pacer-lead { color: var(--muted); font-size: 0.98rem; line-height: 1.55; margin: 0.2rem 0 0.9rem 0; }

/* Stat tile -- one card style; label bottom-aligns across a row */
.pacer-stat { display: flex; flex-direction: column; border: 1px solid var(--border); border-radius: var(--radius);
  background: var(--surface); padding: 1rem 1.1rem; height: 100%; box-shadow: var(--shadow);
  transition: border-color 0.14s ease; }
.pacer-stat:hover { border-color: var(--muted); }
.pacer-stat .n { font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-variant-numeric: tabular-nums;
  font-size: 1.5rem; font-weight: 600; color: var(--text); line-height: 1.15; letter-spacing: -0.01em; }
.pacer-stat .l { color: var(--muted); font-size: 0.8rem; margin-top: auto; padding-top: 0.4rem; line-height: 1.35; }
.pacer-stat.ok .n { color: var(--ok); }
.pacer-stat.danger .n { color: var(--danger); }
.pacer-stat.caution .n { color: var(--caution); }
/* the single hero figure -- larger, so one number leads and the rest stay quiet */
.pacer-stat.hero .n { font-size: 2.4rem; font-weight: 700; }

/* Content card -- one card style */
.pacer-card { border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface);
  padding: 1.15rem 1.2rem; height: 100%; box-shadow: var(--shadow); transition: border-color 0.14s ease; }
.pacer-card:hover { border-color: var(--muted); }
.pacer-card h4 { margin: 0 0 0.5rem 0; font-size: 0.98rem; }
.pacer-card ul { margin: 0.2rem 0 0 1.05rem; padding: 0; }
.pacer-card li { color: var(--muted); font-size: 0.86rem; margin: 0.25rem 0; line-height: 1.45; }
.pacer-card.accent h4 { color: var(--accent); }
.pacer-card.ok h4 { color: var(--ok); }
.pacer-card.caution h4 { color: var(--caution); }
.pacer-card.danger h4 { color: var(--danger); }

/* Chips -- flat bordered pills */
.pacer-chip { display: inline-block; padding: 0.16rem 0.7rem; border-radius: var(--radius-pill); font-size: 0.72rem;
  font-family: 'IBM Plex Mono', monospace; border: 1px solid var(--border); color: var(--muted); background: var(--surface-2); }
.pacer-chip.ok { color: var(--ok); }
.pacer-chip.danger { color: var(--danger); }
.pacer-chip.caution { color: var(--caution); }
.pacer-chip.accent { color: var(--accent-ink); }

/* Human-beat band -- the equity moment; warm lamp-amber (#E8A33D) used only here */
.pacer-humanband { display: flex; align-items: center; gap: 1.6rem; border: 1px solid var(--border);
  border-radius: var(--radius); background: var(--surface); padding: 1.4rem 1.6rem; margin: 0.4rem 0 1rem;
  box-shadow: var(--shadow); }
.pacer-humanband .art { flex: none; width: 272px; }
.pacer-humanband .art svg { width: 100%; height: auto; display: block; }
.pacer-humanband .copy { flex: 1; min-width: 0; }
.pacer-humanband .big { font-size: 1.45rem; font-weight: 600; color: var(--text); line-height: 1.2;
  letter-spacing: -0.01em; margin: 0 0 0.5rem; }
.pacer-humanband .sub { color: var(--muted); font-size: 0.95rem; line-height: 1.55; margin: 0; }
.pacer-humanband .sub b { color: var(--text); font-weight: 600; }
.pacer-humanband .equity { display: inline-block; margin-top: 0.75rem; font-family: 'IBM Plex Mono', monospace;
  font-size: 0.9rem; font-weight: 600; color: var(--caution); }
.pacer-humanband .hb-line { fill: none; stroke: var(--text); opacity: 0.72; stroke-width: 1.6;
  stroke-linejoin: round; stroke-linecap: round; }
.pacer-humanband .hb-lit { fill: #E8A33D; stroke: #B5791F; stroke-width: 1; }
.pacer-humanband .hb-label { fill: var(--muted); font-family: 'IBM Plex Mono', monospace; font-size: 10px; }
@media (max-width: 680px) { .pacer-humanband { flex-direction: column; align-items: flex-start; gap: 1rem; }
  .pacer-humanband .art { width: 100%; max-width: 320px; } }

/* Section-break waveform -- the fingerprint motif reused as a faint rule */
.pacer-wavediv { width: 100%; margin: 1.1rem 0; line-height: 0; }
.pacer-wavediv svg { width: 100%; height: 12px; display: block; }
.pacer-wavediv path { fill: none; stroke: var(--border); stroke-width: 1.3; stroke-linecap: round;
  stroke-linejoin: round; vector-effect: non-scaling-stroke; }

.pacer-foot { color: var(--muted); font-size: 0.76rem; margin-top: 0.4rem;
  font-family: 'IBM Plex Mono', monospace; }

/* Opening loading splash (shown while the analysis runs on first open) */
.pacer-loading { text-align: center; padding: 3rem 1rem 1.4rem; }
.pacer-loading .ring { width: 44px; height: 44px; margin: 0 auto 1.2rem; border-radius: 50%;
  border: 3px solid var(--border); border-top-color: var(--accent); animation: pacer-spin 0.9s linear infinite; }
@keyframes pacer-spin { to { transform: rotate(360deg); } }
.pacer-loading .brand { font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-weight: 700; font-size: 2rem;
  letter-spacing: -0.02em; color: var(--text); }
.pacer-loading .brand .dot { color: var(--accent); }
.pacer-loading .rule { width: 56px; height: 3px; background: var(--accent); border-radius: 2px; margin: 0.9rem auto 1.1rem; }
.pacer-loading .tag { color: var(--muted); font-size: 1rem; max-width: 620px; margin: 0 auto 2.2rem; line-height: 1.55; }
.pacer-loading .cols { display: flex; gap: 2.2rem; max-width: 900px; margin: 0 auto; text-align: left; }
.pacer-loading .col { flex: 1; opacity: 0; animation: pacer-fade 0.5s ease forwards; }
.pacer-loading .col:nth-child(1) { animation-delay: 0.1s; }
.pacer-loading .col:nth-child(2) { animation-delay: 0.45s; }
.pacer-loading .col:nth-child(3) { animation-delay: 0.8s; }
@keyframes pacer-fade { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
.pacer-loading .col .n { font-family: 'IBM Plex Mono', monospace; font-size: 0.78rem; color: var(--accent-ink); margin-bottom: 0.35rem; }
.pacer-loading .col h4 { font-size: 1rem; margin: 0 0 0.4rem; color: var(--text); }
.pacer-loading .col p { color: var(--muted); font-size: 0.86rem; line-height: 1.5; margin: 0; }
@media (max-width: 680px) { .pacer-loading .cols { flex-direction: column; gap: 1.1rem; } }

/* First-open splash: the REAL worst-phase-load waveform from the committed run --
   the baseline surge piercing the fuse line, PACER calm beneath -- draws itself on
   via pure CSS/SVG (Streamlit strips JS, so this is deliberately script-free) over
   the first render, then fades out. The paths are the actual simulation output,
   baked static so the splash costs nothing at open time. Semantic trio: danger =
   surge, caution = fuse limit, ok = safe. z-index clears Streamlit's sidebar
   (999991). Shown once per session; reduced-motion users skip it entirely. */
.pacer-splash { position: fixed; inset: 0; z-index: 1000000; background: var(--bg);
  display: flex; align-items: center; justify-content: center;
  animation: pacer-splash-out 0.5s ease 2.25s forwards; }
@keyframes pacer-splash-out { to { opacity: 0; visibility: hidden; } }
.pacer-splash .inner { display: flex; flex-direction: column; align-items: center; gap: 1.0rem; width: min(560px, 86vw); }
.pacer-splash .wm { font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; font-weight: 700;
  font-size: 2.0rem; letter-spacing: -0.02em; color: var(--text); }
.pacer-splash .wm .dot { color: var(--accent); }
.pacer-splash .cap { font-family: 'IBM Plex Mono', monospace; font-size: 0.8rem; color: var(--muted); }
.pacer-splash svg.wave { width: 100%; height: auto; display: block; }
.pacer-splash .grid { stroke: var(--border); stroke-width: 1; }
.pacer-splash .fuse { stroke: var(--caution); stroke-width: 1.4; stroke-dasharray: 5 5; }
.pacer-splash .lbl { font-size: 11px; font-family: 'IBM Plex Mono', monospace; }
.pacer-splash .lbl.rat { fill: var(--muted); }
.pacer-splash .lbl.fus { fill: var(--caution); }
.pacer-splash .base, .pacer-splash .pac { fill: none; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round; }
.pacer-splash .base { stroke: var(--danger); stroke-dasharray: 794; stroke-dashoffset: 794; animation: pacer-draw 1.05s ease-out 0.35s forwards; }
.pacer-splash .pac  { stroke: var(--ok); stroke-dasharray: 664; stroke-dashoffset: 664; animation: pacer-draw 1.05s ease-out 1.1s forwards; }
@keyframes pacer-draw { to { stroke-dashoffset: 0; } }
.pacer-splash .fadein { opacity: 0; animation: pacer-fade2 0.4s ease 0.1s forwards; }
@keyframes pacer-fade2 { to { opacity: 1; } }
@media (prefers-reduced-motion: reduce) { .pacer-splash { display: none; } }

/* Skip + back-to-top */
.pacer-skip { position: absolute; left: -999px; top: 0; background: var(--accent); color: #fff; padding: 0.4rem 0.7rem; border-radius: 0 0 var(--radius-sm) 0; z-index: 2000; }
.pacer-skip:focus { left: 0; }
.pacer-top-link { font-size: 0.8rem; color: var(--muted); }
.pacer-top-link:hover { color: var(--accent-ink); }

@media print {
  [data-testid="stSidebar"], [data-baseweb="tab-list"], .stButton, .pacer-skip { display: none !important; }
  .stApp { background: #fff; color: #000; }
  .pacer-hero, .pacer-card, .pacer-stat { background: #fff !important; color: #000 !important; box-shadow: none !important; border: 1px solid #ccc !important; }
  .block-container { max-width: 100%; }
}

@media (max-width: 640px) {
  .pacer-hero { padding: 1.5rem 1.3rem; } .pacer-hero h1 { font-size: 1.6rem; }
  .block-container { padding-left: 16px; padding-right: 16px; }
}
"""


def theme_css(theme: str) -> str:
    """Return a full ``<style>`` block for the given theme."""
    p = palette(theme)
    root = f"""
:root {{
  --bg: {p['bg']}; --surface: {p['surface']}; --surface-2: {p['surface_2']};
  --panel: {p['panel']}; --panel-border: {p['panel_border']};
  --border: {p['border']}; --text: {p['text']}; --muted: {p['muted']};
  --accent: {p['accent']}; --accent-ink: {p['accent_ink']}; --cta-bg: {p['cta_bg']}; --cta-fg: {p['cta_fg']};
  --danger: {p['danger']}; --caution: {p['caution']}; --ok: {p['ok']};
  --accent-soft: {p['accent_soft']}; --danger-soft: {p['danger_soft']};
  --grid: {p['grid']}; --outage: {p['outage_band']};
  --shadow: {p['shadow']}; --shadow-hover: {p['shadow_hover']}; --shadow-sm: {p['shadow_sm']};
  --shadow-inset: {p['shadow_inset']}; --shadow-inset-sm: {p['shadow_inset_sm']};
  color-scheme: {'dark' if theme == 'dark' else 'light'};
}}
"""
    return f"<style>{_FONT_IMPORT}\n{root}\n{_RULES}</style>"
