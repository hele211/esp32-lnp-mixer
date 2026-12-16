#!/usr/bin/env python3
"""Acceptance checks for the exported parts. Reads only hardware/print and hardware/cad.

The expected numbers below are typed in here separately from the generator, so a wrong part fails here even
if the generator agrees with itself.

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
HOLES = [(14.75, 2.54), (14.75, 50.80), (66.04, 7.62), (66.04, 35.56)]   # right pair: Uno R3; USB-end pair: measured
FLAT_HOLE = 1                                  # index of the post next to the SCL/SDA header
NO_SLOT_HERE = (26.0, -34.0, ZTOP - 39.8)      # the box has no USB cable slot: the lid stays solid at this point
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
    printed = ('pump_body', 'electronics_box_esp32', 'pusher', 'chip_holder')
    expected = [PRINT / f'{n}.stl' for n in printed] + [CAD / f'{n}.step' for n in printed]
    expected += [CAD / n for n in ('motor_nema17.step', 'slide_module_standin.step', 'assembly.step')]
    missing = [str(p.relative_to(HW)) for p in expected if not p.exists()]
    check('all files exported', not missing, ', '.join(missing))
    if missing:
        return
    extra = sorted(p.name for p in PRINT.iterdir() if p.name not in {f'{n}.stl' for n in printed})
    check('print folder holds exactly the four printed parts', not extra, ', '.join(extra))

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
    check('no USB cable slot in the box (the board is flashed before it goes in)', inside(esp_box, NO_SLOT_HERE))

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
    push = mesh_ok(PRINT / 'pusher.stl')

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

    # ---- every printed part has a print file and a CAD file, and they agree ----
    for name in printed:
        cad_solids = read_step(CAD / f'{name}.step')
        stl_mesh = trimesh.load_mesh(PRINT / f'{name}.stl')
        one = len(cad_solids) == 1 and BRepCheck_Analyzer(cad_solids[0]).IsValid()
        same = one and abs(stl_mesh.volume - volume(cad_solids[0])) / volume(cad_solids[0]) < 0.005
        check(f'{name}: STL and STEP are the same shape', same,
              f'{len(cad_solids)} solids, STL {stl_mesh.volume:.0f} mm3' + (f', STEP {volume(cad_solids[0]):.0f} mm3' if one else ''))

    # ---- assembly file ----
    whole = read_step(CAD / 'assembly.step')
    check('assembly holds all 83 solids', len(whole) == 83, f'{len(whole)}')
    profiles = []
    for s in whole:
        bnd = Bnd_Box()
        BRepBndLib.AddOptimal_s(s, bnd, False, False)
        x0, y0, _, x1, y1, _ = bnd.Get()
        if abs(x1 - x0 - 316.8) < 0.5:
            profiles.append(round((y0 + y1) / 2))
    check('assembly has a slide at each arm', sorted(profiles) == [-28, 28], str(profiles))

    # ---- the six M3 screws that fix the slides to the pump body and the chip holder ----
    # Typed here from the printed parts' slots and from the bought slide's groove (measured on a CAD file of the slide).
    holder_cad = [moved(h, standing) for h in read_step(CAD / 'chip_holder.step')]
    for name, wall, x, mid in [('pump body arm', fixation, 55.0, 18.8), ('chip holder wall, near slot', holder_cad, 276.3, 18.35),
                               ('chip holder wall, far slot', holder_cad, 329.5, 18.35)]:
        for side in (-1, 1):
            y = 51.6 * side
            open_ok = not any(inside(w, (px, y, pz)) for w in wall for px, pz in [(x, mid), (x - 8.5, mid), (x + 8.5, mid)])
            shut_ok = all(any(inside(w, (px, y, pz)) for w in wall) for px, pz in
                          [(x, mid - 3.0), (x, mid + 3.0), (x - 10.6, mid), (x + 10.6, mid)])
            check(f'{name}, side {side:+d}: slot open, wall closed around it', open_ok and shut_ok)
    bridge = [any(inside(w, (302.9, 51.6 * side, 18.35)) for w in holder_cad) for side in (-1, 1)]
    check('chip holder: a solid bridge between its two slots, on both walls', all(bridge))

    in_slide = lambda point: any(inside(piece, point) for piece in slide)
    for z in (100.0, 40.0):                                # 40 is under the bearing seat: the groove stays open there too
        for side in (-1, 1):
            solid_at = [(side * 20.75, -27.3, z), (side * 20.75, -21.4, z), (side * 18.0, -20.0, z),
                        (side * 18.0, -28.6, z), (side * 16.0, -24.35, z)]
            empty_at = [(side * 20.75, -24.35, z), (side * 18.0, -24.35, z), (side * 18.0, -27.8, z),
                        (side * 18.0, -20.9, z), (side * 21.2, -24.35, z)]
            ok = all(in_slide(q) for q in solid_at) and not any(in_slide(q) for q in empty_at)
            check(f'slide T-slot at z {z:.0f}, side {side:+d}: 4.2 opening, 1.5 lip, 7.5 x 3.5 cavity', ok)

    def extent(solid):
        bnd = Bnd_Box()
        BRepBndLib.AddOptimal_s(solid, bnd, False, False)
        return bnd.Get()                                   # x0, y0, z0, x1, y1, z1

    def find(size):
        return [piece for piece in whole if all(abs((hi - lo) - want) < 0.02 for lo, hi, want in
                zip(extent(piece)[:3], extent(piece)[3:], size))]

    screws, washers, nuts = find((5.5, 10.1, 5.5)), find((7.0, 0.5, 7.0)), find((6.351, 2.4, 5.5))
    check('six M3 x 8 screws, six washers, six nuts', (len(screws), len(washers), len(nuts)) == (6, 6, 6),
          f'{len(screws)} / {len(washers)} / {len(nuts)}')

    def where(piece):
        x0, y0, z0, x1, y1, z1 = extent(piece)
        return round((x0 + x1) / 2, 1), 1 if y0 + y1 > 0 else -1, (z0 + z1) / 2

    fixes = {key: [piece for piece in group if where(piece)[:2] == key]
             for group in [screws] for key in sorted({where(q)[:2] for q in group})}
    wanted = [(55.0, -1), (55.0, 1), (276.3, -1), (276.3, 1), (329.5, -1), (329.5, 1)]
    check('one fix on each arm, two on each chip holder wall, at the slot centres', sorted(fixes) == wanted, str(sorted(fixes)))
    heights = [abs(where(q)[2] - 18.6) for q in screws + washers + nuts]
    check('every fix at height 18.6', max(heights) < 0.01, f'worst {max(heights):.3f}')

    GROOVE_FLOOR, LIP_INSIDE = 44.5, 48.0                  # |Y| of the groove's bottom and of the lip's inner face
    slot_gap, resting, seated, engaged, to_floor, strays = [], [], [], [], [], []
    for key in wanted:
        wall = fixation if key[0] < 100 else holder_cad
        mine = lambda group: [q for q in group if where(q)[:2] == key][0]
        screw, washer, nut = mine(screws), mine(washers), mine(nuts)
        slot_gap.append(distance([screw], wall))
        resting.append(distance([washer], wall) + overlap([washer], wall))
        seated.append(distance([nut], slides) + overlap([nut], slides))
        tip = extent(screw)[1] if key[1] > 0 else -extent(screw)[4]          # |Y| of the screw's inner end
        engaged.append(LIP_INSIDE - tip)
        to_floor.append(tip - GROOVE_FLOOR)
        strays.append(overlap([screw, washer, nut], wall + slides) + overlap([nut], [screw]) + overlap([washer], [screw]))
    check('screws clear the slots and the groove opening by 0.2', min(slot_gap) >= 0.2, f'least {min(slot_gap):.3f}')
    check('each washer rests on the wall it clamps', max(resting) < 0.01, f'worst {max(resting):.4f}')
    check('each nut sits in the groove against the lip', max(seated) < 0.01, f'worst {max(seated):.4f}')
    check('screws go through the nut (2 mm of thread) and stop 0.5 short of the groove floor',
          min(engaged) >= 2.0 and min(to_floor) >= 0.5, f'thread in nut {min(engaged):.2f}, gap to floor {min(to_floor):.2f}')
    check('screws, washers and nuts cut into nothing', sum(strays) < 0.001, f'{sum(strays):.4f} mm3')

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
