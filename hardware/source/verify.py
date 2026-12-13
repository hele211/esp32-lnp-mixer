#!/usr/bin/env python3
"""Acceptance checks for the exported parts. Reads only hardware/print and hardware/cad.

The expected numbers below come from docs/superpowers/specs/2026-12-13-esp32-box-design.md, not from the
generator, so a wrong part fails here even if the generator agrees with itself.

    python3 hardware/source/verify.py
"""
import sys
from pathlib import Path

import numpy as np
import trimesh
from OCP.Bnd import Bnd_Box
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_IN, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf

HW = Path(__file__).resolve().parents[1]
PRINT, CAD = HW / 'print', HW / 'cad'

# ---- spec values (mm, Fixation frame) ----
SEAT, LID_IN, FAR_WALL = 150.385, 23.05, -26.25
POST_LEN = 8.0
BACK = LID_IN - POST_LEN                       # board underside
Y0, ZTOP = -16.28, 137.4                       # USB end, power-side edge
BOARD_U, BOARD_V, STACK = 68.58, 53.34, 32.5
HOLES = [(13.97, 2.54), (15.24, 50.80), (66.04, 7.62), (66.04, 35.56)]
FLAT_HOLE = 1                                  # index of the post next to the SCL/SDA header
USB_Y, USB_Z = -34.0, ZTOP - 39.8
POWER_XY, SWITCH_XY = (-17.55, -46.81), (13.05, -43.81)
X_MF, YC, Z_AXIS = 15.5, (28.0, -28.0), 43.3   # slide module placement
TAIL_MATRIX = [[-1, 0, 0, 301.3], [0, -1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
TABLE_TOP, TABLE_LEFT_HOME, TRAVEL = 58.3, 240.5, (82.3, 279.3)
FLOOR = -3.2                                   # underside of the pump body's floor plate

failures = []


def check(name, ok, detail=''):
    print(f"{'PASS' if ok else 'FAIL'}  {name}{('  -  ' + detail) if detail else ''}")
    if not ok:
        failures.append(name)


def solids(shape):
    out, ex = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        out.append(TopoDS.Solid_s(ex.Current()))
        ex.Next()
    return out


def read_step(path):
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise RuntimeError(f'cannot read {path}')
    reader.TransferRoots()
    return solids(reader.OneShape())


def volume(shape):
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return props.Mass()


def overlap(a_list, b_list):
    return sum(abs(volume(BRepAlgoAPI_Common(a, b).Shape())) for a in a_list for b in b_list)


def distance(a_list, b_list):
    best = float('inf')
    for a in a_list:
        for b in b_list:
            d = BRepExtrema_DistShapeShape(a, b)
            d.Perform()
            best = min(best, d.Value())
    return best


def moved(shape, m):
    t = gp_Trsf()
    t.SetValues(*[float(v) for row in m[:3] for v in row])
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def box(x0, x1, y0, y1, z0, z1):
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()


def cylinder_z(x, y, z0, z1, r):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z0), gp_Dir(0, 0, 1)), r, z1 - z0).Shape()


def inside(solid, p):
    c = BRepClass3d_SolidClassifier(solid, gp_Pnt(*p), 1e-6)
    return c.State() == TopAbs_IN


def mesh_ok(path, bodies=1):
    mesh = trimesh.load_mesh(path)
    good = mesh.is_watertight and mesh.is_winding_consistent and mesh.body_count == bodies
    check(f'{path.name}: closed mesh, {bodies} body', good,
          f'watertight={mesh.is_watertight} bodies={mesh.body_count}')
    return mesh


def main():
    expected = [PRINT / n for n in ('electronics_box_esp32.stl', 'pump_body.stl', 'chip_holder.stl',
                                    'pusher_print_two.stl', 'test_board_holes.stl', 'test_screw_pilot.stl',
                                    'test_slide_fit.stl')]
    expected += [CAD / n for n in ('electronics_box_esp32.step', 'pump_body.step', 'motor_nema17.step',
                                   'slide_module_standin.step', 'assembly.step')]
    missing = [str(p.relative_to(HW)) for p in expected if not p.exists()]
    check('all files exported', not missing, ', '.join(missing))
    if missing:
        return

    # ---- electronics box ----
    box_solids = read_step(CAD / 'electronics_box_esp32.step')
    check('box is one valid solid', len(box_solids) == 1 and BRepCheck_Analyzer(box_solids[0]).IsValid(),
          f'{len(box_solids)} solids')
    esp_box = box_solids[0]
    mesh = mesh_ok(PRINT / 'electronics_box_esp32.stl')
    check('box STL matches the STEP volume', abs(mesh.volume - volume(esp_box)) / volume(esp_box) < 0.005,
          f'STL {mesh.volume:.0f}, STEP {volume(esp_box):.0f} mm3')
    low = mesh.triangles[np.all(mesh.triangles[:, :, 2] < mesh.bounds[0][2] + 0.01, axis=1)]
    lid = trimesh.triangles.area(low).sum()
    check('box print file lies lid-down', lid > 5000, f'face on the bed {lid:.0f} mm2')

    fixation = read_step(CAD / 'pump_body.step')
    v = overlap([esp_box], fixation)
    check('box does not cut into the pump body', v < 0.01, f'{v:.3f} mm3')
    sleeve = solids(BRepAlgoAPI_Common(esp_box, box(-100, 100, -100, 100, 0, SEAT - 0.4)).Shape())
    d = distance(sleeve, fixation)
    check('sleeve clearance at least 0.25', d >= 0.25, f'{d:.3f}')
    slid = [moved(esp_box, [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, dz]]) for dz in (10, 30, 60, 90)]
    v = overlap(slid, fixation)
    check('box slides in from above', v < 0.01, f'{v:.3f} mm3')

    motor = read_step(CAD / 'motor_nema17.step')
    slide = read_step(CAD / 'slide_module_standin.step')
    place = lambda yc: [[0, 0, 1, X_MF], [1, 0, 0, yc], [0, 1, 0, Z_AXIS]]
    motors = [moved(s, place(yc)) for yc in YC for s in motor]
    slides = [moved(s, place(yc)) for yc in YC for s in slide]
    v = overlap([esp_box], motors + slides)
    d = distance([esp_box], motors + slides)
    check('box clears motors and slides by 1.0', v < 0.01 and d >= 1.0, f'overlap {v:.3f}, gap {d:.3f}')

    # posts: where the board holes are, with a blind pilot
    for i, (u, w) in enumerate(HOLES):
        y, z = Y0 + u, ZTOP - w
        name = f'post {i + 1} at u={u}, v={w}'
        ring = inside(esp_box, (19.0, y - 2.4, z))
        pilot = not inside(esp_box, (17.0, y, z))
        base = inside(esp_box, (22.8, y, z))
        tip = inside(esp_box, (BACK + 0.2, y - 2.4, z)) and not inside(esp_box, (BACK - 0.25, y - 2.4, z))
        side = inside(esp_box, (19.0, y + 3.0, z))
        side_ok = (not side) if i == FLAT_HOLE else side
        check(name, ring and pilot and base and tip and side_ok,
              f'ring={ring} pilot={pilot} blind={base} length={tip} flat_side_ok={side_ok}')

    board = box(BACK - STACK, BACK, Y0, Y0 + BOARD_U, ZTOP - BOARD_V, ZTOP)
    v = overlap([board], [esp_box])
    check('board stack fits inside the box', v < 0.05, f'{v:.3f} mm3')
    back_wall = solids(BRepAlgoAPI_Common(fixation[0], box(-100, FAR_WALL, -100, 100, -5, 200)).Shape())
    d = distance([board], back_wall)
    check('stack keeps 8 mm to the back wall', d >= 8.0, f'{d:.3f}')

    for name, gauge in [
        ('12 V jack hole takes 7.8', cylinder_z(*POWER_XY, SEAT - 0.5, SEAT + 4, 3.9)),
        ('switch hole takes 12.3', cylinder_z(*SWITCH_XY, SEAT - 0.5, SEAT + 4, 6.15)),
        ('USB slot is open', box(22.0, 30.0, USB_Y - 7.8, USB_Y + 7.8, USB_Z - 4.8, USB_Z + 4.8)),
        ('lid vents are open', None),
        ('top vents are open', None),
    ]:
        if name == 'lid vents are open':
            v = sum(overlap([box(22.0, 30.0, 0, 34, z - 1.0, z + 1.0)], [esp_box]) for z in (75, 80, 141, 146))
        elif name == 'top vents are open':
            v = sum(overlap([box(-9, 9, y - 1.0, y + 1.0, SEAT - 0.5, SEAT + 4)], [esp_box]) for y in range(6, 37, 6))
        else:
            v = overlap([gauge], [esp_box])
        check(name, v < 0.001, f'{v:.3f} mm3 in the way')
    check('lid is solid behind the board', inside(esp_box, (24.5, 0.0, 110.0)))
    plug = box(11.95 - 4, 11.95 + 4, Y0 - 18, Y0 - 0.01, USB_Z - 5.5, USB_Z + 5.5)
    v = overlap([plug], [esp_box] + fixation)
    check('straight micro-USB plug fits', v < 0.001, f'{v:.3f} mm3')

    # ---- slides, holder, pushers ----
    v = overlap(slides, fixation)
    check('slide stand-ins do not cut into the pump body', v < 0.01, f'{v:.3f} mm3')
    ahead = []
    for s in slides:
        ahead += solids(BRepAlgoAPI_Common(s, box(30, 400, -80, 80, -5, 160)).Shape())
    d = distance(ahead, fixation)
    check('slides clear the arms by 0.4', d >= 0.4, f'{d:.3f}')
    mesh_ok(PRINT / 'pump_body.stl')
    off = [f'{p.name} at z {trimesh.load_mesh(p).bounds[0][2]:.2f}' for p in sorted(PRINT.glob('*.stl'))
           if abs(trimesh.load_mesh(p).bounds[0][2]) > 0.01]
    check('every print file sits on the bed', not off, ', '.join(off))
    holder = mesh_ok(PRINT / 'chip_holder.stl')
    push = mesh_ok(PRINT / 'pusher_print_two.stl')

    def tri_solid(mesh_obj, m):
        mesh_obj = mesh_obj.copy()
        mesh_obj.apply_transform(np.array(m, float))
        return mesh_obj

    standing = [row[:] for row in TAIL_MATRIX]
    standing[2][3] = FLOOR                                 # it stands on the same floor as the pump body
    placed_holder = tri_solid(holder, standing)
    for left in TRAVEL:
        for yc in YC:
            cx = TABLE_LEFT_HOME + 30 + (left - TABLE_LEFT_HOME)
            placed = tri_solid(push, [[-1, 0, 0, cx + 5], [0, -1, 0, yc], [0, 0, 1, TABLE_TOP], [0, 0, 0, 1]])
            hit = trimesh.boolean.intersection([placed, placed_holder], engine='manifold')
            vol = 0.0 if hit.is_empty else abs(hit.volume)
            check(f'pusher at X {left} (y {yc:+.0f}) clears the chip holder', vol < 0.5, f'{vol:.3f} mm3')

    # ---- test prints ----
    plate = trimesh.load_mesh(PRINT / 'test_board_holes.stl')
    for i, (u, w) in enumerate(HOLES):
        r = np.hypot(plate.vertices[:, 0] - u, plate.vertices[:, 1] - w)
        check(f'hole plate has hole {i + 1} in place', bool(np.sum(np.abs(r - 1.6) < 0.03) > 16) and r.min() > 1.5)
    mesh_ok(PRINT / 'test_board_holes.stl')
    mesh_ok(PRINT / 'test_screw_pilot.stl')
    mesh_ok(PRINT / 'test_slide_fit.stl', bodies=4)

    # ---- assembly file ----
    whole = read_step(CAD / 'assembly.step')
    check('assembly holds all 65 solids', len(whole) == 65, f'{len(whole)}')
    profiles = []
    for s in whole:
        bnd = Bnd_Box()
        BRepBndLib.AddOptimal_s(s, bnd, False, False)
        x0, y0, _, x1, y1, _ = bnd.Get()
        if abs(x1 - x0 - 316.8) < 0.5:
            profiles.append(round((y0 + y1) / 2))
    check('assembly has a slide at each arm', sorted(profiles) == [-28, 28], str(profiles))

    # ---- nothing that must not be published ----
    bad = []
    for path in HW.rglob('*'):
        if not path.is_file() or '__pycache__' in path.parts or path.name == 'verify.py':
            continue
        data = path.read_bytes()
        if path.suffix == '.stl':
            data = data[:80]
        for mark in (b'SolidWorks', 'SGX支撑'.encode(), b'SGX\\X', b'/Users/'):
            if mark in data:
                bad.append(f'{path.relative_to(HW)}: {mark!r}')
    check('no seller files or personal paths', not bad, '; '.join(bad[:5]))


main()
print(f"\n{'ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED'}")
sys.exit(1 if failures else 0)
