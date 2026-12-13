"""OpenCascade helpers, the pump body's faces and the motor model.

Copied unchanged from the pump's earlier CAD exporter. The pump body (FIXATION_FACES) was rebuilt from the owner's
Fusion design "Fixation" (version 7): 38 planar faces, without its 0.5 mm edge rounds. It is not a Fusion STEP export.
The motor is a simplified NEMA 17 (17HS4401 style).
"""
import math

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeSolid,
                                BRepBuilderAPI_Sewing, BRepBuilderAPI_Transform)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.Quantity import Quantity_Color
from OCP.ShapeFix import ShapeFix_Face, ShapeFix_Solid
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.STEPCAFControl import STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_Reader
from OCP.StlAPI import StlAPI_Writer
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.XCAFApp import XCAFApp_Application
from OCP.XCAFDoc import XCAFDoc_ColorGen, XCAFDoc_DocumentTool
from OCP.gp import gp_Ax2, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec

try:
    from OCP.STEPControl import STEPControl_AsIs
except ImportError:  # older/newer OCP expose the enum only through its class
    from OCP.STEPControl import STEPControl_StepModelType
    STEPControl_AsIs = STEPControl_StepModelType.STEPControl_AsIs

try:
    from OCP.Quantity import Quantity_TOC_sRGB as _TOC
except ImportError:
    from OCP.Quantity import Quantity_TOC_RGB as _TOC



MOT_W, MOT_L, MOT_CHAMFER = 42.3, 40.0, 4.0


PILOT_D, PILOT_H, SHAFT_D, SHAFT_L = 22.0, 2.0, 5.0, 24.0


FIXATION_COLOR = '#A7AEB6'


FIXATION_FACES = [
    [[(45, 53.217675, 21.3), (45, 50.017675, 21.3), (45, 50.017675, 16.3), (45, 53.217675, 16.3)]],
    [[(65, 53.217675, 21.3), (65, 50.017675, 21.3), (45, 50.017675, 21.3), (45, 53.217675, 21.3)]],
    [[(65, 53.217675, 16.3), (65, 50.017675, 16.3), (65, 50.017675, 21.3), (65, 53.217675, 21.3)]],
    [[(45, 53.217675, 16.3), (45, 50.017675, 16.3), (65, 50.017675, 16.3), (65, 53.217675, 16.3)]],
    [[(65, -53.138835, 21.3), (65, -49.938835, 21.3), (65, -49.938835, 16.3), (65, -53.138835, 16.3)]],
    [[(45, -53.138835, 21.3), (45, -49.938835, 21.3), (65, -49.938835, 21.3), (65, -53.138835, 21.3)]],
    [[(45, -53.138835, 16.3), (45, -49.938835, 16.3), (45, -49.938835, 21.3), (45, -53.138835, 21.3)]],
    [[(65, -53.138835, 16.3), (65, -49.938835, 16.3), (45, -49.938835, 16.3), (45, -53.138835, 16.3)]],
    [[(26.25, -5.938835, 60), (26.25, -5.938835, 0), (71.5, -5.938835, 0), (71.5, -5.938835, 60)]],
    [[(26.25, 6.057128, 60), (26.25, 6.057128, 147.18517), (26.25, 6.060203, 147.18517), (26.25, 6.060203, 0), (26.25, -5.938835, 0), (26.25, -5.938835, 60)]],
    [[(29.45, 6.057128, 147.18517), (26.25, 6.060203, 147.18517), (26.25, 6.057128, 147.18517)]],
    [[(29.45, 6.057128, 147.18517), (29.45, 6.057128, 60), (71.499999, 6.016713, 60), (71.499999, 6.016713, 0), (26.25, 6.060203, 0), (26.25, 6.060203, 147.18517)]],
    [[(26.25, 6.057128, 147.18517), (26.25, 6.057128, 60), (29.45, 6.057128, 60), (29.45, 6.057128, 147.18517)]],
    [[(71.5, -53.138835, 60), (71.5, -49.938835, 60), (29.45, -49.938835, 60), (29.45, -53.138835, 60)]],
    [[(71.499999, 50.017675, 60), (71.5, 53.217675, 60), (29.45, 53.217675, 60), (29.45, 50.017675, 60)]],
    [[(71.5, -5.938835, 60), (71.5, -2.738835, 60), (29.45, -2.738835, 60), (29.45, 2.857126, 60), (71.5, 2.816712, 60), (71.499999, 6.016713, 60), (29.45, 6.057128, 60), (26.25, 6.057128, 60), (26.25, -5.938835, 60)]],
    [[(65, -49.938835, 21.3), (45, -49.938835, 21.3), (45, -49.938835, 16.3), (65, -49.938835, 16.3)], [(29.45, -49.938835, 60), (71.5, -49.938835, 60), (71.5, -49.938835, 0), (26.25, -49.938835, 0), (26.25, -49.938835, 150.38517), (29.45, -49.938835, 150.38517)]],
    [[(29.45, -49.938835, 150.38517), (26.25, -49.938835, 150.38517), (26.25, -57, 150.38517), (-26.25, -57, 150.38517), (-26.25, 57, 150.38517), (26.25, 57, 150.38517), (26.25, 50.017675, 150.38517), (29.45, 50.017675, 150.38517), (29.45, 60.2, 150.38517), (-29.45, 60.2, 150.38517), (-29.45, -60.2, 150.38517), (29.45, -60.2, 150.38517)]],
    [[(29.45, 53.217675, -3.2), (29.45, 60.2, -3.2), (29.45, 60.2, 150.38517), (29.45, 50.017675, 150.38517), (29.45, 50.017675, 60), (29.45, 53.217675, 60)]],
    [[(45, 53.217675, 16.3), (65, 53.217675, 16.3), (65, 53.217675, 21.3), (45, 53.217675, 21.3)], [(71.5, 53.217675, 60), (71.5, 53.217675, -3.2), (29.45, 53.217675, -3.2), (29.45, 53.217675, 60)]],
    [[(71.5, -53.138835, 60), (71.5, -53.138835, -3.2), (71.5, -2.738835, -3.2), (71.5, -2.738835, 60), (71.5, -5.938835, 60), (71.5, -5.938835, 0), (71.5, -49.938835, 0), (71.5, -49.938835, 60)]],
    [[(71.499999, 50.017675, 60), (71.499999, 50.017675, 0), (71.499999, 6.016713, 0), (71.499999, 6.016713, 60), (71.5, 2.816712, 60), (71.5, 2.816712, -3.2), (71.5, 53.217675, -3.2), (71.5, 53.217675, 60)]],
    [[(71.5, -2.738835, 60), (71.5, -2.738835, -3.2), (29.45, -2.738835, -3.2), (29.45, -2.738835, 60)]],
    [[(65, -53.138835, 16.3), (45, -53.138835, 16.3), (45, -53.138835, 21.3), (65, -53.138835, 21.3)], [(29.45, -53.138835, 60), (29.45, -53.138835, -3.2), (71.5, -53.138835, -3.2), (71.5, -53.138835, 60)]],
    [[(71.5, -53.138835, -3.2), (29.45, -53.138835, -3.2), (29.45, -60.2, -3.2), (-29.45, -60.2, -3.2), (-29.45, 60.2, -3.2), (29.45, 60.2, -3.2), (29.45, 53.217675, -3.2), (71.5, 53.217675, -3.2), (71.5, 2.816712, -3.2), (29.45, 2.857126, -3.2), (29.45, -2.738835, -3.2), (71.5, -2.738835, -3.2)]],
    [[(29.45, 2.857126, 60), (29.45, 2.857126, -3.2), (71.5, 2.816712, -3.2), (71.5, 2.816712, 60)]],
    [[(45, 50.017675, 21.3), (65, 50.017675, 21.3), (65, 50.017675, 16.3), (45, 50.017675, 16.3)], [(29.45, 50.017675, 150.38517), (26.25, 50.017675, 150.38517), (26.25, 50.017675, 0), (71.499999, 50.017675, 0), (71.499999, 50.017675, 60), (29.45, 50.017675, 60)]],
    [[(26.25, 57, 150.38517), (26.25, 57, 0), (26.25, 50.017675, 0), (26.25, 50.017675, 150.38517)]],
    [[(-26.25, 57, 150.38517), (-26.25, 57, 0), (26.25, 57, 0), (26.25, 57, 150.38517)]],
    [[(-26.25, -57, 150.38517), (-26.25, -57, 0), (-26.25, 57, 0), (-26.25, 57, 150.38517)]],
    [[(26.25, -57, 150.38517), (26.25, -57, 0), (-26.25, -57, 0), (-26.25, -57, 150.38517)]],
    [[(26.25, -49.938835, 150.38517), (26.25, -49.938835, 0), (26.25, -57, 0), (26.25, -57, 150.38517)]],
    [[(71.5, -49.938835, 0), (71.5, -5.938835, 0), (26.25, -5.938835, 0), (26.25, 6.060203, 0), (71.499999, 6.016713, 0), (71.499999, 50.017675, 0), (26.25, 50.017675, 0), (26.25, 57, 0), (-26.25, 57, 0), (-26.25, -57, 0), (26.25, -57, 0), (26.25, -49.938835, 0)]],
    [[(29.45, -2.738835, 60), (29.45, -2.738835, -3.2), (29.45, 2.857126, -3.2), (29.45, 2.857126, 60)]],
    [[(29.45, -60.2, -3.2), (29.45, -53.138835, -3.2), (29.45, -53.138835, 60), (29.45, -49.938835, 60), (29.45, -49.938835, 150.38517), (29.45, -60.2, 150.38517)]],
    [[(-29.45, -60.2, 150.38517), (-29.45, -60.2, -3.2), (29.45, -60.2, -3.2), (29.45, -60.2, 150.38517)]],
    [[(-29.45, 60.2, 150.38517), (-29.45, 60.2, -3.2), (-29.45, -60.2, -3.2), (-29.45, -60.2, 150.38517)]],
    [[(29.45, 60.2, 150.38517), (29.45, 60.2, -3.2), (-29.45, 60.2, -3.2), (-29.45, 60.2, 150.38517)]],
]


def trsf_from(M):
    t = gp_Trsf()
    t.SetValues(M[0][0], M[0][1], M[0][2], M[0][3], M[1][0], M[1][1], M[1][2], M[1][3], M[2][0], M[2][1], M[2][2], M[2][3])
    return t


def moved(shape, M):
    return BRepBuilderAPI_Transform(shape, trsf_from(M), True).Shape()


def volume(shape):
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    return p.Mass()


def raw_bounds(shape):
    """Exact bounding box (xmin, ymin, zmin, xmax, ymax, zmax). Use this for frame maths, never the rounded one."""
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    return list(b.Get())


def solids_of(shape):
    out, ex = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        out.append(TopoDS.Solid_s(ex.Current()))
        ex.Next()
    return out


def compound(shapes):
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def chamfered_prism(z0, z1):
    h, c = MOT_W / 2, MOT_CHAMFER
    pts = [(-h + c, -h), (h - c, -h), (h, -h + c), (h, h - c), (h - c, h), (-h + c, h), (-h, h - c), (-h, -h + c)]
    poly = BRepBuilderAPI_MakePolygon()
    for x, y in pts:
        poly.Add(gp_Pnt(x, y, z0))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire()).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, z1 - z0)).Shape()


def build_motor():
    h = MOT_L - 16
    ax = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))
    ax_low = gp_Ax2(gp_Pnt(0, 0, -1), gp_Dir(0, 0, 1))
    boss = BRepPrimAPI_MakeCylinder(ax, PILOT_D / 2, PILOT_H).Shape()
    bore = BRepPrimAPI_MakeCylinder(ax_low, SHAFT_D / 2, PILOT_H + 2).Shape()
    ring = BRepAlgoAPI_Cut(boss, bore).Shape()          # the pilot is a ring the shaft passes through, so no two solids overlap
    return {
        'Motor rear cap': (chamfered_prism(-MOT_L, -MOT_L + 8), '#B9BFC5'),
        'Motor stack': (chamfered_prism(-MOT_L + 8, -MOT_L + 8 + h), '#2E3338'),
        'Motor front flange': (chamfered_prism(-8, 0), '#B9BFC5'),
        'Motor pilot boss': (ring, '#C9CED3'),
        'Motor shaft': (BRepPrimAPI_MakeCylinder(ax, SHAFT_D / 2, SHAFT_L).Shape(), '#D9DDE0'),
    }


def _vec_area(pts):
    """Newell's vector area of a polygon: its direction is the plane normal, its length twice the area."""
    n = [0.0, 0.0, 0.0]
    for i, p in enumerate(pts):
        q = pts[(i + 1) % len(pts)]
        n[0] += (p[1] - q[1]) * (p[2] + q[2])
        n[1] += (p[2] - q[2]) * (p[0] + q[0])
        n[2] += (p[0] - q[0]) * (p[1] + q[1])
    return n


def _polygon_wire(pts):
    mp = BRepBuilderAPI_MakePolygon()
    for x, y, z in pts:
        mp.Add(gp_Pnt(x, y, z))
    mp.Close()
    return mp.Wire()


def _planar_face(loops):
    loops = sorted(loops, key=lambda lp: -math.sqrt(sum(c * c for c in _vec_area(lp))))   # the biggest loop is the outer one
    n = _vec_area(loops[0])
    ln = math.sqrt(sum(c * c for c in n))
    if ln < 1e-9:
        raise SystemExit("degenerate face in FIXATION_FACES")
    # an explicit plane (not 'find the plane of the wire') because OpenCascade rejects some concave outlines otherwise
    fm = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*loops[0][0]), gp_Dir(n[0] / ln, n[1] / ln, n[2] / ln)), _polygon_wire(loops[0]), True)
    if not fm.IsDone():
        raise SystemExit("could not build a face of the Fixation")
    for hole in loops[1:]:
        fm.Add(_polygon_wire(hole))
    fix = ShapeFix_Face(fm.Face())
    fix.Perform()
    return fix.Face()


def fixation_from_faces(faces):
    sew = BRepBuilderAPI_Sewing(1e-4)
    for loops in faces:
        sew.Add(_planar_face(loops))
    sew.Perform()
    shells, ex = [], TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL)
    while ex.More():
        shells.append(TopoDS.Shell_s(ex.Current()))
        ex.Next()
    if len(shells) != 1 or sew.NbFreeEdges() or sew.NbMultipleEdges():
        raise SystemExit(f"the Fixation faces did not sew into one closed shell ({len(shells)} shells, {sew.NbFreeEdges()} free edges)")
    fix = ShapeFix_Solid(BRepBuilderAPI_MakeSolid(shells[0]).Solid())
    fix.Perform()
    return TopoDS.Solid_s(fix.Solid())


def build_fixation(step_path=None):
    if step_path:
        rd = STEPControl_Reader()
        if rd.ReadFile(step_path) != IFSelect_RetDone:
            raise SystemExit(f"cannot read {step_path}")
        rd.TransferRoots()
        found = solids_of(rd.OneShape())
        if len(found) != 1:
            raise SystemExit(f"{step_path} has {len(found)} solids, expected exactly one (the Fixation)")
        return found[0]
    original = fixation_from_faces(FIXATION_FACES)
    # Remove only the narrow triangular upright above the arm wall. Its section is
    # X 26.25..29.45, Y 6.057128..6.060203, Z 60..147.18517 (about 0.429 mm^3).
    # The cutter overhangs this section slightly but stops exactly at the wall top;
    # the surrounding walls, channel below Z=60, and motor/slide parts are untouched.
    cutter = BRepPrimAPI_MakeBox(gp_Pnt(26.24, 6.05, 60), 3.22, 0.03, 90).Shape()
    cut = BRepAlgoAPI_Cut(original, cutter)
    if not cut.IsDone():
        raise SystemExit("could not trim the unwanted Fixation upright")
    cut.SimplifyResult()
    found = solids_of(cut.Shape())
    if len(found) != 1:
        raise SystemExit(f"trimmed Fixation has {len(found)} solids, expected one")
    return found[0]


def fuse_all(shapes, unify=False):
    """Union of several shapes. unify=True also merges coplanar faces, which is fine for plain prisms but opens cracks in
    the vendor model's small fillets (the mesh of the merged faces no longer matches along the fillet edges), so it is
    off by default."""
    out = None
    for s in shapes:
        out = s if out is None else BRepAlgoAPI_Fuse(out, s).Shape()
    if not unify:
        return out
    u = ShapeUpgrade_UnifySameDomain(out, True, True, True)
    u.Build()
    return u.Shape()


def srgb(hexcol):
    h = hexcol.lstrip('#')
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return Quantity_Color(r, g, b, _TOC)


class StepDoc:
    def __init__(self):
        self.app = XCAFApp_Application.GetApplication_s()
        self.doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
        self.app.InitDocument(self.doc)
        self.shapes = XCAFDoc_DocumentTool.ShapeTool_s(self.doc.Main())
        self.colors = XCAFDoc_DocumentTool.ColorTool_s(self.doc.Main())
        self.shapes.SetAutoNaming_s(False)

    @staticmethod
    def name(label, text):
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(text))

    def solid(self, name, shape, color):
        lab = self.shapes.AddShape(shape, False)
        self.name(lab, name)
        self.colors.SetColor(lab, srgb(color), XCAFDoc_ColorGen)
        return lab

    def group(self, name, items):
        """An assembly of unlocated solids. items: [(name, shape, hex colour)]."""
        asm = self.shapes.NewShape()
        self.name(asm, name)
        for nm, shp, col in items:
            comp = self.shapes.AddComponent(asm, self.solid(nm, shp, col), TopLoc_Location())
            self.name(comp, nm)
        return asm

    def add(self, parent, child, M, name):
        loc = TopLoc_Location() if M is None else TopLoc_Location(trsf_from(M))
        comp = self.shapes.AddComponent(parent, child, loc)
        self.name(comp, name)
        return comp

    def write(self, path):
        Interface_Static.SetCVal_s("write.step.schema", "AP214IS")
        Interface_Static.SetCVal_s("write.step.unit", "MM")
        self.shapes.UpdateAssemblies()
        w = STEPCAFControl_Writer()
        w.SetColorMode(True)
        w.SetNameMode(True)
        w.SetLayerMode(False)
        w.SetPropsMode(False)
        if not w.Transfer(self.doc, STEPControl_AsIs):
            raise SystemExit(f"STEP transfer failed for {path}")
        if w.Write(path) != IFSelect_RetDone:
            raise SystemExit(f"STEP write failed for {path}")


def write_stl(shape, path, lin=0.05, ang=0.35):
    BRepMesh_IncrementalMesh(shape, lin, False, ang, True)
    w = StlAPI_Writer()
    w.ASCIIMode = False
    if not w.Write(shape, path):
        raise SystemExit(f"STL write failed for {path}")
