"""Pure-Python checks of the DSON layer against a real library (no Blender needed).

    LAYFIGURE_LIBRARY=/path/to/library python3 -I tests/test_dson.py

Some checks need a product of a certain make, named by its library path; without it they are skipped:
LAYFIGURE_TEST_OUTFIT (Genesis 8 Male, several garments in one .duf and a piece on a Rigid Follow Node),
LAYFIGURE_TEST_GLOVES (gloves for Genesis 8 Male), LAYFIGURE_TEST_GEOMETRY (see own_geometry).
"""
import importlib.util
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "layfigure", "dson")


def _load_pkg():
    # Import layfigure.dson without importing layfigure/__init__ (which needs bpy).
    spec = importlib.util.spec_from_file_location(
        "lf_dson", os.path.join(PKG, "__init__.py"), submodule_search_locations=[PKG])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lf_dson"] = mod
    spec.loader.exec_module(mod)
    import lf_dson.library, lf_dson.figure, lf_dson.morphs, lf_dson.scene  # noqa
    return mod


def main():
    d = _load_pkg()
    roots = [r for r in (os.environ.get("LAYFIGURE_LIBRARY") or "").split(os.pathsep) if r]   # (a library and its
    cache = d.library.cache_root()                      # dependencies; the add-on's cache: LAYFIGURE_CACHE ...)
    assert roots and all(os.path.isdir(r) for r in roots), "set LAYFIGURE_LIBRARY (roots, os.pathsep-separated)"
    lib = d.library.Library(roots)

    r = d.library.parse_url("Genesis9:/data/Daz%203D/Genesis%209/Base/Genesis9.dsf#l_thigh?center_point/x")
    assert (r.node, r.id, r.prop) == ("Genesis9", "l_thigh", "center_point/x") and " " in r.path

    fpath = "/data/Daz 3D/Genesis 9/Base/Genesis9.dsf"
    assert len(lib.resolve_all("/DATA/daz 3d/genesis 9")) >= 1
    t = time.time()
    fig = d.figure.load_figure(lib, fpath)
    uvs = d.figure.load_uvs(lib, fig)
    print(f"figure: {fig.label}: {len(fig.verts)} verts, {len(fig.polys)} polys, "
          f"{len(fig.bones)} bones, {len(fig.weights)} weight maps, "
          f"{len(uvs or [])} uv corners, warnings={fig.warnings} ({time.time()-t:.1f}s)")
    assert len(fig.verts) > 1000 and fig.bones and fig.weights
    assert len(uvs) == sum(len(p) for p in fig.polys)
    ids = {b.id for b in fig.bones}
    assert all(b.parent is None or b.parent in ids for b in fig.bones)
    assert set(fig.weights) <= ids, set(fig.weights) - ids

    t = time.time()
    idx = d.morphs.build_index(lib, fig.morph_dir, cache)
    ents = idx["entries"]
    kinds = {}
    for e in ents:
        kinds[d.morphs.classify(e)] = kinds.get(d.morphs.classify(e), 0) + 1
    print(f"morph index: {len(ents)} morphs, {len(idx['errors'])} errors, kinds={kinds} ({time.time()-t:.1f}s)")
    assert len(ents) > 100

    g = d.morphs.MorphGraph(ents)
    ctrl = next(e for e in ents if e["formulas"] and not e["deltas"] and e["visible"]
                and any(f[1] == "value" for f in e["formulas"]))
    values, bones = g.evaluate({ctrl["id"]: 1.0})
    print(f"ctrl '{ctrl['label']}' -> {len(values)} morph values, {len(bones)} bone channels")
    print("  sample:", {k: round(v, 3) for k, v in list(values.items())[:5]})
    print("  bones:", {k: [round(x, 3) for x in v] for k, v in list(bones.items())[:4]})
    assert len(values) > 1

    shaped = next(e for e in ents if e["deltas"] and e["visible"])
    deltas = d.morphs.load_deltas(lib, shaped)
    assert len(deltas) == shaped["deltas"], (len(deltas), shaped["deltas"])
    print(f"deltas: '{shaped['label']}' {len(deltas)} vertices")

    props = sorted({f[1] for e in ents for f in e["formulas"]})
    print("formula output props:", props)
    ops = sorted({o[1] for e in ents for f in e["formulas"] for o in f[3] if o[0] == "o"})
    print("formula ops:", ops)

    for rel in ("/People/Genesis 9/Genesis 9.duf", "/People/Genesis 9/Characters/Kat for Genesis 9.duf"):
        if not lib.resolve(rel):
            print("skip", rel)
            continue
        sc = d.scene.parse_scene(lib, rel)
        print(f"scene {rel}: type={sc.type}, figures={[(f.label, f.conform_target) for f in sc.figures]}, "
              f"morph sets={ {k: len(v) for k, v in sc.morph_values.items()} }, materials={len(sc.materials)}")
        withimg = [m for m in sc.materials if any(c['image'] for c in m.channels.values())]
        if withimg:
            m = withimg[0]
            print("  material", m.name, {k: v for k, v in m.channels.items() if v["image"]})
            img = next(v["image"] for v in m.channels.values() if v["image"])
            print("  image resolves:", bool(lib.resolve(img)), img)
        assert sc.figures
        assert d.scene.asset_type(lib.resolve(rel)) == sc.type

    multi_figure_and_follow(d, lib)
    own_geometry(d, lib)
    worn_on_figure_bones(d, lib)
    print("OK")


def multi_figure_and_follow(d, lib):
    """A .duf holding several garments with their geometry (each gets its own skin, skeleton and bone names), and a
    Rigid Follow Node (its pieces know what they follow). Skipped without the product."""
    rel = os.environ.get("LAYFIGURE_TEST_OUTFIT", "")
    if not rel or not lib.resolve(rel):
        print("skip: several garments in one file (LAYFIGURE_TEST_OUTFIT)", rel)
        return
    sc = d.scene.parse_scene(lib, rel)
    count = {g["id"]: g["vertices"]["count"] for g in lib.load(rel)["geometry_library"]}
    garments = {f.geometry_id: f for f in sc.figures if f.conform_target and f.geometry_id in count}
    assert len(garments) > 1, list(garments)
    roots, most = set(), set()
    for geo in garments:
        fig = d.figure.load_figure(lib, rel, None, geo)              # by geometry only, as the add-ons ask
        ids, n = {b.id for b in fig.bones}, count[geo]
        roots.add(fig.id)
        assert len(fig.verts) == n, (geo, fig.id, len(fig.verts))
        assert fig.weights and set(fig.weights) <= ids, (geo, set(fig.weights) - ids)
        assert not any("-" in b and b.rsplit("-", 1)[1].isdigit() for b in ids), (geo, sorted(ids)[:5])
        assert max(i for v in fig.weights.values() for i, _w in v) < n, geo
        most.add(max(fig.weights, key=lambda b: sum(w for _i, w in fig.weights[b])))
    assert len(roots) == len(garments), roots                        # each its own skeleton
    assert len(most) > 1, most                                       # and its own skin: not all the first one's
    riders = [f for f in sc.figures if f.follow and f.geometry_id in count]
    assert riders, "nothing in it rides on a Rigid Follow Node"
    for f in riders:
        piece = d.figure.load_figure(lib, rel, None, f.geometry_id)
        assert len(piece.verts) == count[f.geometry_id] and not piece.weights    # no skin of its own: not the coat's
        fo = sc.follows[f.follow]
        target = next(g for g in garments.values() if g.id == fo.target)
        assert fo.vertices and fo.vertex_count == count[target.geometry_id] and max(fo.vertices) < fo.vertex_count
    assert all(f.follow is None for f in sc.figures if f.conform_target)
    # the piece a built object came from: by its geometry, not the first figure of the file (every one has its path)
    for geo in garments:
        assert d.scene.find_figure(sc.figures, rel.upper(), geo).geometry_id == geo, geo
    assert d.scene.find_figure(sc.figures, rel, "no such geometry").path.lower() == rel.lower()   # (by path)
    assert d.scene.find_figure(sc.figures, "/not/this.duf") is None
    print(f"multi-figure: {len(garments)} garments with their own skins; {len(riders)} piece(s) riding on them")



def own_geometry(d, lib):
    """What a .duf does to the geometry it loads (dson/applied.py): a garment's own dial, a Mesh Grabber edit, a morph
    saved in a character file, a dial DAZ clamps. Each skipped without its product.

    LAYFIGURE_TEST_GEOMETRY: ";"-separated cases, each "library path|label|morph or grab|value|file or library" (where
    the morph is saved: in the .duf itself or in the library)."""
    import importlib
    applied = importlib.import_module("lf_dson.applied")
    cases = [c.split("|") for c in os.environ.get("LAYFIGURE_TEST_GEOMETRY", "").split(";") if c]
    if not cases:
        print("skip: own geometry (LAYFIGURE_TEST_GEOMETRY)")
    for rel, label, kind, value, where in cases:
        if not lib.resolve(rel):
            print("skip", rel)
            continue
        doc, sc = lib.load(rel), d.scene.parse_scene(lib, rel)
        found = [m for f in sc.figures for m in applied.own_modifiers(lib, doc, rel, f)]
        hit = next((m for m in found if m["label"] == label), None)
        assert hit and hit["kind"] == kind and abs(hit["value"] - float(value)) < 1e-9 \
            and hit["in_file"] == (where == "file"), \
            (rel, [(m["label"], m["kind"], m["value"]) for m in found])
    rel = "/People/Genesis 9/Clothing/Daz Originals/Wasteland Survivor Undersuit for Genesis 9/Prop/WSU1 Bag.duf"
    if lib.resolve(rel):                     # "One-Handed Mode" at -0.94, clamped 0..1 by DAZ: nothing
        doc, sc = lib.load(rel), d.scene.parse_scene(lib, rel)
        assert not [m for f in sc.figures for m in applied.own_modifiers(lib, doc, rel, f)]
    print("own geometry: garment dials, Mesh Grabber edits, in-file morphs, clamping")



def worn_on_figure_bones(d, lib):
    """A worn item's bones and weights in the figure's ids (figure.conform_to): Genesis 8 names its thigh lThighBend
    but its id is lThigh, and the left lCarpal4's id is lCarpal2 (lCarpal2's is lCarpal2-1). Skipped without them."""
    glove = os.environ.get("LAYFIGURE_TEST_GLOVES", "")               # gloves for Genesis 8 Male
    g8m = "/data/Daz 3D/Genesis 8/Male/Genesis8Male.dsf"
    if not glove or not (lib.resolve(glove) and lib.resolve(g8m)):
        print("skip: worn on the figure's bones (LAYFIGURE_TEST_GLOVES)", glove)
        return
    nodes = lib.load(g8m)["node_library"]
    names, ids = d.figure.bone_names(nodes)
    inst = next(f for f in d.scene.parse_scene(lib, glove).figures if f.conform_target)
    fig = d.figure.load_figure(lib, inst.path, inst.node_id, inst.geometry_id)
    before = {k: len(v) for k, v in fig.weights.items()}
    assert "lForearmBend" in before and "lForearmBend" not in ids, sorted(before)[:8]
    n = d.figure.conform_to(fig, nodes)
    assert n > 0 and set(fig.weights) <= ids, sorted(set(fig.weights) - ids)
    assert len(fig.weights["lForeArm"]) == before["lForearmBend"]                # by name, the figure's id
    if "lCarpal4" in before:                                                     # the trap: a name that is an id
        assert len(fig.weights["lCarpal2"]) == before["lCarpal4"]
    assert all(b.id in ids or b.id not in names for b in fig.bones)
    assert sum(len(v) for v in fig.weights.values()) == sum(before.values())
    g = d.figure.load_figure(lib, g8m)                                           # the figure's own: by id, unchanged
    w = {k: len(v) for k, v in g.weights.items()}
    d.figure.conform_to(g, nodes)
    assert {k: len(v) for k, v in g.weights.items()} == w
    print(f"worn on the figure's bones: gloves, {n} bones by the figure's ids (lForearmBend -> lForeArm)")

if __name__ == "__main__":
    main()
