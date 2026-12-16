#!/usr/bin/env python3
"""Write every print file (hardware/print) and CAD file (hardware/cad).

    python3 hardware/source/build.py && python3 hardware/source/verify.py
"""
from pathlib import Path

import trimesh

import cadlib as cad
import parts

HW = Path(__file__).resolve().parents[1]
PRINT, CAD = HW / 'print', HW / 'cad'
SCREW = '#D5D9DE'


def layout(pump_body, esp_box, pusher):
    """The whole pump as (key, title, [(name, solid, colour)], [placement matrices]); None means as drawn."""
    modules = [parts.module_placement(yc) for yc in parts.YC]
    screws = [s for yc in parts.YC for s in parts.pusher_screws(yc)]
    return [
        ('pump_body', 'Pump body', [('Pump body', pump_body, cad.FIXATION_COLOR)], [None]),
        ('box', 'Electronics box', [('Electronics box (ESP32)', esp_box, '#8FA6C2')], [None]),
        ('esp', 'ESP32 (D1 R32)', parts.esp_board(), [None]),
        ('esp_screws', 'ESP32 screws, M3 x 8', parts.board_screws(), [None]),
        ('shield', 'CNC shield and drivers', parts.shield_stack(), [None]),
        ('slides', 'Ball-screw slide', parts.slide_standin(), modules),
        ('motors', 'NEMA 17 motor', parts.motor(), modules),
        ('pushers', 'Pusher', [('Pusher', pusher, '#3F7FC4')], [parts.pusher_placement(yc) for yc in parts.YC]),
        ('pusher_screws', 'Pusher screws, M4 x 12',
         [(f'M4 x 12 flat-head screw {i + 1}', s, SCREW) for i, s in enumerate(screws)], [None]),
        ('holder', 'Chip holder', [('Chip holder', parts.chip_holder(), '#D9893D')], [parts.TAIL_MATRIX]),
        ('slide_screws', 'Slide screws, washers and nuts, M3', parts.slide_fixes(), [None]),
    ]


def placed(entries):
    """Every solid where it sits, as (key, name, solid, colour)."""
    for key, title, members, placements in entries:
        for index, matrix in enumerate(placements):
            letter = f' {"AB"[index]}' if len(placements) > 1 else ''
            for name, solid, colour in members:
                where = solid if matrix is None else cad.moved(solid, matrix)
                single = len(members) == 1
                label = name if key.endswith('screws') else f'{title}{letter}' if single else f'{title}{letter}: {name}'
                yield key, label, where, colour


def on_bed(shape):
    return cad.moved(shape, [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, -cad.raw_bounds(shape)[2]]])


def stl(shape, name):
    cad.write_stl(shape, str(PRINT / name), lin=0.01, ang=0.1)
    print('print/' + name, flush=True)


def step_solid(shape, name, title, colour):
    doc = cad.StepDoc()
    doc.solid(title, shape, colour)
    doc.write(str(CAD / name))
    print('cad/' + name, flush=True)


def step_group(items, name, title):
    doc = cad.StepDoc()
    doc.group(title, items)
    doc.write(str(CAD / name))
    print(f'cad/{name} ({len(items)} solids)', flush=True)


def step_assembly(entries, name):
    """One STEP tree: repeated parts are stored once and placed twice."""
    doc = cad.StepDoc()
    root = doc.shapes.NewShape()
    doc.name(root, 'Syringe pump')
    for key, title, members, placements in entries:
        group = doc.group(title, members)
        for index, matrix in enumerate(placements):
            doc.add(root, group, matrix, f'{title} {"AB"[index]}' if len(placements) > 1 else title)
    doc.write(str(CAD / name))
    print('cad/' + name, flush=True)


def main():
    PRINT.mkdir(exist_ok=True)
    CAD.mkdir(exist_ok=True)

    esp_box = parts.electronics_box()
    stl(on_bed(cad.moved(esp_box, parts.PRINT_MATRIX)), 'electronics_box_esp32.stl')
    step_solid(esp_box, 'electronics_box_esp32.step', 'Electronics box (ESP32)', '#8FA6C2')

    pump_body = cad.build_fixation()
    stl(on_bed(pump_body), 'pump_body.stl')
    step_solid(pump_body, 'pump_body.step', 'Pump body', cad.FIXATION_COLOR)

    step_group(parts.motor(), 'motor_nema17.step', 'NEMA 17 motor (simplified)')
    step_group(parts.slide_standin(), 'slide_module_standin.step', 'Ball-screw slide, 200 mm (stand-in)')

    # The chip holder and the pusher start as meshes: the STEP files hold the same shapes as solids.
    holder = trimesh.load_mesh(parts.INPUTS / 'chip_holder.stl')
    holder.apply_translation([0, 0, -holder.bounds[0][2]])
    holder.export(PRINT / 'chip_holder.stl')
    print('print/chip_holder.stl', flush=True)
    step_solid(parts.mesh_solid(holder), 'chip_holder.step', 'Chip holder', '#D9893D')

    pusher = parts.pusher_mesh()
    pusher.export(PRINT / 'pusher.stl')
    print('print/pusher.stl', flush=True)
    pusher_solid = parts.mesh_solid(pusher)
    step_solid(pusher_solid, 'pusher.step', 'Pusher', '#3F7FC4')

    step_assembly(layout(pump_body, esp_box, pusher_solid), 'assembly.step')


if __name__ == '__main__':
    main()
