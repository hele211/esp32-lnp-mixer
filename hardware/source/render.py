#!/usr/bin/env python3
"""Pictures (hardware/preview) and the rotatable viewer (hardware/viewer.html). Run after build.py.

    python3 hardware/source/render.py
"""
import base64
import json
from pathlib import Path

import numpy as np
import trimesh
from OCP.BRep import BRep_Tool
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from PIL import Image, ImageDraw, ImageFont

import build
import cadlib as cad
import parts

PREVIEW = build.HW / 'preview'
SCALE = 0.02                                   # viewer coordinates are stored as integers of this many mm
EXPLODE = {'pump_body': (0, 0, 0), 'box': (0, 0, 140), 'esp': (-90, 0, 140), 'esp_screws': (-120, 0, 140),
           'shield': (-185, 0, 140), 'slides': (110, 0, 0), 'motors': (110, 0, -45), 'pushers': (110, 0, 65),
           'pusher_screws': (110, 0, 105), 'holder': (195, 0, 0), 'slide_screws': (0, 0, 0)}
SIDEWAYS = 45                                  # how far the slide screws and washers leave the wall they pass through


def triangles(solid):
    BRepMesh_IncrementalMesh(solid, 0.08, False, 0.3, True)
    faces, explorer = [], TopExp_Explorer(solid, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())
        location = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, location)
        if mesh is not None:
            move = location.Transformation()
            points = np.array([mesh.Node(i).Transformed(move).Coord() for i in range(1, mesh.NbNodes() + 1)])
            index = np.array([mesh.Triangle(i).Get() for i in range(1, mesh.NbTriangles() + 1)]) - 1
            if face.Orientation() == TopAbs_REVERSED:
                index = index[:, [0, 2, 1]]
            faces.append(points[index])
        explorer.Next()
    return np.concatenate(faces)


def normals(tris):
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def sharp_edges(tris, degrees=32):
    """Line segments where the surface turns by more than this: the outlines a drawing would show."""
    points, inverse = np.unique(np.round(tris.reshape(-1, 3), 3), axis=0, return_inverse=True)
    faces = inverse.reshape(-1, 3)
    edges = np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    owner = np.repeat(np.arange(len(faces)), 3)
    order = np.lexsort((edges[:, 1], edges[:, 0]))
    edges, owner = edges[order], owner[order]
    pair = np.flatnonzero(np.all(edges[1:] == edges[:-1], axis=1))
    n = normals(tris)
    turn = np.sum(n[owner[pair]] * n[owner[pair + 1]], axis=1)
    return points[edges[pair[np.abs(turn) < np.cos(np.radians(degrees))]]]


def part_explode(key, name):
    """Where a part goes in the pulled-apart pictures when its group does not move as one (None: with its group).

    The slide screws and washers stay with the printed wall they pass through and leave it sideways; the nuts ride
    in the groove of their slide.
    """
    if key != 'slide_screws':
        return None
    owner, side = parts.FIXES[int(name.rsplit(' ', 1)[1]) - 1][:2]
    if 'nut' in name:
        return EXPLODE['slides']
    return (EXPLODE['holder'][0] if owner == 'holder' else 0, SIDEWAYS * side, 0)


def item(key, name, solid, colour):
    tris = triangles(solid)
    return {'key': key, 'name': name, 'colour': colour, 'tris': tris, 'edges': sharp_edges(tris),
            'explode': part_explode(key, name)}


def pull(entry, explode):
    """How far one item moves for this pull-apart fraction."""
    where = entry.get('explode') or EXPLODE.get(entry['key'], (0, 0, 0))
    return np.array(where, float) * explode


# ------------------------------------------------------------------ still pictures
def unit(v):
    return np.array(v, float) / np.linalg.norm(v)


def font(size, bold=False):
    try:
        return ImageFont.truetype('/System/Library/Fonts/Helvetica.ttc', size, index=1 if bold else 0)
    except OSError:
        return ImageFont.load_default(size)


def raster(p, colour, pixels, depth, alpha=1.0):
    height, width = depth.shape
    lo = np.maximum(np.floor(p[:, :2].min(axis=0)).astype(int), 0)
    hi = np.minimum(np.ceil(p[:, :2].max(axis=0)).astype(int), [width - 1, height - 1])
    if np.any(hi < lo):
        return
    a, b, c = p
    area = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
    if abs(area) < 1e-10:
        return
    yy, xx = np.ogrid[lo[1]:hi[1] + 1, lo[0]:hi[0] + 1]
    xx, yy = xx + 0.5, yy + 0.5
    u = ((b[1] - c[1]) * (xx - c[0]) + (c[0] - b[0]) * (yy - c[1])) / area
    v = ((c[1] - a[1]) * (xx - c[0]) + (a[0] - c[0]) * (yy - c[1])) / area
    w = 1 - u - v
    z = u * a[2] + v * b[2] + w * c[2]
    window = (slice(lo[1], hi[1] + 1), slice(lo[0], hi[0] + 1))
    seen = (u >= 0) & (v >= 0) & (w >= 0) & (z > depth[window])
    target = pixels[window]
    target[seen] = target[seen] * (1 - alpha) + colour * alpha
    if alpha == 1:
        depth[window][seen] = z[seen]


def stroke(segment, pixels, depth, strength, bias):
    a, b = segment
    count = max(2, int(np.hypot(*(b - a)[:2]) * 1.5))
    samples = np.linspace(a, b, count)
    height, width = depth.shape
    x, y = np.floor(samples[:, 0]).astype(int), np.floor(samples[:, 1]).astype(int)
    inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    x, y, z = x[inside], y[inside], samples[inside, 2]
    seen = z >= depth[y, x] - bias
    pixels[y[seen], x[seen]] = pixels[y[seen], x[seen]] * (1 - strength) + np.array([29, 43, 46]) * strength


def picture(items, direction, size=(1400, 900), explode=0.0, ghost=(), labels=(), title=None, focus=None,
            width=None):
    """A depth-buffered still. labels: (text, 3D point or None, (x, y) of the text in the finished picture)."""
    camera = unit(direction)
    right = unit(np.cross([0, 0, 1], camera))
    up = np.cross(camera, right)
    basis = np.array([right, up, camera])
    light = unit(camera * 0.75 + up * 0.55 - right * 0.4)
    shown = [(i, (i['tris'] + pull(i, explode)) @ basis.T, (i['edges'] + pull(i, explode)) @ basis.T)
             for i in items]
    everything = np.concatenate([t.reshape(-1, 3) for _, t, _ in shown])
    lo, hi = everything[:, :2].min(axis=0), everything[:, :2].max(axis=0)
    centre = (lo + hi) / 2 if focus is None else (basis @ np.array(focus, float))[:2]
    band = 70 if title else 0                                  # pixels kept clear for the title
    if width is None:
        width = max((hi - lo)[0], (hi - lo)[1] * size[0] / (size[1] - band)) * 1.1
    big = (size[0] * 2, size[1] * 2)
    scale = big[0] / width

    def screen(points):
        out = points.copy()
        out[..., 0] = (points[..., 0] - centre[0]) * scale + big[0] / 2
        out[..., 1] = -(points[..., 1] - centre[1]) * scale + big[1] / 2 + band
        return out

    pixels = np.empty((big[1], big[0], 3))
    pixels[:] = [250, 248, 244]
    depth = np.full((big[1], big[0]), -np.inf)
    ghost_faces = []
    for entry, tris, _ in shown:
        n = normals(entry['tris'])
        n[np.einsum('ij,j->i', n, camera) < 0] *= -1
        shade = 0.5 + 0.55 * np.clip(np.einsum('ij,j->i', n, light), 0, None)
        rgb = np.array([int(entry['colour'][k:k + 2], 16) for k in (1, 3, 5)], float)
        colours = np.clip(rgb * shade[:, None], 0, 255)
        for triangle, colour in zip(screen(tris), colours):
            if entry['key'] in ghost:
                ghost_faces.append((triangle[:, 2].mean(), triangle, colour))
            else:
                raster(triangle, colour, pixels, depth)
    for entry, _, edges in shown:
        if entry['key'] not in ghost:
            for segment in screen(edges):
                stroke(segment, pixels, depth, 0.55, 0.7)
    for _, triangle, colour in sorted(ghost_faces, key=lambda g: g[0]):
        raster(triangle, colour, pixels, depth, 0.14)
    for entry, _, edges in shown:
        if entry['key'] in ghost:
            for segment in screen(edges):
                stroke(segment, pixels, depth, 0.4, 0.7)

    image = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).resize(size, Image.Resampling.LANCZOS)
    ink = ImageDraw.Draw(image)
    if title:
        ink.text((28, 20), title, fill=(36, 54, 58), font=font(28, bold=True))
    for text, point, (tx, ty) in labels:
        face = font(21)
        if point is not None:
            x, y = screen(basis @ np.array(point, float))[:2] / 2
            frame = ink.textbbox((tx, ty), text, font=face)
            anchor = (frame[0] - 7 if x < frame[0] else frame[2] + 7 if x > frame[2] else (frame[0] + frame[2]) / 2,
                      frame[1] - 5 if y < frame[1] else frame[3] + 5 if y > frame[3] else (frame[1] + frame[3]) / 2)
            ink.line([anchor, (x, y)], fill=(36, 54, 58), width=2)
            ink.ellipse([x - 4, y - 4, x + 4, y + 4], fill=(36, 54, 58))
            ink.rectangle([frame[0] - 7, frame[1] - 5, frame[2] + 7, frame[3] + 5], fill=(255, 255, 255),
                          outline=(222, 215, 203))
        ink.text((tx, ty), text, fill=(36, 54, 58), font=face)
    return image


def board_point(u, v, w):
    return (parts.BACK - w, parts.Y0 + u, parts.ZTOP - v)


def mesh_item(key, name, mesh, colour):
    tris = np.asarray(mesh.triangles, float)
    return {'key': key, 'name': name, 'colour': colour, 'tris': tris, 'edges': sharp_edges(tris)}


# the four printed parts: file name, label, colour, copies to print
PRINTED = (('pump_body', 'Pump body', cad.FIXATION_COLOR, 1), ('electronics_box_esp32', 'Electronics box', '#8FA6C2', 1),
           ('pusher', 'Pusher', '#3F7FC4', 2), ('chip_holder', 'Chip holder', '#D9893D', 1))


def print_sheet():
    """The printed parts as they sit on the print bed, side by side: (items, {file name: [top centre, ...]})."""
    items, tops, x = [], {}, 0.0
    for stem, title, colour, copies in PRINTED:
        mesh = trimesh.load_mesh(build.PRINT / f'{stem}.stl')
        lo, hi = mesh.bounds
        for copy in range(copies):
            moved = mesh.copy()
            moved.apply_translation([x - lo[0], -(lo[1] + hi[1]) / 2, 0])
            items.append(mesh_item('print', f'{title} {copy + 1}', moved, colour))
            tops.setdefault(stem, []).append((x + (hi[0] - lo[0]) / 2, 0.0, hi[2] - lo[2]))
            x += hi[0] - lo[0] + 20
    return items, tops


def exploded(key, point, name=None):
    """A point of the assembled pump, where it ends up in the pulled-apart picture."""
    return tuple(np.array(point, float) + np.array(part_explode(key, name) or EXPLODE[key], float))


def cut_open(entries, wall_key, fixes, x_range, title, labels, direction=(0.25, 0.5, 1.0), size=(800, 760), width=None,
             lift=14.0, along=16.0):
    """The wall, the slide and the screws of some fixes on the +Y side, sawn through the screw axis: the upper half
    is gone, so the screw, washer, nut and groove show in section (a real cut of the solids). Screws and washers are
    lifted `lift` mm out of the wall and the nuts slid `along` mm along the groove, so each part can be told apart."""
    z_cut = parts.FIX_Z + 0.013                                   # not exactly on the axis: keeps the boolean clean
    region = parts.box(x_range[0], 43.5, 8.0, x_range[1] - x_range[0], 14.5, z_cut - 8.0)   # a slab, 10 mm deep
    wanted = []
    for key, label, solid, colour in build.placed(entries):
        mine = (key == wall_key
                or (key == 'slides' and label.startswith('Ball-screw slide A'))
                or (key == 'slide_screws' and int(label.rsplit(' ', 1)[1]) in fixes))
        if mine:
            wanted.append((key, label, solid, colour))
    items = []
    for key, label, solid, colour in wanted:
        piece = BRepAlgoAPI_Common(solid, region).Shape()
        for part in cad.solids_of(piece):
            moved = item(key, label, part, colour)
            moved['explode'] = ((along, 0, 0) if 'nut' in label else (0, lift, 0)) if key == 'slide_screws' else (0, 0, 0)
            items.append(moved)
    return picture(items, list(direction), size=size, explode=1.0, title=title, labels=labels,
                   focus=(np.mean(x_range) + along / 2, 54.0, 14.0), width=width)


def slide_fix_picture(entries):
    z, lift, along = parts.FIX_Z, 12.0, -14.0
    size = (1600, 600)
    body = cut_open(entries, 'pump_body', {1}, (30.0, 80.0), 'Pump body arm: cut open along the screw, parts pulled apart', [
        ("M3 nut, slid into the slide's groove", (55 + along, 46.8, z), (60, 120)),
        ("Groove: 4.2 mm opening, 1.5 mm lip", (50.0, 46.2, 15.2), (560, 100)),
        ('Slot in the arm wall: 20 x 5 mm', (65.0, 51.6, 17.4), (1000, 130)),
        ('M3 x 8 screw', (55, 53.7 + lift + 1.0, z), (1100, 520)),
        ('M3 washer', (57.0, 53.47 + lift, z), (1100, 470)),
    ], size=size, width=104, lift=lift, along=along)
    holder = cut_open(entries, 'holder', {3, 4}, (250.0, 350.0), 'Chip holder wall: two slots with a bridge between, two screws', [
        ("M3 nuts, slid into the slide's groove", (276.3 + along, 46.8, z), (60, 120)),
        ('Bridge between the two slots', (302.9, 51.6, z), (700, 100)),
        ('Slot: 20 x 4 mm', (279.0, 51.6, 17.4), (1180, 110)),
        ('M3 x 8 screws and washers', (329.5, 53.7 + lift + 1.0, z), (60, 520)),
    ], size=size, width=160, lift=lift, along=along)
    both = Image.new('RGB', (1600, 1200), (250, 248, 244))
    both.paste(body, (0, 0))
    both.paste(holder, (0, 600))
    return both


def power_diagram():
    """One 12 V supply for the ESP32 board and both motors, drawn as a block diagram."""
    dark, grey, red, orange = (36, 54, 58), (92, 108, 110), (178, 44, 38), (201, 112, 20)
    image = Image.new('RGB', (1400, 720), (250, 248, 244))
    ink = ImageDraw.Draw(image)
    ink.text((28, 20), 'Power: one 12 V supply runs the ESP32 board and both motors', fill=dark,
             font=font(28, bold=True))

    def block(x, y, w, h, title, lines, fill):
        ink.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=fill, outline=(150, 160, 160), width=2)
        ink.text((x + w / 2, y + 34), title, fill=dark, font=font(24, bold=True), anchor='mm')
        for n, text in enumerate(lines):
            ink.text((x + w / 2, y + 72 + 26 * n), text, fill=grey, font=font(20), anchor='mm')

    def arrow(start, end, colour, width=8):
        d = np.array(end, float) - np.array(start, float)
        d /= np.linalg.norm(d)
        base = np.array(end, float) - d * 24
        side = np.array([-d[1], d[0]]) * 15
        ink.line([tuple(start), tuple(base)], fill=colour, width=width)
        ink.polygon([tuple(end), tuple(base + side), tuple(base - side)], fill=colour)

    def note(xy, text, colour=grey, bold=False, anchor='mm'):
        ink.text(xy, text, fill=colour, font=font(20, bold=bold), anchor=anchor)

    cool, blue, pink, green = (235, 240, 241), (214, 228, 243), (244, 222, 219), (222, 238, 226)
    top, high = 110, 160
    for x, title, lines, fill in (
            (40, '12 V supply', ('regulated, 1 A (12 W)', 'or more'), cool),
            (380, 'Panel DC jack', ("in the box's top flange",), cool),
            (720, 'Panel switch', ('cuts all power:', 'your real stop'), cool),
            (1060, 'ESP32 board', ('D1 R32: its own round', 'power socket, reached by', 'a plug on a short lead'), blue)):
        block(x, top, 260 if x < 1000 else 300, high, title, lines, fill)
    for x0, x1 in ((300, 380), (640, 720), (980, 1060)):
        arrow((x0 + 8, top + high / 2), (x1 - 8, top + high / 2), red)
    note((40, top + high + 30), "+ (red) and ground travel together. The plug's centre pin is +.", anchor='lm')

    low, tall = 350, 134
    block(1060, low, 300, tall, 'VIN socket', ("the board's 12 V output,", "in the shield's top header"), blue)
    block(620, low, 300, tall, 'Motor-power terminal', ('CNC shield, + screw',), pink)
    block(240, low, 300, tall, 'Two A4988 drivers', ('VMOT: motor power,', 'then the two motors'), green)
    arrow((1210, top + high + 6), (1210, low - 8), red)
    note((1184, 318), "through the board's input diode", anchor='rm')
    arrow((1052, low + tall / 2), (928, low + tall / 2), orange, width=12)
    note((990, low + tall / 2 - 34), 'link wire', orange, bold=True)
    note((990, low + tall / 2 + 34), 'you add it', orange, bold=True)
    arrow((612, low + tall / 2), (548, low + tall / 2), red)

    y = 540
    for text in ("Ground (-) needs no extra wire: the ESP32 board and the shield share it through the stacked pins.",
                 "Only the link wire carries + to the motors. Do not also run a lead from the supply to the terminal.",
                 "All the motor power passes through the board's input diode (about 1 A rating), so keep the driver current low.",
                 "USB is for flashing only. Never connect it while 12 V is on."):
        ink.ellipse([40, y - 5, 50, y + 5], fill=dark)
        note((66, y), text, dark, anchor='lm')
        y += 40
    return image


def stills(items, entries):
    by = lambda *keys: [i for i in items if i['key'] in keys]
    head = lambda n: board_point(*parts.HOLES[n], 2.65)               # the top of a screw head

    picture(items, [0.75, -1.25, 0.8], ghost=('pump_body',), title='The whole pump', labels=[
        ('Electronics box', (29.4, -20, 135), (380, 80)),
        ('NEMA 17 motors', (-5, -48, 40), (60, 640)),
        ('Printed pump body (see-through here)', (50, -38, 0), (330, 820)),
        ('200 mm ball-screw slides', (180, -48, 20), (740, 760)),
        ('Pushers', (243, -28, 96.3), (760, 200)),
        ('Chip holder', (330, -30, 62), (1150, 260)),
        ('6 M3 screws fix the slides', (329.5, -55.5, parts.FIX_Z), (1000, 850)),
    ]).save(PREVIEW / 'assembly.png')

    stack = by('box', 'esp', 'esp_screws', 'shield')
    picture(stack, [-1.0, -0.32, 0.22], focus=(0, -2, 112), width=235,
            title='Inside the electronics box (seen from the open side)', labels=[
                ('Switch and 12 V jack holes', (13.05, -43.8, parts.SEAT), (1060, 100)),
                ('Motor-power terminal', board_point(5, 10, 24.2), (1140, 330)),
                ('ESP32 round power socket', board_point(-1.0, 7.7, 12.6), (1100, 470)),
                ('VIN socket (link wire starts here)', board_point(45.72, 2.54, 14.2), (40, 150)),
                ('A4988, Z socket: pump 2', board_point(23, 14.6, 32.5), (40, 280)),
                ('A4988, Y socket: pump 1', board_point(44, 39, 32.5), (40, 520)),
                ('CNC shield V3 on the D1 R32', board_point(66, 50, 14.2), (40, 790)),
            ]).save(PREVIEW / 'electronics.png')

    view = dict(focus=(0, -2, 112), width=178, size=(700, 760))
    screwed = picture(by('box', 'esp', 'esp_screws'), [-1.0, -0.32, 0.22], title='1  Screw the ESP32 down', labels=[
        ('M3 x 8 screws: 3 of the 4 posts', head(2), (40, 690)),
        ('ESP32 board (D1 R32)', board_point(40, 46, 1.6), (40, 110)),
    ], **view)
    plugged = picture(stack, [-1.0, -0.32, 0.22], title='2  Plug the shield on top', labels=[
        ('CNC shield: no screws of its own', board_point(62, 48, 14.2), (40, 690)),
        ('Drivers sit in the shield', board_point(44, 39, 32.5), (40, 110)),
    ], **view)
    both = Image.new('RGB', (1400, 760), (250, 248, 244))
    both.paste(screwed, (0, 0))
    both.paste(plugged, (700, 0))
    both.save(PREVIEW / 'board_mount.png')

    picture(items, [-0.45, -1.45, 0.75], size=(1600, 1000), explode=1.0, title='How it goes together', labels=[
        ('1  Pump body: print it', (-29, -60, 40), (60, 880)),
        ('2  Slides and motors into the arms', (250, -50, 20), (640, 900)),
        ('3  ESP32 board: three screws into the box posts', exploded('esp_screws', head(0)), (40, 520)),
        ('4  CNC shield and drivers plug on', exploded('shield', board_point(62, 48, 14.2)), (40, 140)),
        ('5  Box slides in from the top', (29, -30, 235), (520, 110)),
        ('6  Pushers on the sliding tables', (380, -40, 123), (1000, 170)),
        ('7  Chip holder on the far end', (505, -30, 30), (1220, 940)),
        ('2, 7  M3 screws, washers and nuts fix the slides', exploded('slide_screws', (55.0, -55.5, parts.FIX_Z), 'M3 x 8 screw 2'),
         (560, 960)),
    ]).save(PREVIEW / 'exploded.png')

    box_items = by('box')
    inside = picture(box_items, [-1.0, -0.4, 0.13], size=(700, 760), title='Box, inside', labels=[
        ('4 posts for the ESP32 board', (15.1, 49.8, 129.8), (40, 700)),
    ])
    outside = picture(box_items, [1.0, -0.55, 0.4], size=(700, 760), title='Box, outside', labels=[
        ('Vent slots', (29.45, 20, 141), (500, 90)),
    ])
    both = Image.new('RGB', (1400, 760), (250, 248, 244))
    both.paste(inside, (0, 0))
    both.paste(outside, (700, 0))
    both.save(PREVIEW / 'box.png')

    sheet, tops = print_sheet()
    picture(sheet, [0.2, -1.0, 0.75], size=(1600, 760), title='What to print: four parts, as they sit on the bed',
            labels=[(f'{title} x {copies}', tops[stem][0], (60 + 380 * n, 700))
                    for n, (stem, title, _, copies) in enumerate(PRINTED)]).save(PREVIEW / 'print_parts.png')

    power_diagram().save(PREVIEW / 'power_wiring.png')
    slide_fix_picture(entries).save(PREVIEW / 'slide_fix.png')


# ------------------------------------------------------------------ rotatable viewer
def pack(points):
    return base64.b64encode(np.round(points.reshape(-1, 3) / SCALE).astype('<i2').tobytes()).decode()


def viewer(entries, items):
    groups = []
    for key, title, members, _ in entries:
        mine = [i for i in items if i['key'] == key]
        groups.append({'id': key, 'label': title, 'swatch': mine[0]['colour'], 'explode': EXPLODE[key],
                       'parts': [{'name': i['name'], 'color': i['colour'], 'tri': pack(i['tris']),
                                  'edge': pack(i['edges']), **({'explode': list(i['explode'])} if i['explode'] else {})}
                                 for i in mine]})
    data = json.dumps({'scale': SCALE, 'groups': groups}, separators=(',', ':'))
    template = Path(__file__).with_name('viewer_template.html').read_text()
    target = build.HW / 'viewer.html'
    target.write_text(template.replace('__PUMP_DATA__', data))
    print(f'viewer.html {target.stat().st_size / 1e6:.1f} MB', flush=True)


def main():
    PREVIEW.mkdir(exist_ok=True)
    entries = build.layout(cad.build_fixation(), parts.electronics_box(), parts.mesh_solid(parts.pusher_mesh()))
    items = [item(*part) for part in build.placed(entries)]
    print(f'{len(items)} solids, {sum(len(i["tris"]) for i in items)} triangles', flush=True)
    viewer(entries, items)
    stills(items, entries)
    for path in sorted(PREVIEW.glob('*.png')):
        print('preview/' + path.name)


if __name__ == '__main__':
    main()
