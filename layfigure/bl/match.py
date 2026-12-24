"""Which library items belong with the selected object.

A material preset names the surfaces it paints (and, for multi-part presets, the
geometry). It belongs with an object when those surfaces exist on it *and* it comes from
the same place in the library: the same figure family for a body, the same product
folder for clothing, hair and set pieces.
"""
from ..dson.library import parse_url
from .common import figure_of, get_library, meshes_of

GENERIC_GROUPS = {"default", "defaultmat", "material", "mat", "surface", "preview", "base", "1", "0"}
GENERIC_FOLDERS = {
    "people", "props", "materials", "material", "environments", "environment", "scenes", "animals",
    "vehicles", "architecture", "clothing", "hair", "characters", "anatomy", "accessories",
    "iray", "3delight", "daz originals", "daz 3d", "shader presets", "scene builder", "poses",
}
WEARABLE_FOLDERS = {"clothing", "hair", "props", "accessories"}
BODY_ITEM_FOLDERS = WEARABLE_FOLDERS | {"anatomy"}
_cache = {"key": None, "value": None}
_tex_cache = {"key": None, "value": None}
_preset_cache = {}
_families = {"key": None, "bases": {}}


def family_of(rel):
    """``/People/Genesis 9/...`` -> ``genesis 9``; None outside People."""
    parts = rel.strip("/").split("/")
    if len(parts) > 2 and parts[0].lower() == "people":
        return parts[1].lower()
    return None


def _base_figure(lib, rel):
    """The base figure (.dsf, lower case) a character preset loads: its first figure node that
    does not conform to another, or None."""
    try:
        doc = lib.load(rel)
    except (OSError, ValueError, EOFError):
        return None
    if (doc.get("asset_info") or {}).get("type") not in ("character", "figure"):
        return None
    for n in (doc.get("scene") or {}).get("nodes") or ():
        url = n.get("url") or ""
        if n.get("geometries") and url and not url.startswith("name:") and not n.get("conform_target"):
            return parse_url(url).path.lower()
    return None


def family_bases(ui):
    """``{family: {base figure .dsf}}`` for every /People/<family>/ folder in the scanned content, from
    the character presets directly in it (cached until the next scan). Two folders whose presets
    load the same base figure are one family: Genesis 9 Toon's anime bases are Genesis 9."""
    key = len(ui.content)
    if _families["key"] != key:
        lib, bases = get_library(), {}
        for rel in sorted({it.path for it in ui.content if it.path}):
            fam = family_of(rel)
            if fam is None:
                continue
            got = bases.setdefault(fam, set())
            if rel.count("/") == 3 and rel.lower().endswith(".duf"):
                base = _base_figure(lib, rel)
                if base:
                    got.add(base)
        _families["key"], _families["bases"] = key, bases
    return _families["bases"]


def generation(text):
    """``(generation, "F" / "M" / None)`` a folder or file name is made for, or None when it does not say:
    "genesis 8.1 female" -> (8, "F"), "Gen8Male" -> (8, "M"), "genesis 9 toon" -> (9, None), "genesis" -> (1, None)."""
    import re
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "").lower()
    m = re.search(r"\bgen(?:esis)?\s*(\d)", t) or re.search(r"\bg(\d)(?:\.\d)?(?:f|m|\b)", t)
    if m:
        gen = int(m.group(1))
    elif re.search(r"\bgenesis\b", t):
        gen = 1
    else:
        return None
    if re.search(r"female|feminine|\bg\d(?:\.\d)?f\b", t):
        return gen, "F"
    if re.search(r"(?<!fe)male|masculine|\bg\d(?:\.\d)?m\b", t):
        return gen, "M"
    return gen, None


def same_family(a, b, bases=None):
    if a is None or b is None:
        return False
    if a == b:
        return True
    ba, bb = (bases or {}).get(a), (bases or {}).get(b)
    if ba and bb:
        return bool(ba & bb)
    # No character preset to tell by: by the generation and sex the names give ("genesis 8" content is for Genesis 8
    # Female too; Genesis 9 Toon content for the Genesis 9 figure).
    ga, gb = generation(a), generation(b)
    return bool(ga and gb and ga[0] == gb[0] and (ga[1] is None or gb[1] is None or ga[1] == gb[1]))


def figure_families(ui, arm):
    """The /People/<family> folders whose content is made for ``arm``: the folder it was loaded from, and every
    folder whose characters load its base figure (a character loaded from a vendor's folder is still Genesis 9)."""
    out = {family_of(arm.layfigure.source)} if arm.layfigure.source else set()
    base = (arm.layfigure.figure_path or "").lower()
    if base:
        out |= {f for f, b in family_bases(ui).items() if base in b}
    out.discard(None)
    return out


def fits(path, families, figure_gen, bases):
    """Is the library item at ``path`` made for a figure of ``families`` (figure_families) / ``figure_gen``
    (generation())? 2 = made for this kind of body, 1 = can't tell (a vendor's folder, outside People and no
    generation in its name), 0 = made for another."""
    fam = family_of(path)
    if fam is not None and (fam in families or any(same_family(fam, f, bases) for f in families)):
        return 2
    g = generation(fam if fam is not None else path)
    if g is None or figure_gen is None:
        return 1
    if g[0] == figure_gen[0] and (g[1] is None or figure_gen[1] is None or g[1] == figure_gen[1]):
        return 2
    return 0


def _figure_gen(arm, families):
    for text in sorted(families) + [arm.layfigure.figure_path or ""]:
        g = generation(text)
        if g:
            return g
    return None


def target_of(context):
    """``(mesh, figure armature or None)`` the browser should filter for, or ``(None, None)``."""
    from .hair import source_of
    obj = source_of(context.active_object)          # (the hair drawn as strands or curves: its mesh)
    if obj is None:
        return None, None
    arm = figure_of(obj)
    if obj.type == "MESH" and obj.layfigure_mesh.figure_path:
        return obj, arm
    if arm is not None:
        body = next((m for m in meshes_of(arm) if m.layfigure_mesh.role == "BASE"), None)
        return body, arm
    return None, None


def mesh_groups(mesh):
    return {(s.material.get("layfigure_group", s.material.name) if s.material else "") for s in mesh.material_slots}


def _paints(item, groups, geometry):
    """Does the preset address at least one surface of this mesh?"""
    if not item.targets:
        return None                      # preset names no surfaces: decided by location alone
    hit = False
    for line in item.targets.split("\n"):
        geo, _, group = line.partition("|")
        if geo and geometry and geo != geometry:
            continue
        if group in groups:
            hit = True
            if group.lower() not in GENERIC_GROUPS:
                return "strong"
    return "weak" if hit else False


def materials_for(ui, mesh, arm):
    """Indices of material presets that belong with ``mesh``."""
    bases = family_bases(ui)
    groups = mesh_groups(mesh)
    geometry = mesh.layfigure_mesh.geometry_id
    source = mesh.layfigure_mesh.source or (arm.layfigure.source if arm else "")
    is_body = mesh.layfigure_mesh.role == "BASE" and family_of(source) is not None
    family = family_of(source)
    src_dir = source.rsplit("/", 1)[0].lower() if "/" in source else ""
    parent_dir = src_dir.rsplit("/", 1)[0] if src_dir.count("/") >= 4 else ""
    # Family folders say nothing about the product (any "genesis..." folder when no family is known).
    shared = {p for p in src_dir.strip("/").split("/") if p and p not in GENERIC_FOLDERS
              and (p not in bases if bases else not p.startswith("genesis"))}

    tiers = [set(), set(), set(), set()]
    for i, it in enumerate(ui.content):
        if it.kind != "MATERIAL" or it.tab != "MATERIAL":
            continue
        paints = _paints(it, groups, geometry)
        if paints is False:
            continue
        path = it.path.lower()
        if is_body:
            # A skin belongs to the body when it paints its surfaces, is for this figure
            # family, and is not some garment's or hairstyle's own material.
            parts = set(path.strip("/").split("/")[2:-1])
            if paints and same_family(family_of(it.path), family, bases) and not (parts & WEARABLE_FOLDERS):
                tiers[0].add(i)
            continue
        if src_dir and path.startswith(src_dir + "/"):
            tiers[0].add(i)
        elif parent_dir and path.startswith(parent_dir + "/") and paints:
            tiers[1].add(i)
        elif paints and shared & set(path.strip("/").split("/")[:-1]):
            tiers[2].add(i)
        elif paints == "strong" and family and same_family(family_of(it.path), family, bases):
            tiers[3].add(i)
    return next((t for t in tiers if t), set())


def allowed(context):
    """``(indices allowed or None for no restriction, label for the panel)`` for the Content list: clothes, hair and
    props for the selected figure's family."""
    ui = context.window_manager.layfigure
    if not ui.match_selection:
        return None, ""
    mesh, arm = target_of(context)
    if mesh is None:
        return None, ""
    key = (mesh.name, tuple(sorted(mesh_groups(mesh))), len(ui.content), mesh.layfigure_mesh.source,
           arm.name if arm else "")
    if _cache["key"] != key:
        bases = family_bases(ui)
        families = figure_families(ui, arm) if arm else set()
        gen = _figure_gen(arm, families) if arm else None
        ok = set()                       # (material presets: the Textures panel, textures())
        for i, it in enumerate(ui.content):
            if it.tab in ("CHARACTER", "ENVIRONMENT") or it.depth > 0:
                ok.add(i)                # browsing trees; sub-items follow their parent
            elif it.kind == "WEARABLE":
                # made for another kind of body: it cannot be fitted to this one ("Gen8Female" weapons on Genesis 9)
                if arm is None or fits(it.path, families, gen, bases):
                    ok.add(i)
        _cache["key"], _cache["value"] = key, ok
    return _cache["value"], mesh.name


NOT_NAME_WORDS = {"for", "hd", "g9", "g8", "g81", "g3", "g2", "genesis", "base", "basic", "the", "dev", "toon",
                  "load", "full", "character", "char"}
GENERIC_DIAL_WORDS = {"feminine", "masculine", "anime", "neutral", "female", "male"}


def _name_words(text):
    """The words that name a character in a label or file name - its first two, which is the name and a vendor's
    prefix ("MB Brandy for G9" -> {"mb", "brandy"}, "VW Olga 60yrs" -> {"vw", "olga"}, "Kat for Genesis 9" ->
    {"kat"}); numbers and generic words are dropped. Empty for a generic dial ("Base Feminine")."""
    import re
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if not w.isdigit() and w not in NOT_NAME_WORDS]
    if words and set(words) <= GENERIC_DIAL_WORDS:
        return frozenset()
    return frozenset(words[:2])


def _characters_dialled(arm):
    """Name words of the character dials in use on ``arm`` (the plain figure given a character's shape by its
    slider is that character, for the skins listed first): one set per dial."""
    if arm is None:
        return ()
    out = {_name_words(m.label) for m in arm.layfigure.morphs if m.raw > 0.5 and "ctrl_character" in m.name.lower()}
    return tuple(sorted((w for w in out if w), key=sorted))


def textures(context):
    """``(mesh, [content indices])`` for the Textures panel: the material presets for the selected piece (the
    body when the rig is selected, else the garment, hair or eyes selected), the character's own first (Kat's
    skins before the other Genesis 9 skins: loaded as Kat, or the plain figure with her Kat slider on), then by
    folder and name. A preset is the character's own when its folder or name has every word of the character's
    name ("MB Brandy": both words, so MB Seera's are not). ``(None, [])`` with nothing to paint."""
    ui = context.window_manager.layfigure
    mesh, arm = target_of(context)
    if mesh is None:
        return None, []
    dialled = _characters_dialled(arm)
    key = (mesh.name, tuple(sorted(mesh_groups(mesh))), len(ui.content), mesh.layfigure_mesh.source,
           arm.name if arm else "", dialled)
    if _tex_cache["key"] != key:
        source = mesh.layfigure_mesh.source or (arm.layfigure.source if arm else "")
        rank = _own_first(ui, source, dialled)
        _tex_cache["key"], _tex_cache["value"] = key, sorted(materials_for(ui, mesh, arm), key=rank)
    return mesh, _tex_cache["value"]


def _own_first(ui, source, dialled):
    """Sort key for preset rows: the character's own first (its folder or name has every name word of the file the
    character was loaded from, or of a character dial in use), then by folder and name."""
    import re
    stem = source.rsplit("/", 1)[-1].rsplit(".", 1)[0] if source else ""
    owns = [w for w in (_name_words(stem),) + tuple(dialled) if w]

    def rank(i):
        it = ui.content[i]
        words = set(re.findall(r"[a-z0-9]+", (it.path.rsplit("/", 1)[0] + " " + it.name).lower()))
        return (not any(w <= words for w in owns), it.folder.lower(), it.name.lower())
    return rank


def presets(context, kind):
    """``(figure, [content indices])`` for the Shape Presets ("SHAPE") and Library Poses ("POSE") lists: the presets
    of that kind made for the selected figure's kind of body (all of them when it is not known), the character's own
    first (as in textures()), then the rest made for this kind of body, then those made for no figure in
    particular; by folder and name within each. ``(None, [])`` with no figure selected."""
    ui = context.window_manager.layfigure
    obj = context.active_object
    arm = figure_of(obj) if obj is not None else None
    if arm is None:
        return None, []
    dialled = _characters_dialled(arm)
    key = (arm.name, arm.layfigure.source, arm.layfigure.figure_path, len(ui.content), dialled)
    hit = _preset_cache.get(kind)
    if hit is None or hit[0] != key:
        bases = family_bases(ui)
        families = figure_families(ui, arm)
        gen = _figure_gen(arm, families)
        fit = {}
        for i, it in enumerate(ui.content):
            if it.tab != kind:
                continue
            # a garment's or hair's own dials (People/<figure>/Clothing/.../Shaping) do nothing to the body
            if kind == "SHAPE" and set(p.lower() for p in it.path.strip("/").split("/")[2:-1]) & BODY_ITEM_FOLDERS:
                continue
            f = fits(it.path, families, gen, bases)
            if f:
                fit[i] = f
        own = _own_first(ui, arm.layfigure.source, dialled)
        home = family_of(arm.layfigure.source)
        # the character's own; made for the folder it came from; for this kind of body; can't tell
        hit = _preset_cache[kind] = (key, sorted(fit, key=lambda i: (own(i)[0], family_of(ui.content[i].path) != home,
                                                                       fit[i] != 2) + own(i)[1:]))
    return arm, hit[1]


def clear():
    _cache["key"] = None
    _tex_cache["key"] = None
    _preset_cache.clear()
    _families["key"] = None
