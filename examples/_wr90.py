"""WR-90 waveguide model used by the golden regression example.

Background is vacuum, so the guide needs no volume: only the walls (boundary
conditions) and the two ports. No solid is created at all — an overlapping or
redundant solid makes CST raise an intersecting-solids dialog, which in
hidden-automation mode blocks forever instead of failing.

:func:`build` produces an empty guide: a through-line check (|S21| = 0 dB,
|S11| at the numerical floor). Nothing reflects, so it is a *link* check, not a
resonance benchmark.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

A = 22.86      # WR-90 broad wall, mm
B = 10.16      # WR-90 narrow wall, mm
FMIN, FMAX = 8.2, 12.4   # GHz, WR-90 X-band (TE10 cutoff 6.56 GHz)
GUIDE_LENGTH = 40.0      # mm, along z
TREE_S11 = r"1D Results\S-Parameters\S1,1"
TREE_S21 = r"1D Results\S-Parameters\S2,1"


def shell(runner, length_mm=GUIDE_LENGTH) -> None:
    """Walls, band and the two ports. Deliberately no solid."""
    r = runner
    r.set_background_vacuum(zmax=10.0)
    r.set_boundary(xmin="electric", xmax="electric",
                   ymin="electric", ymax="electric",
                   zmin="electric", zmax="open")
    r.set_frequency_range(FMIN, FMAX)
    r.add_waveguide_port(1, (-A / 2, -B / 2, 0.0), (A / 2, B / 2, 0.0),
                         orientation="zmin", modes=1)
    r.add_waveguide_port(2, (-A / 2, -B / 2, float(length_mm)),
                         (A / 2, B / 2, float(length_mm)),
                         orientation="zmax", modes=1)


def build(runner, length_mm=GUIDE_LENGTH, fmax_ghz=FMAX):
    """Empty two-port guide (through-line)."""
    shell(runner, length_mm)
    runner.set_frequency_range(FMIN, fmax_ghz)
    runner.rebuild()
    return runner
