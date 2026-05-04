# NIMA Phase II — Interior Blockout (fresh build) — Run

Fresh, focused Blender Python builder for the Tyler Prove-Out Facility
interior walkthrough blockout. 1:1 scale, meters, ready for FBX → Unity / Spatial.

## What it builds

- F1 slab (Z = 0.00 → 0.10 m)
- F2 slab (Z = 3.09 → 3.39 m) with stair / import boolean cutout
- High-bay perimeter walls only (Z = 0.00 → 10.31 m, no duplicate floor)
- F2 overlook glass on **NE→SE** and **NW→NE** only
- F2 overlook **SE→SW** and **NW→SW** left **open** for circulation
- Pallet / Grinder / GRND-RECYC stack (cage + plate + pallet)
- Translucent roof reference (alpha 0.20, no shadow)
- Stair-to-overlook route blocker check

## What it deliberately does NOT build

Doors, door slabs, door markers, window markers, generated stair treads /
risers / landings, reception, counters, furniture, sitework, roads,
parking, sidewalks, terrain, landscaping, broad-bbox shell walls,
roof-projected walls, exposed boolean cutter boxes.

## Source priority

1. `nima_schedule_locked4c.json` (preferred, if present)
2. `NIMA_Phase2_Master_Schedule_LOCKED-4C_DRAFT_review_patch.xlsx`
   (read-only fallback; never modified by this script)
3. Embedded verified geometry (F2 overlook polygon and pallet/grinder
   stack are pinned to the spec values; F1 / F2 / high-bay use
   conservative interior rectangles that contain those polygons)

The script does **not** parse SVG pixels and does **not** infer
architecture from broad bounding boxes.

## Local run

Windows:

```
"C:\Program Files\Blender Foundation\Blender 4.3\blender.exe" ^
    --factory-startup --python build_nima_blender_fresh.py -- ^
    nima_schedule_locked4c.json
```

macOS / Linux:

```
/Applications/Blender.app/Contents/MacOS/Blender \
    --factory-startup --python build_nima_blender_fresh.py -- \
    nima_schedule_locked4c.json
```

The trailing JSON arg is optional; if omitted, the script falls back to
the xlsx (read-only) and then to embedded verified geometry.

## Outputs

Written next to the script:

- `NIMA_Phase2_Interior_Blockout_fresh.blend`
- `NIMA_Phase2_Interior_Blockout_fresh.fbx`
- `nima_blender_build_report_fresh.txt`

The build report enumerates everything required by the spec: slabs built,
walls built, F2 stair cutout boolean status, cutters created and removed,
overlook glass edges built, overlook open edges (SE→SW and NW→SW
confirmation), route blocker check result, high-bay wall-only behavior,
roof status, material alphas, normal recalculation status, and warnings.

## Top-level toggles (edit in the .py)

```
DEBUG_MODE                  = False
BUILD_ROOF_REFERENCE        = True
BUILD_NAV_TARGET_MARKERS    = False
BUILD_F2_OVERLOOK_GLASS     = True
BUILD_HIGHBAY_WALLS         = True
BUILD_LOCAL_STORAGE_STACK   = True
EXPORT_FBX                  = True
EXPORT_BLEND                = True
```
