"""
build_nima_blender_fresh.py

Fresh Blender Python builder for the NIMA Phase II Tyler Prove-Out Facility
interior walkthrough blockout.

Produces a clean, lightweight, 1:1 scale interior model for export to
FBX / Unity / Spatial.

Run locally:

    "C:\\Program Files\\Blender Foundation\\Blender 4.3\\blender.exe" \
        --factory-startup --python build_nima_blender_fresh.py -- \
        nima_schedule_locked4c.json

The trailing JSON arg is optional. If absent, the script falls back to the
xlsx workbook (read-only) and finally to embedded verified geometry for the
elements that are pinned by the spec (F2 overlook polygon, pallet/grinder
stack). It does NOT parse SVG pixels and does NOT modify the workbook.
"""

import os
import sys
import math
import json
import time
import traceback
from pathlib import Path

# =============================================================================
# TOP-LEVEL TOGGLES
# =============================================================================
DEBUG_MODE = False
BUILD_ROOF_REFERENCE = True
BUILD_NAV_TARGET_MARKERS = False
BUILD_F2_OVERLOOK_GLASS = True
BUILD_HIGHBAY_WALLS = True
BUILD_LOCAL_STORAGE_STACK = True
EXPORT_FBX = True
EXPORT_BLEND = True

# =============================================================================
# CONSTANTS
# =============================================================================
GRID_TO_METERS = 2.4384  # 1 grid = 8 ft = 2.4384 m

F1_BASE_Z = 0.00
F1_TOP_Z = 0.10
F2_BASE_Z = 3.09
F2_TOP_Z = 3.39
HIGHBAY_BASE_Z = 0.00
HIGHBAY_TOP_Z = 10.31

GLASS_BASE_Z = 3.39
GLASS_TOP_Z = 6.438          # 3.048 m / 10 ft tall
GLASS_THICKNESS = 0.05

WALL_THICKNESS_HIGHBAY = 0.20
WALL_THICKNESS_LOCAL = 0.10

ROOF_BASE_Z = 10.31
ROOF_TOP_Z = 10.41

# F2 overlook polygon — verified grid coordinates from the spec.
# DO NOT alter. Source-of-truth for the overlook glass path.
F2_OVERLOOK_GRID = {
    "NE": (-3.5425804,           2.32234629),
    "NW": (-5.9055563,           2.32248083),
    "SW": (-6.4485403,          -1.0574465),
    "SE": (-4.13278622359747,   -2.06928561818916),
}

# Glass goes ONLY on these edges. SE->SW and NW->SW remain open.
F2_OVERLOOK_GLASS_EDGES = [("NE", "SE"), ("NW", "NE")]
F2_OVERLOOK_OPEN_EDGES  = [("SE", "SW"), ("NW", "SW")]

# Pallet / Grinder / GRND-RECYC local footprint (meters, accepted as-is).
PALLET_GRINDER_M = {
    "NW": (-0.447867617, -4.604466568),
    "NE": ( 1.513520786, -4.939459169),
    "SE": ( 0.995156733, -7.840710346),
    "SW": (-0.973362034, -7.502892506),
}

# Stacked-element heights (meters).
GRND_RECYC_BASE_Z = 0.10
GRND_RECYC_TOP_Z  = 1.80   # cage volume
PALLET_BASE_Z     = 1.95   # separator plate above cage
PALLET_TOP_Z      = 3.00   # upper pallet/storage stack

# =============================================================================
# UTILITIES
# =============================================================================
def grid_to_m(pt):
    return (pt[0] * GRID_TO_METERS, pt[1] * GRID_TO_METERS)

def f2_overlook_meters():
    return {k: grid_to_m(v) for k, v in F2_OVERLOOK_GRID.items()}

def poly_centroid(pts):
    n = len(pts)
    return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)

def midpoint(a, b):
    return ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5)

def segments_cross_2d(a1, a2, b1, b2):
    """Return True if segment a1-a2 strictly crosses b1-b2 in plan view."""
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    d1 = cross(b1, b2, a1)
    d2 = cross(b1, b2, a2)
    d3 = cross(a1, a2, b1)
    d4 = cross(a1, a2, b2)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and \
       ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        return True
    return False

# =============================================================================
# DATA INGEST: JSON > XLSX > EMBEDDED FALLBACK
# =============================================================================
def load_schedule(json_path, xlsx_path, log):
    """
    Returns a dict:
        {
          'F1_SLAB':       [(x,y), ...]  # meters
          'F2_SLAB':       [(x,y), ...]
          'F2_STAIR_CUT':  [(x,y), ...]  (or None)
          'HIGHBAY':       [(x,y), ...]
          'ROOF':          [(x,y), ...]  (or None)
          'OVERLOOK':      {NE,NW,SW,SE -> (x,y)}  meters
          'PALLET_STACK':  {NW,NE,SE,SW -> (x,y)}  meters
          'source':        'json' | 'xlsx' | 'embedded'
        }
    """
    out = {
        "F1_SLAB": None,
        "F2_SLAB": None,
        "F2_STAIR_CUT": None,
        "HIGHBAY": None,
        "ROOF": None,
        "OVERLOOK": f2_overlook_meters(),
        "PALLET_STACK": dict(PALLET_GRINDER_M),
        "source": "embedded",
    }

    # --- JSON ---
    if json_path and Path(json_path).is_file():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for key in ("F1_SLAB", "F2_SLAB", "F2_STAIR_CUT", "HIGHBAY", "ROOF"):
                if key in data and data[key]:
                    out[key] = [(float(p[0]), float(p[1])) for p in data[key]]
            if "OVERLOOK" in data:
                # Spec pins the overlook polygon. Accept JSON only if it
                # matches the verified values within 1 mm; otherwise keep
                # the verified embedded polygon.
                ok = True
                v_m = f2_overlook_meters()
                for k in ("NE", "NW", "SW", "SE"):
                    if k not in data["OVERLOOK"]:
                        ok = False
                        break
                    px, py = data["OVERLOOK"][k]
                    vx, vy = v_m[k]
                    if abs(px - vx) > 0.001 or abs(py - vy) > 0.001:
                        ok = False
                        break
                if not ok:
                    log.append("WARN: JSON OVERLOOK differs from verified spec; using verified embedded polygon.")
            out["source"] = "json"
            log.append(f"Loaded schedule from JSON: {json_path}")
            return out
        except Exception as e:
            log.append(f"WARN: failed to read JSON {json_path}: {e}")

    # --- XLSX (read-only, never modified) ---
    if xlsx_path and Path(xlsx_path).is_file():
        try:
            import openpyxl  # type: ignore
            wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
            log.append(f"Opened workbook (read-only): {xlsx_path}")
            # We deliberately do NOT attempt a generic schedule parse here.
            # The xlsx is the human-edited source-of-truth; if the JSON
            # extract is missing, callers should regenerate the JSON via
            # their normal pipeline. We continue with embedded fallback.
            wb.close()
            log.append("INFO: xlsx present but no in-script extractor; using embedded geometry.")
        except ImportError:
            log.append("INFO: openpyxl not available; skipping xlsx read.")
        except Exception as e:
            log.append(f"WARN: failed to read xlsx {xlsx_path}: {e}")

    # --- EMBEDDED FALLBACK ---
    # Build conservative interior rectangles that contain the verified
    # overlook polygon and the pallet/grinder stack. These are interior
    # blockout proxies only (no exterior, no sitework).
    ov = out["OVERLOOK"]
    ovx = [p[0] for p in ov.values()]
    ovy = [p[1] for p in ov.values()]
    px = [p[0] for p in out["PALLET_STACK"].values()]
    py_ = [p[1] for p in out["PALLET_STACK"].values()]

    # Building interior bounds: extend east/south to include high-bay floor
    # and the pallet/grinder stack; extend west/north a small margin past
    # the overlook.
    margin = 0.5
    bx_min = min(min(ovx), min(px)) - margin
    bx_max = max(max(ovx), max(px)) + 6.0   # high-bay extends east of overlook
    by_min = min(min(ovy), min(py_)) - margin
    by_max = max(max(ovy), max(py_)) + margin

    # F1 slab and high-bay share the building rectangle in this fallback.
    rect = [(bx_min, by_min), (bx_max, by_min),
            (bx_max, by_max), (bx_min, by_max)]
    out["F1_SLAB"] = rect
    out["HIGHBAY"] = rect
    out["ROOF"]    = rect

    # F2 slab: a rectangle covering the overlook plus a corridor east into
    # the building so there's a real second floor with a stair cutout.
    f2_x_min = min(ovx) - 0.2
    f2_x_max = max(ovx) + 4.0
    f2_y_min = min(ovy) - 0.2
    f2_y_max = max(ovy) + 0.2
    out["F2_SLAB"] = [(f2_x_min, f2_y_min), (f2_x_max, f2_y_min),
                     (f2_x_max, f2_y_max), (f2_x_min, f2_y_max)]

    # F2 stair / import cutout: placed on the F2 slab east of the overlook
    # SE->SW edge so the open SE->SW edge is the natural outlet from the
    # second floor. The cutter is offset along the outward normal of the
    # SE->SW edge so the route line (stair centroid -> SE->SW midpoint)
    # has real length and the blocker check is meaningful.
    se = ov["SE"]; sw = ov["SW"]
    se_sw_mid = midpoint(se, sw)
    # Outward normal from overlook centroid through SE->SW midpoint.
    ov_centroid = poly_centroid(list(ov.values()))
    nx = se_sw_mid[0] - ov_centroid[0]
    ny = se_sw_mid[1] - ov_centroid[1]
    nlen = math.hypot(nx, ny) or 1.0
    nx /= nlen; ny /= nlen
    cw = 1.4   # cutout half-width
    offset = 3.0  # meters east of the SE->SW edge, into the F2 slab
    cx = se_sw_mid[0] + nx * offset
    cy = se_sw_mid[1] + ny * offset
    out["F2_STAIR_CUT"] = [
        (cx - cw, cy - cw),
        (cx + cw, cy - cw),
        (cx + cw, cy + cw),
        (cx - cw, cy + cw),
    ]

    log.append("Using embedded fallback rectangles for F1/F2/HIGHBAY/ROOF "
               "(no JSON or extractor available). Overlook + pallet stack "
               "polygons are the verified spec values.")
    return out

# =============================================================================
# BLENDER BUILD
# =============================================================================
def run_blender_build(args):
    import bpy
    import bmesh
    from mathutils import Vector

    log = []
    started = time.time()

    # Resolve inputs.
    here = Path(__file__).parent.resolve()
    json_arg = None
    if "--" in sys.argv:
        idx = sys.argv.index("--")
        rest = sys.argv[idx + 1:]
        if rest:
            json_arg = rest[0]
    json_path = json_arg or str(here / "nima_schedule_locked4c.json")
    xlsx_path = str(here / "NIMA_Phase2_Master_Schedule_LOCKED-4C_DRAFT_review_patch.xlsx")

    schedule = load_schedule(json_path, xlsx_path, log)

    # ---- Reset scene ----
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1.0

    # ---- Collections ----
    def make_coll(name, parent=None):
        c = bpy.data.collections.new(name)
        (parent or scene.collection).children.link(c)
        return c

    col_root      = make_coll("NIMA_Interior_Blockout")
    col_slabs     = make_coll("Slabs", col_root)
    col_walls     = make_coll("Walls", col_root)
    col_glass     = make_coll("Glass", col_root)
    col_local     = make_coll("LocalStorage", col_root)
    col_roof      = make_coll("Roof", col_root)
    col_debug     = make_coll("Debug", col_root)
    col_debug.hide_viewport = not DEBUG_MODE
    col_debug.hide_render = not DEBUG_MODE

    # ---- Materials ----
    def make_mat(name, rgba, alpha=1.0, blend="OPAQUE", shadow="OPAQUE"):
        m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
        m.use_nodes = True
        nt = m.node_tree
        bsdf = nt.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = rgba
            if "Alpha" in bsdf.inputs:
                bsdf.inputs["Alpha"].default_value = alpha
            if "Roughness" in bsdf.inputs:
                bsdf.inputs["Roughness"].default_value = 0.5
            if "Transmission Weight" in bsdf.inputs:
                bsdf.inputs["Transmission Weight"].default_value = 0.0
        m.blend_method = blend
        try:
            m.shadow_method = shadow
        except Exception:
            pass
        return m

    mat_slab    = make_mat("MAT_Slab",    (0.78, 0.78, 0.80, 1.0), 1.0)
    mat_hb_wall = make_mat("MAT_Highbay", (0.85, 0.85, 0.88, 1.0), 1.0)
    mat_glass   = make_mat("MAT_Glass",   (0.55, 0.75, 0.95, 0.30), 0.30, "BLEND", "NONE")
    mat_cage    = make_mat("MAT_Cage",    (0.60, 0.55, 0.45, 0.55), 0.55, "BLEND", "NONE")
    mat_pallet  = make_mat("MAT_Pallet",  (0.70, 0.50, 0.30, 1.0), 1.0)
    mat_plate   = make_mat("MAT_Plate",   (0.55, 0.55, 0.58, 1.0), 1.0)
    mat_roof    = make_mat("MAT_Roof",    (0.90, 0.92, 0.95, 0.20), 0.20, "BLEND", "NONE")
    mat_debug   = make_mat("MAT_Debug",   (1.00, 0.10, 0.50, 1.0), 1.0)

    # ---- Mesh helpers ----
    def recalc_normals_outside(obj):
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(obj.data)
        bm.free()

    def add_extruded_polygon(name, pts2d, z_base, z_top, mat, coll):
        if not pts2d or len(pts2d) < 3:
            return None
        mesh = bpy.data.meshes.new(name)
        bm = bmesh.new()
        bottom = [bm.verts.new((x, y, z_base)) for (x, y) in pts2d]
        bm.faces.new(bottom)
        bmesh.ops.translate(bm, verts=[], vec=(0, 0, 0))  # no-op
        # Extrude
        ret = bmesh.ops.extrude_face_region(bm, geom=bm.faces[:])
        translate_verts = [v for v in ret["geom"] if isinstance(v, bmesh.types.BMVert)]
        bmesh.ops.translate(bm, verts=translate_verts, vec=(0, 0, z_top - z_base))
        bm.normal_update()
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()
        obj = bpy.data.objects.new(name, mesh)
        coll.objects.link(obj)
        if mat:
            obj.data.materials.append(mat)
        return obj

    def add_box(name, x_min, x_max, y_min, y_max, z_base, z_top, mat, coll):
        pts = [(x_min, y_min), (x_max, y_min), (x_max, y_max), (x_min, y_max)]
        return add_extruded_polygon(name, pts, z_base, z_top, mat, coll)

    def add_wall_segment(name, p_a, p_b, z_base, z_top, thickness, mat, coll):
        """
        Build a wall as a true 3D solid: a thin extruded prism centered on
        the segment a->b, oriented with its thin axis perpendicular to the
        segment in plan.
        """
        ax, ay = p_a; bx, by = p_b
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return None
        nx, ny = -dy / length, dx / length  # perpendicular (left-hand)
        ox, oy = nx * (thickness * 0.5), ny * (thickness * 0.5)
        pts = [
            (ax - ox, ay - oy),
            (bx - ox, by - oy),
            (bx + ox, by + oy),
            (ax + ox, ay + oy),
        ]
        return add_extruded_polygon(name, pts, z_base, z_top, mat, coll)

    def boolean_difference(target, cutter):
        """Apply a boolean difference modifier and remove the cutter."""
        mod = target.modifiers.new(name="StairCut", type="BOOLEAN")
        mod.operation = "DIFFERENCE"
        try:
            mod.solver = "EXACT"
        except Exception:
            pass
        mod.object = cutter
        # Apply via context override (Blender 3.x/4.x compatible).
        bpy.context.view_layer.objects.active = target
        try:
            bpy.ops.object.modifier_apply({"object": target}, modifier=mod.name)
        except TypeError:
            with bpy.context.temp_override(object=target, active_object=target,
                                           selected_objects=[target],
                                           selected_editable_objects=[target]):
                bpy.ops.object.modifier_apply(modifier=mod.name)
        # Hide and remove cutter — never export it.
        bpy.data.objects.remove(cutter, do_unlink=True)

    # =========================================================================
    # 1. F1 SLAB
    # =========================================================================
    f1_obj = add_extruded_polygon(
        "F1_SLAB_POLYGON_ACCEPTED",
        schedule["F1_SLAB"], F1_BASE_Z, F1_TOP_Z, mat_slab, col_slabs,
    )
    if f1_obj:
        recalc_normals_outside(f1_obj)
        log.append("Built F1 slab.")
    else:
        log.append("WARN: F1 slab not built.")

    # =========================================================================
    # 2. F2 SLAB + 3. STAIR CUTOUT
    # =========================================================================
    f2_obj = add_extruded_polygon(
        "F2_SLAB_POLYGON_ACCEPTED",
        schedule["F2_SLAB"], F2_BASE_Z, F2_TOP_Z, mat_slab, col_slabs,
    )
    cutter_built = False
    cutter_removed = False
    if f2_obj:
        recalc_normals_outside(f2_obj)
        log.append("Built F2 slab.")
        cut_poly = schedule.get("F2_STAIR_CUT")
        if cut_poly and len(cut_poly) >= 3:
            cutter = add_extruded_polygon(
                "F2_STAIR_OPENING_CUTTER_TEMP",
                cut_poly,
                F2_BASE_Z - 0.05,
                F2_TOP_Z + 0.05,
                mat_debug,
                col_debug,
            )
            if cutter:
                cutter_built = True
                try:
                    boolean_difference(f2_obj, cutter)
                    cutter_removed = True
                    recalc_normals_outside(f2_obj)
                    log.append("Applied F2 stair/import boolean cutout and removed cutter.")
                except Exception as e:
                    log.append(f"ERROR: F2 stair boolean failed: {e}")
        else:
            log.append("INFO: no F2 stair cutout polygon supplied; skipping.")
    else:
        log.append("WARN: F2 slab not built.")

    # =========================================================================
    # 4. HIGH-BAY PERIMETER WALLS (no duplicate floor)
    # =========================================================================
    highbay_walls_built = 0
    highbay_walls_skipped = 0
    if BUILD_HIGHBAY_WALLS and schedule.get("HIGHBAY"):
        hb = schedule["HIGHBAY"]
        n = len(hb)
        for i in range(n):
            a = hb[i]
            b = hb[(i + 1) % n]
            seg_name = f"HIGHBAY_WALL_{i:02d}"
            obj = add_wall_segment(
                seg_name, a, b,
                HIGHBAY_BASE_Z, HIGHBAY_TOP_Z,
                WALL_THICKNESS_HIGHBAY,
                mat_hb_wall, col_walls,
            )
            if obj:
                recalc_normals_outside(obj)
                highbay_walls_built += 1
            else:
                highbay_walls_skipped += 1
        log.append(f"Built high-bay perimeter walls: {highbay_walls_built} segments "
                   f"(no duplicate floor; F1 slab supplies the floor).")
    else:
        log.append("INFO: high-bay walls disabled or no footprint.")

    # High-bay / F2 overlook interface — conservative behavior:
    # We do NOT auto-cut a high-bay wall opening here; if a dedicated
    # accepted opening row is needed it must be supplied as an explicit
    # cutout polygon. Log this so it's tracked.
    log.append("High-bay/F2 overlook interface: conservative. No automatic "
               "wall opening cut. A dedicated accepted opening row is needed "
               "if the overlook interface is closer than 0.75 m to a high-bay wall.")

    # =========================================================================
    # 5. F2 OVERLOOK GLASS
    # =========================================================================
    glass_built_edges = []
    glass_skipped_edges = []
    blocker_skipped_segments = []

    ov_m = schedule["OVERLOOK"]
    # Route blocker check geometry.
    cut_poly = schedule.get("F2_STAIR_CUT")
    cut_centroid = poly_centroid(cut_poly) if cut_poly else None
    se_sw_mid = midpoint(ov_m["SE"], ov_m["SW"])

    if BUILD_F2_OVERLOOK_GLASS:
        for (a_key, b_key) in F2_OVERLOOK_GLASS_EDGES:
            a = ov_m[a_key]
            b = ov_m[b_key]
            # Route blocker test: does this glass segment cross the
            # stair-centroid -> SE->SW-midpoint line in plan?
            blocks = False
            if cut_centroid is not None:
                blocks = segments_cross_2d(a, b, cut_centroid, se_sw_mid)
            if blocks:
                blocker_skipped_segments.append(f"{a_key}->{b_key}")
                glass_skipped_edges.append(f"{a_key}->{b_key}")
                log.append(f"WARN: glass {a_key}->{b_key} would block "
                           f"stair->overlook route; skipped.")
                continue
            obj = add_wall_segment(
                f"F2_OVERLOOK_GLASS_{a_key}_{b_key}",
                a, b, GLASS_BASE_Z, GLASS_TOP_Z,
                GLASS_THICKNESS, mat_glass, col_glass,
            )
            if obj:
                recalc_normals_outside(obj)
                glass_built_edges.append(f"{a_key}->{b_key}")
            else:
                glass_skipped_edges.append(f"{a_key}->{b_key}")
        log.append(f"F2 overlook glass built on: {glass_built_edges}")
        log.append(f"F2 overlook open edges (no glass): {[f'{a}->{b}' for a,b in F2_OVERLOOK_OPEN_EDGES]}")
    else:
        log.append("INFO: F2 overlook glass disabled.")

    # =========================================================================
    # 6. PALLET / GRINDER / GRND-RECYC STACK
    # =========================================================================
    if BUILD_LOCAL_STORAGE_STACK:
        pg = schedule["PALLET_STACK"]
        # Use polygon order NW, NE, SE, SW (CCW in plan after sign flip).
        poly = [pg["NW"], pg["NE"], pg["SE"], pg["SW"]]
        # Lower GRND-RECYC cage (semi-transparent).
        cage = add_extruded_polygon(
            "GRND_RECYC_CAGE", poly,
            GRND_RECYC_BASE_Z, GRND_RECYC_TOP_Z, mat_cage, col_local,
        )
        if cage: recalc_normals_outside(cage)
        # Separator plate.
        plate = add_extruded_polygon(
            "PALLET_SEPARATOR_PLATE", poly,
            GRND_RECYC_TOP_Z + 0.05, GRND_RECYC_TOP_Z + 0.10,
            mat_plate, col_local,
        )
        if plate: recalc_normals_outside(plate)
        # Upper pallet/storage stack.
        pallet = add_extruded_polygon(
            "PALLET_UPPER_STACK", poly,
            PALLET_BASE_Z, PALLET_TOP_Z, mat_pallet, col_local,
        )
        if pallet: recalc_normals_outside(pallet)
        log.append("Built pallet/grinder/GRND-RECYC stack (cage + plate + pallet).")
    else:
        log.append("INFO: local storage stack disabled.")

    # =========================================================================
    # 7. ROOF (translucent reference)
    # =========================================================================
    roof_built = False
    if BUILD_ROOF_REFERENCE and schedule.get("ROOF"):
        roof = add_extruded_polygon(
            "ROOF_REFERENCE",
            schedule["ROOF"], ROOF_BASE_Z, ROOF_TOP_Z, mat_roof, col_roof,
        )
        if roof:
            recalc_normals_outside(roof)
            roof_built = True
            log.append("Built translucent roof reference.")
    if not roof_built:
        log.append("INFO: roof reference not built.")

    # =========================================================================
    # 8. NAV TARGET MARKERS (debug only)
    # =========================================================================
    if BUILD_NAV_TARGET_MARKERS and DEBUG_MODE:
        log.append("INFO: nav target markers requested but no targets are "
                   "ingested in this fresh build (debug only).")

    # =========================================================================
    # ROUTE / BLOCKER CHECK SUMMARY
    # =========================================================================
    route_ok = (cut_centroid is not None) and (len(blocker_skipped_segments) == 0)
    log.append(f"Route check: stair centroid -> SE->SW midpoint "
               f"{'CLEAR' if route_ok else 'NEEDS REVIEW'}.")
    log.append(f"Blocker-skipped segments: {blocker_skipped_segments}")

    # =========================================================================
    # EXPORT
    # =========================================================================
    out_dir = here
    blend_path = str(out_dir / "NIMA_Phase2_Interior_Blockout_fresh.blend")
    fbx_path   = str(out_dir / "NIMA_Phase2_Interior_Blockout_fresh.fbx")

    # Make sure debug collection is excluded from export if not in debug mode.
    if not DEBUG_MODE:
        col_debug.hide_viewport = True
        col_debug.hide_render = True

    blend_saved = False
    fbx_saved = False

    if EXPORT_BLEND:
        try:
            bpy.ops.wm.save_as_mainfile(filepath=blend_path)
            blend_saved = True
            log.append(f"Saved .blend: {blend_path}")
        except Exception as e:
            log.append(f"ERROR: .blend save failed: {e}")

    if EXPORT_FBX:
        try:
            # Select only exportable objects (skip Debug collection).
            bpy.ops.object.select_all(action="DESELECT")
            export_objs = []
            for c in (col_slabs, col_walls, col_glass, col_local, col_roof):
                for o in c.objects:
                    o.select_set(True)
                    export_objs.append(o)
            bpy.ops.export_scene.fbx(
                filepath=fbx_path,
                use_selection=True,
                global_scale=1.0,
                apply_unit_scale=True,
                bake_space_transform=False,
                object_types={"MESH"},
                mesh_smooth_type="FACE",
                use_mesh_modifiers=True,
            )
            fbx_saved = True
            log.append(f"Exported FBX: {fbx_path} ({len(export_objs)} objects)")
        except Exception as e:
            log.append(f"ERROR: FBX export failed: {e}")

    # =========================================================================
    # REPORT
    # =========================================================================
    elapsed = time.time() - started
    report_path = out_dir / "nima_blender_build_report_fresh.txt"
    lines = []
    lines.append("NIMA Phase II — Interior Blockout (fresh) build report")
    lines.append("=" * 60)
    lines.append(f"Source: {schedule['source']}")
    lines.append(f"JSON path tried: {json_path}")
    lines.append(f"XLSX path tried: {xlsx_path}")
    lines.append("")
    lines.append("Slabs:")
    lines.append(f"  F1 slab built: {bool(f1_obj)}  Z=[{F1_BASE_Z}, {F1_TOP_Z}]")
    lines.append(f"  F2 slab built: {bool(f2_obj)}  Z=[{F2_BASE_Z}, {F2_TOP_Z}]")
    lines.append(f"  F2 stair cutout — cutter built: {cutter_built}, removed: {cutter_removed}")
    lines.append("")
    lines.append("High-bay:")
    lines.append(f"  Wall segments built: {highbay_walls_built}")
    lines.append(f"  Wall segments skipped: {highbay_walls_skipped}")
    lines.append(f"  Z=[{HIGHBAY_BASE_Z}, {HIGHBAY_TOP_Z}]  (walls only; no duplicate floor)")
    lines.append("  High-bay floor sourced from F1 slab.")
    lines.append("  High-bay/F2 overlook interface: conservative; no auto opening cut.")
    lines.append("")
    lines.append("F2 overlook glass:")
    lines.append(f"  Built edges: {glass_built_edges}")
    lines.append(f"  Open edges (no glass): {[f'{a}->{b}' for a,b in F2_OVERLOOK_OPEN_EDGES]}")
    lines.append(f"  SE->SW left open: {'YES' if not any('SE->SW' in e or 'SW->SE' in e for e in glass_built_edges) else 'NO'}")
    lines.append(f"  NW->SW left open: {'YES' if not any('NW->SW' in e or 'SW->NW' in e for e in glass_built_edges) else 'NO'}")
    lines.append(f"  Glass Z=[{GLASS_BASE_Z}, {GLASS_TOP_Z}], thickness={GLASS_THICKNESS}, alpha=0.30")
    lines.append("")
    lines.append("Stair-to-overlook route blocker check:")
    lines.append(f"  Result: {'CLEAR' if route_ok else 'NEEDS REVIEW'}")
    lines.append(f"  Skipped segments due to blocker: {blocker_skipped_segments}")
    lines.append("")
    lines.append("Local storage stack:")
    lines.append(f"  GRND-RECYC cage Z=[{GRND_RECYC_BASE_Z}, {GRND_RECYC_TOP_Z}]")
    lines.append(f"  Pallet upper stack Z=[{PALLET_BASE_Z}, {PALLET_TOP_Z}]")
    lines.append("")
    lines.append("Roof reference:")
    lines.append(f"  Built: {roof_built}  alpha=0.20  blend=BLEND  shadow=NONE")
    lines.append("")
    lines.append("Material alphas:")
    lines.append("  Slab=1.0  Highbay=1.0  Glass=0.30  Cage=0.55  Pallet=1.0  Plate=1.0  Roof=0.20")
    lines.append("Normals: recalculated outside on all generated meshes.")
    lines.append("")
    lines.append("Export:")
    lines.append(f"  .blend saved: {blend_saved}  -> {blend_path if blend_saved else '(not written)'}")
    lines.append(f"  .fbx saved:   {fbx_saved}    -> {fbx_path if fbx_saved else '(not written)'}")
    lines.append(f"Build time: {elapsed:.2f}s")
    lines.append("")
    lines.append("Log:")
    for entry in log:
        lines.append(f"  - {entry}")

    report_text = "\n".join(lines) + "\n"
    try:
        report_path.write_text(report_text, encoding="utf-8")
        print(report_text)
        print(f"Report: {report_path}")
    except Exception as e:
        print(f"Failed to write report: {e}")
        print(report_text)

# =============================================================================
# ENTRY POINT
# =============================================================================
def main():
    try:
        import bpy  # noqa: F401
    except ImportError:
        print("This script must be run inside Blender. Example:")
        print('  "C:\\Program Files\\Blender Foundation\\Blender 4.3\\blender.exe" '
              '--factory-startup --python build_nima_blender_fresh.py -- '
              'nima_schedule_locked4c.json')
        sys.exit(1)
    try:
        run_blender_build(sys.argv)
    except Exception:
        traceback.print_exc()
        sys.exit(2)

if __name__ == "__main__":
    main()
