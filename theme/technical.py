"""Hand-built, theme-aware technical drawings (SVG) with live values.

An IEC-style single-line diagram of the modelled network and a three-phase +
neutral phasor diagram. Both use CSS ``var(--...)`` colours so they flip with the
app theme, and both are labelled with numbers from the current run -- technical
drawings, not slide art.
"""

from __future__ import annotations

import math

_FS = "font-family:'IBM Plex Sans',sans-serif"
_FM = "font-family:'IBM Plex Mono',monospace"


def single_line_svg(nameplate_kva, fuse_a, phase_load_pu, phase_blown, rated_phase_a, *,
                    i_neutral_a=0.0, vuf_pct=0.0, v_ln=240.0, v_rep=None, pf=0.90,
                    loading_pu=None, homes_per_phase=None, instant_label=None) -> str:
    """ETAP-style live four-wire load-flow single-line: 11 kV grid -> Dyn11
    transformer -> LV busbar -> three fused phase feeders + earthed neutral,
    labelled with the per-phase current (A) and loading, neutral current and NEMA
    VUF this run produced. A technical drawing from real numbers, not slide art."""
    v_ll = v_ln * 1.7320508  # line-to-line from the modelled L-N voltage
    gx, nx = 370, 600  # transformer/grid centre-line, and the neutral conductor
    xs = [185, 330, 475]
    phases = "ABC"
    acc, mut, txt = "var(--accent)", "var(--muted)", "var(--text)"
    dng, ok, sur = "var(--danger)", "var(--ok)", "var(--surface)"
    b = ['<svg viewBox="0 0 760 450" xmlns="http://www.w3.org/2000/svg" width="100%">']

    # header: which instant, and the one-line load-flow state
    hdr = f"Four-wire load flow &#183; {instant_label}" if instant_label else "Four-wire load flow"
    b.append(f'<text x="20" y="24" style="{_FS};font-size:13px;fill:{txt};font-weight:600">{hdr}</text>')
    sub = []
    if loading_pu is not None:
        sub.append(f"transformer {loading_pu * 100:.0f}% of rating")
    sub += [f"NEMA VUF {vuf_pct:.1f}%", f"PF {pf:.2f} lag"]
    if v_rep is not None:
        sub.append(f"{v_rep:.0f} V L-N")
    b.append(f'<text x="20" y="43" style="{_FM};font-size:11px;fill:{mut}">{"   &#183;   ".join(sub)}</text>')

    # 11 kV grid source
    b.append(f'<circle cx="{gx}" cy="78" r="16" style="fill:none;stroke:{mut};stroke-width:2"/>')
    b.append(f'<path d="M{gx-7} 78 q3.5 -7 7 0 q3.5 7 7 0" style="fill:none;stroke:{mut};stroke-width:2"/>')
    b.append(f'<text x="{gx+24}" y="82" style="{_FS};font-size:12px;fill:{mut}">11 kV grid (upstream source)</text>')
    b.append(f'<line x1="{gx}" y1="94" x2="{gx}" y2="116" style="stroke:{txt};stroke-width:2"/>')

    # Dyn11 transformer: delta primary over wye secondary
    b.append(f'<circle cx="{gx}" cy="133" r="17" style="fill:none;stroke:{acc};stroke-width:2.2"/>')
    b.append(f'<circle cx="{gx}" cy="154" r="17" style="fill:none;stroke:{acc};stroke-width:2.2"/>')
    b.append(f'<path d="M{gx-6} 137 L{gx+6} 137 L{gx} 127 Z" style="fill:none;stroke:{acc};stroke-width:1.4"/>')
    b.append(f'<path d="M{gx} 148 L{gx} 154 M{gx} 154 L{gx-5} 160 M{gx} 154 L{gx+5} 160" '
             f'style="fill:none;stroke:{acc};stroke-width:1.4"/>')
    b.append(f'<text x="{gx+26}" y="138" style="{_FM};font-size:12px;fill:{txt}">{nameplate_kva:.0f} kVA &#183; Dyn11</text>')
    b.append(f'<text x="{gx+26}" y="155" style="{_FS};font-size:11px;fill:{mut}">11 kV / {v_ll:.0f} V &#183; {v_ln:.0f} V L-N</text>')
    b.append(f'<line x1="{gx}" y1="171" x2="{gx}" y2="212" style="stroke:{txt};stroke-width:2"/>')
    # earthed star point (TN) to the left
    ex = gx - 44
    b.append(f'<line x1="{gx-17}" y1="154" x2="{ex}" y2="154" style="stroke:{mut};stroke-width:1.4"/>')
    b.append(f'<line x1="{ex}" y1="154" x2="{ex}" y2="163" style="stroke:{mut};stroke-width:1.4"/>')
    for k, w in ((0, 12), (3, 8), (6, 4)):
        b.append(f'<line x1="{ex-w/2}" y1="{163+k}" x2="{ex+w/2}" y2="{163+k}" style="stroke:{mut};stroke-width:1.6"/>')
    b.append(f'<text x="{ex-14}" y="188" style="{_FS};font-size:10px;fill:{mut}">earthed star</text>')

    # LV busbar + neutral conductor (the 4th wire)
    b.append(f'<line x1="140" y1="212" x2="{nx}" y2="212" style="stroke:{txt};stroke-width:4"/>')
    b.append(f'<text x="140" y="205" style="{_FM};font-size:11px;fill:{mut}">LV busbar {v_ll:.0f} V</text>')
    b.append(f'<line x1="{nx}" y1="212" x2="{nx}" y2="372" style="stroke:{mut};stroke-width:2;stroke-dasharray:5 3"/>')
    b.append(f'<text x="{nx+8}" y="292" style="{_FM};font-size:12px;fill:{txt}">N</text>')
    b.append(f'<text x="{nx+8}" y="309" style="{_FM};font-size:11px;fill:{acc}">I&#8345; {i_neutral_a:.0f} A</text>')
    for k, w in ((0, 12), (3, 8), (6, 4)):
        b.append(f'<line x1="{nx-w/2}" y1="{372+k}" x2="{nx+w/2}" y2="{372+k}" style="stroke:{mut};stroke-width:1.6"/>')

    # three fused phase feeders
    for i, x in enumerate(xs):
        blown = bool(phase_blown[i]) if phase_blown is not None else False
        col = dng if blown else ok
        pu = float(phase_load_pu[i]) if phase_load_pu is not None else 0.0
        amps = pu * rated_phase_a
        b.append(f'<line x1="{x}" y1="212" x2="{x}" y2="244" style="stroke:{txt};stroke-width:2"/>')
        b.append(f'<rect x="{x-11}" y="244" width="22" height="34" rx="2" style="fill:{sur};stroke:{col};stroke-width:2"/>')
        b.append(f'<text x="{x+17}" y="266" style="{_FM};font-size:11px;fill:{col}">{fuse_a:.0f} A fuse</text>')
        b.append(f'<line x1="{x}" y1="278" x2="{x}" y2="360" style="stroke:{col};stroke-width:2"/>')
        b.append(f'<text x="{x}" y="301" text-anchor="middle" style="{_FM};font-size:14px;fill:{col};font-weight:600">&#966;{phases[i]}</text>')
        b.append(f'<text x="{x}" y="320" text-anchor="middle" style="{_FM};font-size:12px;fill:{col}">{amps:.0f} A</text>')
        b.append(f'<text x="{x}" y="337" text-anchor="middle" style="{_FM};font-size:11px;fill:{mut}">{pu:.2f}&#215; rated</text>')
        b.append(f'<path d="M{x-12} 360 L{x+12} 360 L{x} 382 Z" style="fill:none;stroke:{txt};stroke-width:2"/>')
        hp = f"{int(homes_per_phase[i])} homes" if homes_per_phase is not None else "homes"
        b.append(f'<text x="{x}" y="400" text-anchor="middle" style="{_FS};font-size:11px;fill:{mut}">{hp}</text>')
        b.append(f'<text x="{x}" y="416" text-anchor="middle" style="{_FM};font-size:11px;fill:{col}">'
                 f'{"FUSE BLOWN" if blown else "intact"}</text>')
    b.append("</svg>")
    return "".join(b)


def transformer_stepdown_svg(v_ln=240.0) -> str:
    """Educational connection diagram: the 11 kV three-wire delta primary and the
    four-wire 415/240 V earthed-star secondary of the Dyn11 distribution
    transformer every run sits on. A schematic of the topology, no run data."""
    v_ll = v_ln * 1.7320508
    acc, mut, txt = "var(--accent)", "var(--muted)", "var(--text)"
    ph = ["var(--cat1)", "var(--cat3)", "var(--muted)"]  # L1, L2, L3
    b = ['<svg viewBox="0 0 720 330" xmlns="http://www.w3.org/2000/svg" width="100%">']
    b.append(f'<text x="20" y="26" style="{_FS};font-size:13px;fill:{txt};font-weight:600">'
             f'How the feeder is fed &#183; 11 kV delta &#8594; {v_ll:.0f}/{v_ln:.0f} V earthed star (Dyn11)</text>')

    # primary: delta (3-wire, no neutral)
    dvx, dvy = 150, 185
    vT, vBL, vBR = (dvx, dvy - 60), (dvx - 52, dvy + 30), (dvx + 52, dvy + 30)
    b.append(f'<path d="M{vT[0]} {vT[1]} L{vBL[0]} {vBL[1]} L{vBR[0]} {vBR[1]} Z" '
             f'style="fill:none;stroke:{acc};stroke-width:2.6"/>')
    for (vx, vy), lab, col, dx, dy, anc in [
            (vT, "L1", ph[0], 0, -10, "middle"), (vBL, "L2", ph[1], -12, 5, "end"), (vBR, "L3", ph[2], 12, 5, "start")]:
        b.append(f'<circle cx="{vx}" cy="{vy}" r="3.5" style="fill:{col}"/>')
        b.append(f'<text x="{vx+dx}" y="{vy+dy}" text-anchor="{anc}" style="{_FM};font-size:11px;fill:{col}">{lab}</text>')
    b.append(f'<text x="{dvx}" y="{dvy+70}" text-anchor="middle" style="{_FS};font-size:11px;fill:{mut}">11 kV primary &#183; delta (&#916;)</text>')
    b.append(f'<text x="{dvx}" y="{dvy+86}" text-anchor="middle" style="{_FM};font-size:10px;fill:{mut}">3-wire, no neutral</text>')

    # core coupling + step-down arrow
    cxm = 360
    b.append(f'<line x1="{cxm-6}" y1="150" x2="{cxm-6}" y2="220" style="stroke:{mut};stroke-width:1.6"/>')
    b.append(f'<line x1="{cxm+6}" y1="150" x2="{cxm+6}" y2="220" style="stroke:{mut};stroke-width:1.6"/>')
    b.append(f'<line x1="248" y1="185" x2="{cxm-18}" y2="185" style="stroke:{mut};stroke-width:1.4"/>')
    b.append(f'<line x1="{cxm+18}" y1="185" x2="474" y2="185" style="stroke:{mut};stroke-width:1.4"/>')
    b.append(f'<path d="M468 181 l8 4 l-8 4" style="fill:none;stroke:{mut};stroke-width:1.4"/>')
    b.append(f'<text x="{cxm}" y="140" text-anchor="middle" style="{_FM};font-size:11px;fill:{txt}">Dyn11</text>')
    b.append(f'<text x="{cxm}" y="245" text-anchor="middle" style="{_FM};font-size:10px;fill:{mut}">11 kV : {v_ll:.0f} V</text>')

    # secondary: earthed star (4-wire)
    wx, wy = 560, 185
    for (ax, ay), lab, col, dx, dy, anc in [
            ((wx, wy - 60), "L1", ph[0], 0, -10, "middle"),
            ((wx - 52, wy + 30), "L2", ph[1], -12, 5, "end"),
            ((wx + 52, wy + 30), "L3", ph[2], 12, 5, "start")]:
        b.append(f'<line x1="{wx}" y1="{wy}" x2="{ax}" y2="{ay}" style="stroke:{col};stroke-width:2.6"/>')
        b.append(f'<circle cx="{ax}" cy="{ay}" r="3.5" style="fill:{col}"/>')
        b.append(f'<text x="{ax+dx}" y="{ay+dy}" text-anchor="{anc}" style="{_FM};font-size:11px;fill:{col}">{lab}</text>')
    b.append(f'<circle cx="{wx}" cy="{wy}" r="4" style="fill:{txt}"/>')
    b.append(f'<line x1="{wx}" y1="{wy}" x2="{wx+70}" y2="{wy}" style="stroke:{txt};stroke-width:2"/>')
    b.append(f'<text x="{wx+74}" y="{wy-6}" style="{_FM};font-size:11px;fill:{txt}">N</text>')
    b.append(f'<line x1="{wx}" y1="{wy}" x2="{wx}" y2="{wy+30}" style="stroke:{mut};stroke-width:1.6"/>')
    for k, w in ((0, 13), (4, 8), (8, 4)):
        b.append(f'<line x1="{wx-w/2}" y1="{wy+30+k}" x2="{wx+w/2}" y2="{wy+30+k}" style="stroke:{mut};stroke-width:1.6"/>')
    b.append(f'<text x="{wx}" y="{wy+70}" text-anchor="middle" style="{_FS};font-size:11px;fill:{mut}">{v_ll:.0f} V L-L / {v_ln:.0f} V L-N &#183; star (Y)</text>')
    b.append(f'<text x="{wx}" y="{wy+86}" text-anchor="middle" style="{_FM};font-size:10px;fill:{mut}">4-wire + earthed neutral (TN-S)</text>')
    b.append("</svg>")
    return "".join(b)


def phasor_svg(phase_mag, theme_unused=None, title="Three-phase + neutral") -> str:
    """Three current phasors at 0/-120/+120 scaled by per-phase load, and the
    neutral phasor = their vector sum. A balanced set sums to ~0; imbalance grows it."""
    cx, cy, scale = 150.0, 150.0, 95.0
    mags = [max(float(m), 1e-6) for m in phase_mag]
    norm = max(mags)
    acc, mut, txt, dng = "var(--accent)", "var(--muted)", "var(--text)", "var(--danger)"
    cols = ["var(--cat1)", "var(--cat2)", "var(--cat3)"]
    labs = "ABC"
    angles = [90.0, -30.0, 210.0]  # A up, then -120, +120
    b = [f'<svg viewBox="0 0 300 300" xmlns="http://www.w3.org/2000/svg" width="100%">']
    b.append(f'<circle cx="{cx}" cy="{cy}" r="{scale}" style="fill:none;stroke:var(--border);stroke-width:1"/>')
    nx = ny = 0.0
    for m, ang, col, lab in zip(mags, angles, cols, labs):
        r = scale * m / norm
        ex = cx + r * math.cos(math.radians(ang))
        ey = cy - r * math.sin(math.radians(ang))
        nx += r * math.cos(math.radians(ang))
        ny += r * math.sin(math.radians(ang))
        b.append(f'<line x1="{cx}" y1="{cy}" x2="{ex:.1f}" y2="{ey:.1f}" style="stroke:{col};stroke-width:2.4"/>')
        b.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="3" style="fill:{col}"/>')
        b.append(f'<text x="{ex:.1f}" y="{ey-6:.1f}" text-anchor="middle" style="{_FM};font-size:11px;fill:{col}">{lab}</text>')
    # neutral = vector sum
    nex, ney = cx + nx, cy - ny
    nmag = math.hypot(nx, ny)
    b.append(f'<line x1="{cx}" y1="{cy}" x2="{nex:.1f}" y2="{ney:.1f}" style="stroke:{dng};stroke-width:2.6;stroke-dasharray:4 3"/>')
    b.append(f'<circle cx="{cx}" cy="{cy}" r="3" style="fill:{txt}"/>')
    b.append(f'<text x="{cx}" y="22" text-anchor="middle" style="{_FS};font-size:12px;fill:{mut}">{title}</text>')
    b.append(f'<text x="{cx}" y="290" text-anchor="middle" style="{_FM};font-size:11px;fill:{dng}">'
             f'neutral |I_n| &#8776; {nmag/scale*norm:.2f} (rel)</text>')
    b.append("</svg>")
    return "".join(b)
