"""Every part of the ESP32 pump, generated from the numbers below (mm).

Fixation frame: origin at the centre of the pump body's inner front face, +X toward the arms,
+Y across, +Z up out of the open back. Edit the numbers, then run build.py and verify.py.
"""
from pathlib import Path

import numpy as np
import trimesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone

import cadlib as cad

INPUTS = Path(__file__).resolve().parent / 'inputs'

# ---- electronics box ----
SEAT = 150.38517                     # exact top face of the pump body; the box flange rests on it
LID_IN = 23.05                       # inner face of the box's +X wall, where the board posts grow
SLEEVE_CLEARANCE = 0.3               # per side inside the pump body (PLA; see test_slide_fit)
POWER_XY, POWER_D = (-17.55, -46.81), 8.0     # panel DC jack, in the top flange
SWITCH_XY, SWITCH_D = (13.05, -43.81), 12.5   # panel switch
POST_LEN, POST_R = 8.0, 3.5
PILOT_R, PILOT_DEPTH, LEAD_IN = 1.4, 7.5, 0.6  # M3 thread-forming screw; see test_screw_pilot
BACK = LID_IN - POST_LEN             # underside of the ESP32 board
Y0, ZTOP = -16.28, 137.4             # USB / DC-jack end and power-side edge of the board
BOARD_U, BOARD_V = 68.58, 53.34      # Arduino UNO outline
HOLES = [(13.97, 2.54), (15.24, 50.80), (66.04, 7.62), (66.04, 35.56)]   # u from USB end, v from power edge
FLAT_HOLE, FLAT = 1, 2.5             # this post is flattened on the SCL/SDA header side
USB_Y, USB_Z, USB_W, USB_H = -34.0, ZTOP - 39.8, 16.0, 10.0
LID_VENTS_Z = (75, 80, 141, 146)
TOP_VENTS_Y = range(6, 37, 6)

# ---- placements ----
X_MF, YC, Z_AXIS = 15.5, (28.0, -28.0), 43.3        # slide modules and motors
TAIL_MATRIX = [[-1, 0, 0, 301.3], [0, -1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
BOX_MATRIX = [[0, 0, -1, 0], [1, 0, 0, 0], [0, -1, 0, SEAT], [0, 0, 0, 1]]   # shell STL -> Fixation
PRINT_MATRIX = [[0, 1, 0, 0], [0, 0, -1, SEAT], [-1, 0, 0, 0], [0, 0, 0, 1]]  # Fixation -> shell STL (lid down)
TABLE_TOP, TABLE_CENTRE_X = 58.3, 270.5             # sliding tables in the shown position
PUSH_HOLES = [(-10.0, -15.0), (-10.0, 15.0), (20.0, -15.0), (20.0, 15.0)]     # pusher frame


def box(x0, y0, z0, dx, dy, dz):
    return cad.BRepPrimAPI_MakeBox(cad.gp_Pnt(x0, y0, z0), dx, dy, dz).Shape()


def cyl(point, direction, radius, length):
    axis = cad.gp_Ax2(cad.gp_Pnt(*point), cad.gp_Dir(*direction))
    return cad.BRepPrimAPI_MakeCylinder(axis, radius, length).Shape()


def cone(point, direction, r0, r1, length):
    axis = cad.gp_Ax2(cad.gp_Pnt(*point), cad.gp_Dir(*direction))
    return BRepPrimAPI_MakeCone(axis, r0, r1, length).Shape()


def cut(shape, *tools):
    for tool in tools:
        op = cad.BRepAlgoAPI_Cut(shape, tool)
        if not op.IsDone():
            raise RuntimeError('CAD cut failed')
        op.SimplifyResult()
        shape = op.Shape()
    return shape


def fuse(*shapes):
    return cad.fuse_all(list(shapes), unify=True)


def one_solid(shape, what):
    found = cad.solids_of(shape)
    if len(found) != 1 or not cad.BRepCheck_Analyzer(found[0]).IsValid():
        raise RuntimeError(f'{what}: expected one valid solid, got {len(found)}')
    return found[0]


def mesh_solid(mesh):
    """A closed triangle mesh as a solid, with coplanar triangles merged."""
    shape = cad.fixation_from_faces([[triangle.tolist()] for triangle in mesh.triangles])
    unify = cad.ShapeUpgrade_UnifySameDomain(shape, True, True, True)
    unify.Build()
    solid = one_solid(unify.Shape(), 'mesh to solid')
    if abs(cad.volume(solid) - mesh.volume) > 0.01:
        raise RuntimeError('mesh to solid changed the volume')
    return solid


# ------------------------------------------------------------------ electronics box
def electronics_box():
    mesh = trimesh.load_mesh(INPUTS / 'board_box_shell.stl')
    base = cad.moved(mesh_solid(mesh), BOX_MATRIX)

    mouth = SEAT - mesh.bounds[1][1]
    base = cut(base, box(-35, -65, mouth - 0.1, 70, 130, 1.1))          # trim 1 mm off the open end

    thickness = -mesh.bounds[0][1]                                      # top flange
    px, py = POWER_XY
    base = fuse(base, cyl((px, py, SEAT), (0, 0, 1), 6, thickness))      # fill the old countersink
    base = cut(base, cyl((px, py, SEAT - 0.2), (0, 0, 1), POWER_D / 2, thickness + 0.4),
               cyl((*SWITCH_XY, SEAT - 0.2), (0, 0, 1), SWITCH_D / 2, thickness + 0.4))

    # slide fit: the original sleeve had 0.2 per side, shave the rest off the outside
    half_x = 26.05 - (SLEEVE_CLEARANCE - 0.2)
    half_y = 56.8 - (SLEEVE_CLEARANCE - 0.2)
    for x0, y0, dx, dy in ((half_x, -70, 100, 140), (-half_x - 100, -70, 100, 140),
                           (-70, half_y, 140, 100), (-70, -half_y - 100, 140, 100)):
        base = cut(base, box(x0, y0, 55, dx, dy, SEAT - 55))

    # flush +X face, in the open side of the pump body (stops short of its corner return walls)
    lead_z = cad.raw_bounds(base)[2]
    outline = [(half_x - 0.05, -48.0), (half_x - 0.05, 48.0), (29.45, 44.5), (29.45, -44.5)]
    polygon = cad.BRepBuilderAPI_MakePolygon()
    for x, y in outline:
        polygon.Add(cad.gp_Pnt(x, y, lead_z))
    polygon.Close()
    face = cad.BRepBuilderAPI_MakeFace(polygon.Wire()).Face()
    base = fuse(base, cad.BRepPrimAPI_MakePrism(face, cad.gp_Vec(0, 0, SEAT + 0.2 - lead_z)).Shape())

    for index, (u, v) in enumerate(HOLES):
        y, z = Y0 + u, ZTOP - v
        post = cyl((BACK, y, z), (1, 0, 0), POST_R, POST_LEN + 0.2)
        post = cut(post, cyl((BACK - 0.1, y, z), (1, 0, 0), PILOT_R, PILOT_DEPTH + 0.1),
                   cone((BACK - 0.2, y, z), (1, 0, 0), PILOT_R + LEAD_IN + 0.2, PILOT_R, LEAD_IN + 0.2))
        if index == FLAT_HOLE:
            post = cut(post, box(BACK - 0.5, y + FLAT, z - 5, POST_LEN + 0.5, 10, 10))
        base = fuse(base, post)

    base = cut(base, box(LID_IN - 1, USB_Y - USB_W / 2, USB_Z - USB_H / 2, 10, USB_W, USB_H))
    base = cut(base, *[box(LID_IN - 1, -6, z - 1.25, 10, 46, 2.5) for z in LID_VENTS_Z])
    base = cut(base, *[box(-10, y - 1.25, SEAT - 1, 20, 2.5, 6) for y in TOP_VENTS_Y])
    return one_solid(base, 'electronics box')


def board_stack():
    """Simplified blocks for the ESP32 board, CNC shield and drivers: for pictures and fit only."""
    def bx(u0, u1, v0, v1, w0, w1):      # u from USB end, v from power edge, w above the board's underside
        return box(BACK - w1, Y0 + u0, ZTOP - v1, w1 - w0, u1 - u0, v1 - v0)

    parts = [('ESP32 board (D1 R32)', bx(0, BOARD_U, 0, BOARD_V, 0, 1.6), '#24578F'),
             ('USB socket', bx(-1.0, 5.5, 36.0, 43.6, 1.6, 4.4), '#C7CDD3'),
             ('ESP32 DC jack', bx(-2.0, 11.0, 3.2, 12.2, 1.6, 12.6), '#20242A'),
             ('Header row, power side', bx(18, 66, 0.8, 3.3, 1.6, 12.6), '#262A30'),
             ('Header row, digital side', bx(18, 66, 50.0, 52.5, 1.6, 12.6), '#262A30'),
             ('CNC shield V3', bx(0, BOARD_U, 0, BOARD_V, 12.6, 14.2), '#B4342D'),
             ('Motor-power terminal', bx(0.6, 10.9, 4.6, 16.2, 14.2, 24.2), '#2F6FBF')]
    for name, u0, v0 in (('pump 2 (Z socket)', 15.3, 4.5), ('pump 1 (Y socket)', 36.1, 28.6)):
        rows = cad.compound([bx(u0, u0 + 2.5, v0, v0 + 20.3, 14.2, 22.7),
                             bx(u0 + 12.8, u0 + 15.3, v0, v0 + 20.3, 14.2, 22.7)])
        for index, row in enumerate(cad.solids_of(rows)):
            parts.append((f'Driver socket {index + 1}, {name}', row, '#262A30'))
        parts.append((f'A4988 driver, {name}', bx(u0, u0 + 15.3, v0, v0 + 20.3, 22.7, 24.3), '#2F7D4F'))
        parts.append((f'Heatsink, {name}', bx(u0 + 3.2, u0 + 12.2, v0 + 5.6, v0 + 14.6, 24.3, 32.5), '#D5DADF'))
    parts.append(('Motor plug, pump 2', bx(31.8, 35.0, 10.8, 18.4, 14.2, 25.0), '#F2F2EE'))
    parts.append(('Motor plug, pump 1', bx(52.7, 55.9, 34.8, 42.4, 14.2, 25.0), '#F2F2EE'))
    return parts


def board_screws():
    """Three M3 x 8 pan-head screws (the post beside the SCL/SDA header stays free)."""
    out = []
    for index, (u, v) in enumerate(HOLES):
        if index == FLAT_HOLE:
            continue
        y, z = Y0 + u, ZTOP - v
        head = cyl((BACK - 3.7, y, z), (1, 0, 0), 2.75, 2.1)
        shaft = cyl((BACK - 1.6, y, z), (1, 0, 0), 1.3, 8.0)
        out.append((f'M3 x 8 screw {index + 1}', fuse(head, shaft), '#D5D9DE'))
    return out


# ------------------------------------------------------------------ bought hardware (stand-ins)
def motor():
    return [(name, shape, colour) for name, (shape, colour) in cad.build_motor().items()]


def slide_standin():
    """Own simplified model of the bought 200 mm ball-screw slide, from its outer measurements.

    Module frame: origin on the screw axis at the motor face, +Z toward the far end, +Y up.
    """
    silver, rail_grey, dark, screw_grey, bearing = '#BCC3CA', '#9AA1A8', '#2A2E32', '#8E969D', '#444A50'
    z_bore = lambda radius, z0, z1: cyl((0, 0, z0), (0, 0, 1), radius, z1 - z0)

    rail = box(-6, -30, 66.8, 12, 8, 265.2)
    profile = cut(box(-21.5, -42.8, 10, 43, 24.5, 316.8),
                  box(-15, -30, 9, 30, 12, 319),                      # channel for the rail
                  box(-22, -26.4, 9, 3.5, 4.2, 319), box(18.5, -26.4, 9, 3.5, 4.2, 319),   # side grooves
                  box(-21.5, -28.3, 32.5, 43, 10.2, 34.3))            # bearing-seat cut-out
    seat = cut(box(-21.5, -28.3, 32.5, 43, 43.3, 34.3), z_bore(7, 32, 67), z_bore(11, 59.8, 67))

    holes = [cyl((x, y, -1), (0, 0, 1), 1.7, 11) for x in (-15.5, 15.5) for y in (-15.5, 15.5)]
    sinks = [cyl((x, y, 4.5), (0, 0, 1), 3.0, 5) for x in (-15.5, 15.5) for y in (-15.5, 15.5)]
    feet = [cyl((x, -32.8, -1), (0, 0, 1), 2.25, 11) for x in (-17, 17)]
    plate = cut(box(-28, -43.3, 0, 56, 70, 9), z_bore(11.1, -1, 2.2), z_bore(6, -1, 10), *holes, *sinks, *feet)

    end = cut(box(-21.5, -42.8, 326.8, 43, 57, 9), z_bore(11, 326.8, 333.8), z_bore(6, 326, 337), rail)
    carriage = cut(box(-13.5, -27, 232.3, 27, 10, 45.4), rail)
    table_holes = [cyl((x, 5, z), (0, 1, 0), 1.65, 11) for x in (-15, 15) for z in (240, 270)]
    table = cut(box(-21, -17, 225, 42, 32, 60), z_bore(13.5, 224, 286), *table_holes)
    nut = cut(z_bore(13.5, 230.2, 265.2), z_bore(8, 230, 266))
    screw = fuse(z_bore(8, 66.8, 326.8), z_bore(4, 42.8, 66.8), z_bore(4, 326.8, 334.8))
    ring = lambda z0: cut(z_bore(11, z0, z0 + 7), z_bore(4, z0 - 1, z0 + 8))

    return [(name, one_solid(shape, name), colour) for name, shape, colour in [
        ('Aluminium profile', profile, silver), ('Linear rail', rail, rail_grey),
        ('Rail carriage', carriage, rail_grey), ('Ball screw 1604', screw, screw_grey),
        ('Ball nut', nut, screw_grey), ('Sliding table', table, dark), ('Motor plate', plate, dark),
        ('Bearing seat', seat, dark), ('End plate', end, dark),
        ('Bearing, motor end', ring(59.8), bearing), ('Bearing, far end', ring(326.8), bearing)]]


def module_placement(yc):
    """Module frame -> Fixation frame for one slide and its motor."""
    return [[0, 0, 1, X_MF], [1, 0, 0, yc], [0, 1, 0, Z_AXIS], [0, 0, 0, 1]]


# ------------------------------------------------------------------ pushers and chip holder
def pusher_mesh():
    """The pusher with its four holes bored to 4.5 and countersunk for flat-head M4 screws."""
    mesh = trimesh.load_mesh(INPUTS / 'pusher.stl')
    bore, mouth, top = 2.25, 4.45, 5.0                                   # top = thickness of the base
    profile = [(0, -1), (bore, -1), (bore, top - (mouth - bore)), (mouth, top), (mouth, top + 0.2), (0, top + 0.2)]
    cutters = []
    for x, y in PUSH_HOLES:
        cutter = trimesh.creation.revolve(np.array(profile, float), sections=96)
        cutter.apply_translation([x, y, 0])
        cutters.append(cutter)
    result = trimesh.boolean.difference([mesh] + cutters, engine='manifold')
    if not (result.is_watertight and result.body_count == 1):
        raise RuntimeError('countersinking the pusher failed')
    return result


def pusher_placement(yc):
    return [[-1, 0, 0, TABLE_CENTRE_X + 5], [0, -1, 0, yc], [0, 0, 1, TABLE_TOP], [0, 0, 0, 1]]


def pusher_screws(yc):
    out = []
    for x, y in PUSH_HOLES:
        px, py, face = TABLE_CENTRE_X + 5 - x, yc - y, TABLE_TOP + 5.0
        out.append(fuse(cyl((px, py, face - 12), (0, 0, 1), 2.0, 9.8),
                        cone((px, py, face - 2.2), (0, 0, 1), 2.0, 4.2, 2.2)))
    return out


def chip_holder():
    return mesh_solid(trimesh.load_mesh(INPUTS / 'chip_holder.stl'))


# ------------------------------------------------------------------ test prints
def board_hole_plate():
    """Lay the ESP32 board on this before printing the box: all four holes must line up."""
    plate = cut(box(0, 0, 0, BOARD_U, BOARD_V, 1.2),
                box(22, 8, -1, 36, 38, 4),                                 # window, to print faster
                box(-1, 35.5, -1, 5, 8.6, 4),                              # notch: USB socket end
                box(-1, 3.2, -1, 5, 9.0, 4),                               # notch: DC jack
                *[cyl((u, v, -1), (0, 0, 1), 1.6, 4) for u, v in HOLES])
    return one_solid(plate, 'hole plate')


def screw_pilot_coupon():
    """Five posts with 2.6 to 3.0 pilots (1 to 5 nubs): pick the one your M3 screw bites well."""
    part = box(0, 0, 0, 60, 12, 3)
    for index, diameter in enumerate((2.6, 2.7, 2.8, 2.9, 3.0)):
        x, r = 6 + 12 * index, diameter / 2
        post = cut(cyl((x, 6, 2.8), (0, 0, 1), POST_R, POST_LEN + 0.2),
                   cyl((x, 6, 11 - PILOT_DEPTH), (0, 0, 1), r, PILOT_DEPTH + 0.1),
                   cone((x, 6, 11 - LEAD_IN), (0, 0, 1), r, r + LEAD_IN + 0.1, LEAD_IN + 0.1))
        nubs = [cyl((x - 2.8 + 1.4 * k, 1.0, 2.8), (0, 0, 1), 0.6, 1.2) for k in range(index + 1)]
        part = fuse(part, post, *nubs)
    return one_solid(part, 'screw coupon')


def slide_fit_coupon():
    """Four collars with 0.25 to 0.5 clearance per side (1 to 4 nubs) for the 52.5 x 114 opening."""
    collars, x0 = [], 0.0
    for count, clearance in enumerate((0.25, 0.30, 0.40, 0.50), start=1):
        ox, oy = 52.5 - 2 * clearance, 114.0 - 2 * clearance
        ring = cut(box(x0, 0, 0, ox, oy, 10), box(x0 + 2.5, 2.5, -1, ox - 5, oy - 5, 12))
        for k in range(count):
            ring = fuse(ring, cyl((x0 + ox / 2 + (k - (count - 1) / 2) * 5, 1.25, 9.8), (0, 0, 1), 1.0, 1.8))
        collars.append(one_solid(ring, f'collar {count}'))
        x0 += ox + 10
    return cad.compound(collars)
