"""WR-90 waveguide model used by the golden regression example and by the iris study.

Background is vacuum, so the through-line case needs no volume: only the walls
(boundary conditions) and the two ports. No solid is created at all — an
overlapping or redundant solid makes CST raise an intersecting-solids dialog,
which in hidden-automation mode blocks forever instead of failing.

:func:`build` produces an empty guide: a through-line check (|S21| = 0 dB,
|S11| at the numerical floor). :func:`build_iris` adds a two-plate inductive
iris, whose slot width is the parameter swept by the study example.

Why the study sweeps *slot width* and not the iris's z position: on a matched
line the **magnitude** of |S11| from a single discontinuity does not depend on
where it sits along the line — only the phase does. Sweeping z therefore returns
the same |S11| curve by construction, and that invariance says nothing about
whether the geometry reached the solver.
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

IRIS_Z = 16.0          # mm, iris position
IRIS_THICKNESS = 1.0   # mm
SLOT_DEFAULT = 7.0     # mm
PARAM_SLOT = "slot_w"  # mm, project parameter swept by 02_study.py  (not "slot": reserved VBA name)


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


def build_iris(runner, slot_mm=SLOT_DEFAULT, z_mm=IRIS_Z, length_mm=GUIDE_LENGTH):
    """Through-line plus a two-plate inductive iris whose width is the project
    parameter ``slot`` (built once; the study only calls ``set_parameter``)."""
    shell(runner, length_mm)
    runner.set_parameter(PARAM_SLOT, float(slot_mm))
    y0, y1 = -B / 2, B / 2
    runner.add_brick("iris_left", (-A / 2, y0, z_mm),
                     (f"-{PARAM_SLOT}/2", y1, z_mm + IRIS_THICKNESS), material="PEC")
    runner.add_brick("iris_right", (f"{PARAM_SLOT}/2", y0, z_mm),
                     (A / 2, y1, z_mm + IRIS_THICKNESS), material="PEC")
    runner.rebuild()
    return runner
