#!/usr/bin/env python3
"""Pictures (hardware/preview) and the rotatable viewer (hardware/viewer.html). Run after build.py.

    python3 hardware/source/render.py
"""
import base64
import json
from pathlib import Path

import numpy as np
from OCP.BRep import BRep_Tool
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
EXPLODE = {'pump_body': (0, 0, 0), 'box': (0, 0, 140), 'board': (-80, 0, 140), 'board_screws': (-135, 0, 140),
           'slides': (110, 0, 0), 'motors': (110, 0, -45), 'pushers': (110, 0, 65),
           'pusher_screws': (110, 0, 105), 'holder': (195, 0, 0)}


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


def item(key, name, solid, colour):
    tris = triangles(solid)
    return {'key': key, 'name': name, 'colour': colour, 'tris': tris, 'edges': sharp_edges(tris)}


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
    offset = {key: np.array(EXPLODE.get(key, (0, 0, 0)), float) * explode for key in {i['key'] for i in items}}
    shown = [(i, (i['tris'] + offset[i['key']]) @ basis.T, (i['edges'] + offset[i['key']]) @ basis.T)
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


def stills(items):
    by = lambda *keys: [i for i in items if i['key'] in keys]

    picture(items, [0.75, -1.25, 0.8], ghost=('pump_body',), title='The whole pump, ESP32 version', labels=[
        ('Electronics box', (29.4, -20, 135), (380, 80)),
        ('NEMA 17 motors', (-5, -48, 40), (60, 640)),
        ('Printed pump body (see-through here)', (50, -38, 0), (330, 820)),
        ('200 mm ball-screw slides', (180, -48, 20), (740, 760)),
        ('Pushers', (243, -28, 96.3), (760, 200)),
        ('Chip holder', (330, -30, 62), (1150, 260)),
    ]).save(PREVIEW / 'assembly.png')

    picture(by('box', 'board', 'board_screws'), [-1.0, -0.32, 0.22], focus=(0, -2, 112), width=235,
            title='Inside the electronics box (seen from the open side)', labels=[
                ('Switch and 12 V jack holes', (13.05, -43.8, parts.SEAT), (1060, 100)),
                ('Motor-power terminal', board_point(5, 10, 24.2), (1140, 330)),
                ('USB cable slot', (parts.LID_IN, parts.USB_Y, parts.USB_Z), (1140, 620)),
                ('A4988, Z socket: pump 2', board_point(23, 14.6, 32.5), (40, 280)),
                ('A4988, Y socket: pump 1', board_point(44, 39, 32.5), (40, 520)),
                ('CNC shield V3 on the D1 R32', board_point(66, 50, 14.2), (40, 790)),
            ]).save(PREVIEW / 'electronics.png')

    picture(items, [0.45, -1.5, 0.75], size=(1600, 1000), explode=1.0, title='How it goes together', labels=[
        ('1  Pump body: print it', (-29, -60, 40), (60, 870)),
        ('3  Board stack screws into the box', (-78, 5, 232), (40, 345)),
        ('4  Box slides in from the top', (29, -30, 235), (430, 110)),
        ('2  Slides and motors into the arms', (250, -50, 20), (640, 900)),
        ('5  Pushers on the sliding tables', (380, -40, 123), (1000, 170)),
        ('6  Chip holder on the far end', (505, -30, 30), (1220, 940)),
    ]).save(PREVIEW / 'exploded.png')

    box_items = by('box')
    inside = picture(box_items, [-1.0, -0.4, 0.13], size=(700, 760), title='Box, inside', labels=[
        ('4 posts, 8 mm, M3 pilot', (15.1, 49.8, 129.8), (40, 700)),
    ])
    outside = picture(box_items, [1.0, -0.55, 0.4], size=(700, 760), title='Box, outside', labels=[
        ('USB cable slot', (29.45, -34, 97.6), (60, 660)),
        ('Vent slots', (29.45, 20, 141), (500, 90)),
    ])
    both = Image.new('RGB', (1400, 760), (250, 248, 244))
    both.paste(inside, (0, 0))
    both.paste(outside, (700, 0))
    both.save(PREVIEW / 'box.png')

    plate = item('test', 'plate', parts.board_hole_plate(), '#8FA6C2')
    pilot = item('test', 'pilot', cad.moved(parts.screw_pilot_coupon(),
                                            [[1, 0, 0, 0], [0, 1, 0, -32], [0, 0, 1, 0]]), '#8FA6C2')
    fitting = [item('test', f'collar {n}', cad.moved(s, [[1, 0, 0, 90], [0, 1, 0, -30], [0, 0, 1, 0]]), '#8FA6C2')
               for n, s in enumerate(cad.solids_of(parts.slide_fit_coupon()), start=1)]
    picture([plate, pilot] + fitting, [0.1, -0.75, 1.0], size=(1400, 700), title='Print these three first', labels=[
        ('A  Board holes: do all four line up?', (20, 50, 1), (60, 80)),
        ('B  Screw pilot: which post grips the M3 best?', (30, -26, 11), (60, 640)),
        ('C  Slide fit: which collar fits the pump body?', (200, 0, 10), (760, 640)),
    ]).save(PREVIEW / 'test_prints.png')


# ------------------------------------------------------------------ rotatable viewer
def pack(points):
    return base64.b64encode(np.round(points.reshape(-1, 3) / SCALE).astype('<i2').tobytes()).decode()


def viewer(entries, items):
    groups = []
    for key, title, members, _ in entries:
        mine = [i for i in items if i['key'] == key]
        groups.append({'id': key, 'label': title, 'swatch': mine[0]['colour'], 'explode': EXPLODE[key],
                       'parts': [{'name': i['name'], 'color': i['colour'], 'tri': pack(i['tris']),
                                  'edge': pack(i['edges'])} for i in mine]})
    groups[[g['id'] for g in groups].index('board')]['swatch'] = '#B4342D'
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
    stills(items)
    for path in sorted(PREVIEW.glob('*.png')):
        print('preview/' + path.name)


if __name__ == '__main__':
    main()
