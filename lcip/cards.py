"""Card engine: data-driven cards for the V0.91 companion (data/cards.json), run by small effect handlers.

engine.py stays the core rules and only gets data hooks (card weapons and slots on units, roll modifiers in
roll_parts, the buy step). Everything here changes the game state in place and returns a list of events, exactly like
engine.py, so Api.action can wrap each call for undo, the log and autosave.

A card instance lives in state["cards"][uid]; the rating changes it causes live in state["modifiers"]. A card is
hidden from the other team until it is *revealed* (used, a weapon it grants fires, one of its modifiers changes a
roll, its host loses HP while its bonus HP is present, or an enemy card reveals, discards or nullifies it).
"""
import copy
import json
from pathlib import Path

from . import engine
from .engine import RuleError, d20, ev, succeeds, whole_number
from .paths import resource_dir

CATEGORIES = ("purple", "red", "blue", "green", "yellow")
KINDS = ("persistent", "temporary")
USES = ("once", "per_turn", "unlimited", None)
TIMINGS = ("action", "reaction")
TAGS = ("fighter", "aviation", "unmanned", "uuv", "ai", "tactical_cyber", "strategic_cyber", "cyber", "ems", "space",
        "mine", "naval", "bomber", "hypersonic", "recon", "logistics", "militia", "ada", "ballistic", "host_nation")  # ada: air defense (THAAD, V-BAT's profile)
MOD_KINDS = ("lrs", "intercept", "close", "torpedo", "card_check", "card_attack", "nullify", "card_lock", "shield", "block", "joint_fires")
BLOCKS = ("network_add", "ap_loss", "intercept", "actions", "influence", "resupply")  # what a `block` modifier stops
WEAPON_KINDS = ("lrs", "intercept", "close", "torpedo")
DETECT_BY = ("fighter", "ada", "lrs")
STAGE3_EFFECTS = ("attach_bonus", "card_strike", "roll_table", "network_delta", "ap_delta", "influence_delta", "nullify",
                  "resupply", "modifier", "torpedo", "asw", "instruction", "choice")
STAGE4_EFFECTS = ("dice", "hand_random", "direct_damage", "damage_host", "spawn_unit", "opposed_roll", "card_interceptor")
EFFECT_TYPES = STAGE3_EFFECTS + STAGE4_EFFECTS
REQUIRED = {"card_strike": ("shots", "roll"), "roll_table": ("track", "bands"), "network_delta": ("who", "delta"),
            "ap_delta": ("who", "delta", "tf", "at"), "influence_delta": ("delta",), "nullify": ("tags", "count"),
            "resupply": ("count", "team"), "modifier": ("kinds", "delta"), "torpedo": ("shooter", "attacks"),
            "asw": ("max_targets",), "instruction": ("text",), "choice": ("options",),
            "dice": ("count", "roll", "success"), "spawn_unit": ("unit_type", "name"), "opposed_roll": ("win", "lose"),
            "card_interceptor": ("attempts", "roll")}
DEFAULTS = {"text": "", "team": "blue", "extra_ap": 0, "charges": None, "timing": "action", "hp": 1, "tags": [],
            "attach": None, "requires": None, "select": None, "detection": None, "nullify_max_turns": None,
            "on_attach": [], "effects": [], "on_turn_start": [], "check": None, "resist": [], "cap_intercept": None}
FIELDS = {"id", "name", "category", "cost", "kind", "uses"} | set(DEFAULTS)
DEAD = ("destroyed", "discarded")  # a card in one of these statuses is gone for good


def card_gone(state, c) -> bool:
    """Gone = the team may buy this card again (the one-copy rule). A card is gone when it is destroyed or discarded, used up
    (spent, unless a deployed card is still acting, like Helo ASW) or nullified for good. Not gone: ready, used (a per-turn card
    comes back next turn), deployed, attached, or nullified for a limited number of turns."""
    return (c["status"] in DEAD
            or (c["status"] == "spent" and not c.get("deployed"))
            or c.get("nullified_until") == "permanent")


def cap_rolls_left(state, c, cap) -> int:
    """Intercept rolls a CAP card has left this turn: its budget (cap["attempts"]) minus what it already used this turn."""
    used = c.get("cap_rolls_used", 0) if c.get("cap_rolls_turn") == state["turn"] else 0
    return max(0, cap["attempts"] - used)


def unattached_bought(state, cc, team) -> list:
    """Names of the team's attach cards bought in this buy step that are still unattached, in uid order."""
    cc = _cc(cc)
    mine = [c for c in state["cards"].values() if c["owner"] == team and c["host"] is None and c["status"] == "ready"
            and c.get("bought_turn") == state["turn"] and cc.cards[c["card"]]["attach"] is not None]
    return [_name(state, c, cc) for c in sorted(mine, key=lambda c: int(c["uid"][1:]))]


def responder_allowed(cat, u, w, prof) -> bool:
    """May unit u answer a card with detection profile prof using weapon w? Always yes without an `only` rule. With one: a unit
    of a listed type with an intercept weapon, a listed weapon key, or a bmd weapon when only["bmd"] is set."""
    only = (prof or {}).get("only")
    if not only:
        return True
    if u["type"] in only.get("unit_types", []) and w["kind"] == "intercept":
        return True
    if w["key"] in only.get("weapons", []):
        return True
    return bool(only.get("bmd") and w.get("bmd"))


def only_text(defn) -> str:
    """The refusal for a responder the card's `only` rule keeps out."""
    return f"Only a type 2 ship's air defense or a PATRIOT or ballistic missile defense weapon can intercept {defn['name']}"


def options_off(state, cc, card) -> list:
    """Indexes of the card's choice options that nullify an aviation card when no REVEALED enemy card could be nullified
    (unrevealed enemy cards never count, so nothing hidden leaks)."""
    cc = _cc(cc)
    defn = cc.cards[card["card"]]
    off = []
    for e in defn["effects"]:
        if e["type"] != "choice":
            continue
        for k, o in enumerate(e["options"]):
            for x in _walk(o["effects"]):
                if x["type"] == "nullify" and "aviation" in x["tags"]:
                    if not [c for c in _nullify_candidates(state, cc, card["owner"], x) if c["revealed"]]:
                        off.append(k)
                    break
    return off


def held_copy(state, team, card_id):
    """The team's first copy of this card that is not gone, or None."""
    return next((c for c in state["cards"].values() if c["owner"] == team and c["card"] == card_id and not card_gone(state, c)), None)


def held_where(state, c) -> str:
    """Where a held copy is, for the refusal text: 'nullified until turn 4', 'on DDG-56', 'deployed', 'used this turn', 'in hand'."""
    until = c.get("nullified_until")
    if isinstance(until, int):
        return f"nullified until turn {until + 1}"
    if c["host"]:
        return f"on {state['units'][c['host']]['name']}"
    if c.get("deployed"):
        return "deployed"
    return "used this turn" if c["status"] == "used" else "in hand"


def _need(cond, cid, field, msg):
    """Raise a clear load error naming the card and the field when cond is false."""
    if not cond:
        raise ValueError(f"Card {cid}: {field}: {msg}")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _walk(effects):
    """Every effect in a list, including those inside choice options and the branches of dice and opposed_roll."""
    for e in effects:
        yield e
        if e.get("type") == "choice":
            for o in e["options"]:
                yield from _walk(o["effects"])
        elif e.get("type") == "dice":
            yield from _walk(e.get("success", []) + e.get("fail", []))
        elif e.get("type") == "opposed_roll":
            yield from _walk(e.get("win", []) + e.get("lose", []))


def _refers_selected(e) -> bool:
    """Does this effect act on the units the player selected? (A modifier's units / against, a direct_damage target.)"""
    t = e.get("type")
    if t == "modifier":
        return "selected" in (e.get("units"), e.get("against"))
    if t == "direct_damage":
        return e.get("target", "selected") == "selected"
    return False


class CardCatalog:
    """The card definitions from data/cards.json, validated when loaded. `data` (a dict) replaces the file (tests)."""

    def __init__(self, path: Path | None = None, unit_cat=None, data=None):
        if unit_cat is None:  # validation needs the unit categories and types
            from .catalog import Catalog
            unit_cat = Catalog()
        self.unit_cat = unit_cat
        if data is None:
            data = json.loads(Path(path or resource_dir() / "data" / "cards.json").read_text(encoding="utf-8"))
        self.version = data.get("version", 1)
        self.cards = {}
        for i, raw in enumerate(data.get("cards", [])):
            defn = self._validate(raw, i)
            if defn["id"] in self.cards:
                raise ValueError(f"Card {defn['id']}: id: duplicate card id")
            self.cards[defn["id"]] = defn
        for defn in self.cards.values():  # a resist entry names another card, so it can only be checked once all are loaded
            for r in defn["resist"]:
                _need(r["by"] in self.cards, defn["id"], "resist.by", f"unknown card '{r['by']}'")

    # ------------------------------------------------------------ validation

    def _validate(self, raw, index) -> dict:
        """Check one card and return it with every default filled in. Errors name the card and the field."""
        cid = raw.get("id") if isinstance(raw, dict) else None
        _need(isinstance(cid, str) and cid, f"#{index}", "id", "every card needs a snake_case id")
        for k in raw:
            _need(k in FIELDS, cid, k, "unknown field")
        d = {**copy.deepcopy(DEFAULTS), **copy.deepcopy(raw)}
        for k in ("name", "category", "cost", "kind"):
            _need(k in d, cid, k, "is required")
        _need(isinstance(d["name"], str) and d["name"], cid, "name", "must be text")
        _need(d["category"] in CATEGORIES, cid, "category", f"must be one of {', '.join(CATEGORIES)}")
        _need(d["kind"] in KINDS, cid, "kind", "must be persistent or temporary")
        _need(d.get("uses") in USES, cid, "uses", "must be once, per_turn, unlimited or null")
        d.setdefault("uses", None)
        _need(d["team"] in ("blue", "red"), cid, "team", "must be blue or red")
        _need(d["timing"] in TIMINGS, cid, "timing", "must be action or reaction")
        for k in ("cost", "extra_ap", "hp"):
            _need(_is_int(d[k]) and d[k] >= (1 if k == "hp" else 0), cid, k, "must be a whole number" + (" of at least 1" if k == "hp" else " (0 or more)"))
        _need(d["charges"] is None or (_is_int(d["charges"]) and d["charges"] >= 1), cid, "charges", "must be null or a whole number of at least 1")
        _need(d["nullify_max_turns"] is None or (_is_int(d["nullify_max_turns"]) and d["nullify_max_turns"] >= 1), cid, "nullify_max_turns", "must be null or at least 1")
        _need(isinstance(d["tags"], list) and all(t in TAGS for t in d["tags"]), cid, "tags", f"unknown tag (allowed: {', '.join(TAGS)})")
        if d["attach"] is not None:
            self._check_attach(cid, d["attach"])
        if d["requires"] is not None:
            r = d["requires"]
            _need(isinstance(r, dict) and r and set(r) <= {"network_max", "confirm"}, cid, "requires", "must use network_max and/or confirm")
            _need("network_max" not in r or _is_int(r["network_max"]), cid, "requires.network_max", "must be a whole number")
        _need(d["check"] is None or (_is_int(d["check"]) and 1 <= d["check"] <= 20), cid, "check", "must be null or between 1 and 20")
        _need(isinstance(d["resist"], list) and all(isinstance(r, dict) and isinstance(r.get("by"), str) and _is_int(r.get("delta"))
                                                    for r in d["resist"]), cid, "resist", 'must be a list of {"by": card id, "delta": whole number}')
        if d["select"] is not None:
            s = d["select"]
            _need(isinstance(s, dict), cid, "select", "must be an object")
            s.setdefault("when", "before")
            _need(s["when"] in ("before", "after"), cid, "select.when", "must be before or after")
            _need(s.get("count") is None and s["when"] == "after" or (_is_int(s.get("count")) and s["count"] >= 1), cid, "select.count",
                  "must be a whole number of at least 1 (null, meaning any number, only works with when: after)")
            _need(s.get("team") in ("enemy", "own"), cid, "select.team", "must be enemy or own")
            cats = {t["category"] for t in self.unit_cat.types.values()}
            _need(all(c in cats for c in s.get("categories", [])), cid, "select.categories", "unknown unit category")
        if d["detection"] is not None:
            self._check_detection(cid, "detection", d["detection"])
        if d["cap_intercept"] is not None:  # a CAP card may intercept enemy card strikes with these tags
            ci = d["cap_intercept"]
            _need(isinstance(ci, dict) and _is_int(ci.get("attempts")) and ci["attempts"] >= 1, cid, "cap_intercept.attempts", "must be at least 1")
            _need(_is_int(ci.get("roll")) and 1 <= ci["roll"] <= 20, cid, "cap_intercept.roll", "must be between 1 and 20")
            _need(isinstance(ci.get("vs_tags"), list) and ci["vs_tags"] and all(t in TAGS for t in ci["vs_tags"]), cid, "cap_intercept.vs_tags", "unknown tag")
        for field in ("on_attach", "effects", "on_turn_start"):
            _need(isinstance(d[field], list), cid, field, "must be a list of effects")
            for j, e in enumerate(d[field]):
                self._check_effect(cid, f"{field}[{j}]", e, d)
        _need(sum(e["type"] == "choice" for e in d["effects"]) <= 1, cid, "effects", "at most one choice per card")
        for e in d["effects"]:  # a detection profile on an option, never together with a card-level one
            if e["type"] == "choice" and any(o.get("detection") for o in e["options"]):
                _need(d["detection"] is None, cid, "detection", "give it on the card or on its options, not both")
        if d["select"] and d["select"]["when"] == "after":  # the units are picked after the roll: only the card or choice may be gated
            for field in ("effects", "on_turn_start"):
                for e in _walk(d[field]):
                    _need(not (_refers_selected(e) and "check" in e), cid, field,
                          "an effect that uses the units selected after the roll can't have its own check: put the check on the card or the choice")
        return d

    @staticmethod
    def _check_detection(cid, path, p):
        """detection = {by: [fighter|ada|lrs], detect, intercept?, on_detect}: used on a card or on one choice option."""
        _need(isinstance(p, dict) and p.get("by") and all(b in DETECT_BY for b in p["by"]), cid, f"{path}.by", f"must list some of {', '.join(DETECT_BY)}")
        _need(_is_int(p.get("detect")) and 1 <= p["detect"] <= 20, cid, f"{path}.detect", "must be between 1 and 20")
        p.setdefault("intercept", None)
        p.setdefault("only", None)  # V0.93: {unit_types, weapons, bmd}: only these responders may answer the card
        _need(p["only"] is None or (isinstance(p["only"], dict) and set(p["only"]) <= {"unit_types", "weapons", "bmd"}), cid, f"{path}.only",
              "must be unit_types, weapons and/or bmd")
        _need(p["intercept"] is None or (_is_int(p["intercept"]) and 1 <= p["intercept"] <= 20), cid, f"{path}.intercept", "must be null or between 1 and 20")
        _need(p.get("on_detect") in ("damage", "nullify"), cid, f"{path}.on_detect", "must be damage or nullify")

    def _check_attach(self, cid, att):
        """attach = {categories: [unit categories], types?: [type ids], needs_weapon?: weapon key}, or {any: true} for a card
        whose notes name a host unit but no kind of unit (any own unit). `any` is expanded here into every unit category, so
        the rest of the engine and the page only ever see a plain category list."""
        cats = {t["category"] for t in self.unit_cat.types.values()}  # every category that units.json defines
        if isinstance(att, dict) and att.get("any") is True and "categories" not in att:  # "any own unit": list them all
            att["categories"] = sorted(cats)  # mutates the validated copy, never the file
        _need(isinstance(att, dict) and att.get("categories"), cid, "attach.categories", "must list unit categories (or set any: true)")
        for c in att["categories"]:
            _need(c in cats, cid, "attach.categories", f"unknown unit category '{c}'")
        for t in att.get("types", []):
            _need(t in self.unit_cat.types, cid, "attach.types", f"unknown unit type '{t}'")
        _need(set(att) <= {"categories", "types", "needs_weapon", "any"}, cid, "attach", "unknown key")  # any: see the docstring

    def _check_effect(self, cid, path, e, d, in_choice=False):
        """Check one typed effect (recursively for a choice) and fill its defaults in place."""
        _need(isinstance(e, dict) and "type" in e, cid, path, "an effect needs a type")
        t = e["type"]
        _need(t in EFFECT_TYPES, cid, f"{path}.type", f"unknown effect type '{t}'")
        if "check" in e:
            _need(_is_int(e["check"]) and 1 <= e["check"] <= 20, cid, f"{path}.check", "must be between 1 and 20")
        if t == "modifier":  # a modifier changes the owner's own rolls unless it says "enemy"
            e.setdefault("who", "own")
        for k in REQUIRED.get(t, ()):
            _need(k in e, cid, f"{path}.{k}", "is required")
        if t == "attach_bonus":
            for k, spec in (("slots", ("key", "label", "start")), ("weapons", ("key", "kind", "label", "roll"))):
                for s in e.get(k, []):
                    for f in spec:
                        _need(f in s, cid, f"{path}.{k}", f"{f} is required")
            slots = {s["key"] for s in e.get("slots", [])}
            for w in e.get("weapons", []):
                _need(w["kind"] in WEAPON_KINDS, cid, f"{path}.weapons", f"unknown weapon kind '{w['kind']}'")
                _need(w.get("slot") is None or w["slot"] in slots, cid, f"{path}.weapons", f"unknown slot '{w.get('slot')}'")
                _need("bmd_roll" not in w or (_is_int(w["bmd_roll"]) and 1 <= w["bmd_roll"] <= 20), cid, f"{path}.weapons.bmd_roll", "must be between 1 and 20")
            for m in e.get("modifiers", []):
                self._check_effect(cid, f"{path}.modifiers", {**m, "type": "modifier"}, d)  # checked on a copy
        elif t == "card_strike":
            _need(_is_int(e["shots"]) and e["shots"] >= 1, cid, f"{path}.shots", "must be at least 1")
            _need(_is_int(e["roll"]), cid, f"{path}.roll", "must be a whole number")
            for flag in ("ballistic", "from_charges"):  # V0.92 flags, off by default
                e.setdefault(flag, False)
                _need(isinstance(e[flag], bool), cid, f"{path}.{flag}", "must be true or false")
            if e["from_charges"]:  # the strike draws on the card's pool of rolls
                _need(d["charges"] is not None and e["shots"] == d["charges"], cid, f"{path}.from_charges",
                      "needs a card with charges, and shots equal to charges")
        elif t == "roll_table":
            _need(e["track"] in ("influence", "enemy_network", "own_network"), cid, f"{path}.track", "must be influence, enemy_network or own_network")
            b = e["bands"]
            _need(isinstance(b, list) and b and all(isinstance(x, list) and len(x) == 2 and all(_is_int(v) for v in x) for x in b), cid, f"{path}.bands", "must be [[max_roll, delta], ...]")
            _need(all(b[i][0] < b[i + 1][0] for i in range(len(b) - 1)), cid, f"{path}.bands", "max rolls must be in ascending order")
            _need(b[-1][0] == 20, cid, f"{path}.bands", "the last band must end at 20")
            _need(b[0][0] >= 1, cid, f"{path}.bands", "bands start at 1")
        elif t in ("network_delta", "ap_delta", "modifier"):
            _need(e["who"] in ("own", "enemy"), cid, f"{path}.who", "must be own or enemy")
            _need(_is_int(e["delta"]), cid, f"{path}.delta", "must be a whole number")
            if t == "ap_delta":
                _need(e["tf"] in ("acting", "choose", "each", "others"), cid, f"{path}.tf", "must be acting, choose, each or others")
                _need(e["tf"] != "others" or e["who"] == "own", cid, f"{path}.tf", "'others' only works for your own team")
                _need(e["at"] in ("now", "next_turn"), cid, f"{path}.at", "must be now or next_turn")
                _need(e["tf"] != "acting" or e["who"] == "own", cid, f"{path}.tf", "'acting' only works for your own team")
            if t == "modifier":
                _need(isinstance(e["kinds"], list) and e["kinds"] and all(k in MOD_KINDS for k in e["kinds"]), cid, f"{path}.kinds", f"must list some of {', '.join(MOD_KINDS)}")
                e.setdefault("units", None)
                e.setdefault("against", None)
                e.setdefault("duration", "turn")
                e.setdefault("count", None)
                _need(e["units"] in (None, "host", "selected"), cid, f"{path}.units", "must be null, host or selected")
                _need(e["against"] in (None, "selected", "own_card"), cid, f"{path}.against", "must be null, selected or own_card")
                _need(e["duration"] in ("turn", "persistent"), cid, f"{path}.duration", "must be turn or persistent")
                cats = {t["category"] for t in self.unit_cat.types.values()}
                _need(all(c in cats for c in e.get("categories") or []), cid, f"{path}.categories", "unknown unit category")
                if e["against"] == "own_card":
                    _need(isinstance(e.get("pick_tags"), list) and e["pick_tags"] and all(x in TAGS for x in e["pick_tags"]), cid, f"{path}.pick_tags",
                          "against own_card needs pick_tags: the tags the picked card must have")
                if "block" in e["kinds"]:
                    _need(e.get("blocks") in BLOCKS, cid, f"{path}.blocks", f"must be one of {', '.join(BLOCKS)}")
                if "block" in e["kinds"] or "shield" in e["kinds"]:
                    _need(e["count"] is None or (_is_int(e["count"]) and e["count"] >= 1), cid, f"{path}.count", "must be null or at least 1")
                else:
                    _need(e["count"] is None, cid, f"{path}.count", "count only works with block and shield modifiers")
                if "shield" in e["kinds"]:
                    _need(_is_int(e.get("shield_check")) and 1 <= e["shield_check"] <= 20, cid, f"{path}.shield_check", "a shield needs shield_check between 1 and 20")
                    _need(e.get("consume") in (None, "discard"), cid, f"{path}.consume", "must be null or discard")
                _need("selected" not in (e["units"], e["against"]) or d["select"], cid, path, "'selected' needs the card to have a select")
                e.setdefault("consume", None)
                e.setdefault("halve", False)
                e.setdefault("extend_if_tags", None)
                _need(isinstance(e["halve"], bool), cid, f"{path}.halve", "must be true or false")
                _need(not e["halve"] or (e["kinds"] == ["lrs"] and e["delta"] == 0), cid, f"{path}.halve",
                      "halve needs kinds [lrs] and delta 0")
                _need(e["extend_if_tags"] is None or (isinstance(e["extend_if_tags"], list) and e["extend_if_tags"]
                                                       and all(x in TAGS for x in e["extend_if_tags"])), cid, f"{path}.extend_if_tags", "unknown tag")
                _need(e["units"] != "host" or path.startswith("on_attach") or d["attach"], cid, f"{path}.units", "'host' needs an attachable card")
        elif t == "influence_delta":
            _need(_is_int(e["delta"]), cid, f"{path}.delta", "must be a whole number")
        elif t == "nullify":
            _need(isinstance(e["tags"], list) and all(x in TAGS for x in e["tags"]), cid, f"{path}.tags", "unknown tag")
            _need(_is_int(e["count"]) and e["count"] >= 1, cid, f"{path}.count", "must be at least 1")
            e.setdefault("duration", "permanent")
            e.setdefault("exclude_tags", [])
            e.setdefault("attached", None)
            _need(e["duration"] in ("turn", "permanent"), cid, f"{path}.duration", "must be turn or permanent")
        elif t == "resupply":
            e.setdefault("source", "none")
            e.setdefault("over_cap", False)
            e.setdefault("categories", None)
            _need(e["source"] in ("none", "host"), cid, f"{path}.source", "must be none or host")
            _need(("each" in e) != ("total" in e) or (e["source"] == "host" and "each" not in e and "total" not in e), cid, path,
                  "give either each or total (a host-supplied resupply may give neither)")
            _need(e["team"] in ("own", "enemy"), cid, f"{path}.team", "must be own or enemy")
            _need(_is_int(e["count"]) and e["count"] >= 1, cid, f"{path}.count", "must be at least 1")
            cats = {t["category"] for t in self.unit_cat.types.values()}
            _need(e["categories"] is None or (isinstance(e["categories"], list) and all(c in cats for c in e["categories"])), cid,
                  f"{path}.categories", "unknown unit category")
        elif t == "torpedo":
            _need(e["shooter"] in ("own_sub", "card"), cid, f"{path}.shooter", "must be own_sub or card")
            _need(_is_int(e["attacks"]) and e["attacks"] >= 1, cid, f"{path}.attacks", "must be at least 1")
            _need(e["shooter"] != "card" or ("roll" in e and "asw_detect" in e), cid, path, "a card shooter needs roll and asw_detect")
        elif t == "asw":
            _need(_is_int(e["max_targets"]) and e["max_targets"] >= 1, cid, f"{path}.max_targets", "must be at least 1")
            e.setdefault("kill", engine.ASW_KILL_ROLL)
        elif t == "instruction":
            _need(isinstance(e["text"], str) and e["text"], cid, f"{path}.text", "must be text")
        elif t == "choice":
            _need(not in_choice, cid, path, "a choice can't contain another choice")
            _need(isinstance(e["options"], list) and e["options"], cid, f"{path}.options", "needs at least one option")
            for k, o in enumerate(e["options"]):
                _need(isinstance(o, dict) and o.get("label") and isinstance(o.get("effects"), list), cid, f"{path}.options[{k}]", "needs a label and effects")
                if o.get("detection") is not None:  # this option alone can be detected
                    self._check_detection(cid, f"{path}.options[{k}].detection", o["detection"])
                for j, sub in enumerate(o["effects"]):
                    self._check_effect(cid, f"{path}.options[{k}].effects[{j}]", sub, d, in_choice=True)
        elif t == "hand_random":
            e.setdefault("action", "discard")
            e.setdefault("count", 1)
            e.setdefault("duration", "turn")
            _need(e["action"] in ("reveal", "discard", "nullify"), cid, f"{path}.action", "must be reveal, discard or nullify")
        elif t == "dice":
            e.setdefault("fail", [])
            _need(_is_int(e["count"]) and e["count"] >= 1, cid, f"{path}.count", "must be at least 1")
            _need(_is_int(e["roll"]) and 1 <= e["roll"] <= 20, cid, f"{path}.roll", "must be between 1 and 20")
            self._check_branches(cid, path, e, d, ("success", "fail"))
        elif t == "opposed_roll":
            self._check_branches(cid, path, e, d, ("win", "lose"))
        elif t == "direct_damage":
            e.setdefault("amount", 1)
            e.setdefault("target", "selected")
            _need(_is_int(e["amount"]) and e["amount"] >= 1, cid, f"{path}.amount", "must be at least 1")
            _need(e["target"] == "selected", cid, f"{path}.target", "must be selected")
            _need(d["select"], cid, path, "direct_damage needs the card to have a select")
        elif t == "damage_host":
            e.setdefault("amount", 1)
            _need(_is_int(e["amount"]) and e["amount"] >= 1, cid, f"{path}.amount", "must be at least 1")
        elif t == "spawn_unit":
            ut = self.unit_cat.types.get(e["unit_type"])
            _need(ut is not None, cid, f"{path}.unit_type", f"unknown unit type '{e['unit_type']}'")
            _need(ut["team"] == d["team"], cid, f"{path}.unit_type", f"{e['unit_type']} is not a {d['team']} unit type")
            _need(isinstance(e["name"], str) and e["name"], cid, f"{path}.name", "must be text")
            e.setdefault("count", 1)
            _need(_is_int(e["count"]) and e["count"] >= 1, cid, f"{path}.count", "must be at least 1")
        elif t == "card_interceptor":
            _need(_is_int(e["attempts"]) and e["attempts"] >= 1, cid, f"{path}.attempts", "must be at least 1")
            _need(_is_int(e["roll"]) and 1 <= e["roll"] <= 20, cid, f"{path}.roll", "must be between 1 and 20")

    def _check_branches(self, cid, path, e, d, names):
        """The effect lists of a dice or opposed_roll effect: each must be a list, and none may hold a choice, a dice
        effect or a card strike (they would need input the player gave before the roll)."""
        for name in names:
            _need(isinstance(e[name], list), cid, f"{path}.{name}", "must be a list of effects")
            for j, sub in enumerate(e[name]):
                _need(isinstance(sub, dict) and sub.get("type") not in ("choice", "dice", "card_strike"), cid, f"{path}.{name}[{j}]",
                      "can't contain a choice, dice or card_strike effect")
                self._check_effect(cid, f"{path}.{name}[{j}]", sub, d, in_choice=True)

    # ------------------------------------------------------------ lookups and the UI form description

    def buyable(self, team) -> bool:
        """Does this team have any card it can buy?"""
        return any(c["team"] == team for c in self.cards.values())

    def get(self, card_id) -> dict:
        try:
            return self.cards[card_id]
        except KeyError:
            raise RuleError(f"Unknown card: {card_id}") from None

    @staticmethod
    def _needs(effects) -> dict:
        """The inputs a list of effects asks of the player (first effect of each kind)."""
        out = {}
        for e in effects:
            t = e["type"]
            if t == "dice":  # a nullify among the successes becomes an ordered priority list; the rest is picked at random
                inner = CardCatalog._needs(e["success"]).get("nullify")
                if inner and "nullify" not in out:
                    out["nullify"] = {**inner, "count": inner["count"] * e["count"], "priority": True}
            elif t == "modifier" and e.get("against") == "own_card" and "own_card" not in out:
                out["own_card"] = {"tags": e["pick_tags"]}
            elif t == "card_strike" and "strike" not in out:
                out["strike"] = {"shots": e["shots"], "categories": e.get("targets", {}).get("categories"),
                                 "from_charges": bool(e.get("from_charges"))}
            elif t == "nullify" and "nullify" not in out:
                out["nullify"] = {"tags": e["tags"], "exclude_tags": e["exclude_tags"], "count": e["count"], "attached": e["attached"]}
            elif t == "resupply" and "resupply" not in out:
                out["resupply"] = {k: e.get(k) for k in ("each", "total", "count", "team", "over_cap", "categories", "source")}
            elif t == "torpedo" and "torpedo" not in out:
                out["torpedo"] = {"shooter": e["shooter"], "attacks": e["attacks"]}
            elif t == "asw" and "asw" not in out:
                out["asw"] = {"max_targets": e["max_targets"]}
            elif t == "ap_delta" and e["tf"] == "choose" and "ap_tf" not in out:
                out["ap_tf"] = {"who": e["who"]}
        return out

    def form_spec(self, defn) -> dict:
        """What the UI must draw to use this card: option radios, unit pickers, target rows, supply rows, a task-force
        select, the confirm checkbox, plus the AP cost and the detection profile (for the defender's screen)."""
        spec = {"ap": 0 if defn["timing"] == "reaction" else 1 + defn["extra_ap"], "reaction": defn["timing"] == "reaction",
                "needs_attach": defn["attach"] is not None, "confirm": (defn["requires"] or {}).get("confirm"),
                "select": defn["select"], "detection": defn["detection"], "check": defn["check"], "options": None,
                "needs": self._needs([e for e in defn["effects"] if e["type"] != "choice"])}
        for e in defn["effects"]:
            if e["type"] == "choice":
                spec["options"] = [{"label": o["label"], "needs": self._needs(o["effects"]), "detection": o.get("detection"),
                                    "hands": bool(o.get("detection") or any(x["type"] == "card_strike" for x in o["effects"]))}
                                   for o in e["options"]]
        spec["strike"] = bool(spec["needs"].get("strike") or any(o["needs"].get("strike") for o in spec["options"] or []))
        spec["hands"] = bool(defn["detection"] or any(e["type"] == "card_strike" for e in defn["effects"]))  # card-level: the option's own value is option.hands
        return spec

    def to_json(self) -> dict:
        """Served by Api.card_catalog: every card with its form description."""
        return {"version": self.version, "categories": list(CATEGORIES),
                "cards": [{**c, "form": self.form_spec(c)} for c in self.cards.values()]}


_DEFAULT = None  # the shared catalog, built on first use (engine.new_game and end_turn need it without being handed one)


def default_catalog() -> CardCatalog:
    """The catalog from data/cards.json, loaded once."""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = CardCatalog()
    return _DEFAULT


# ---------------------------------------------------------------- small helpers

def _cc(cc):
    return cc or default_catalog()


def _foe(team) -> str:
    return engine.other_team(team)


def _randint(rng, a, b) -> int:
    """A random whole number a..b from the test's scripted dice, or the system source in a real game."""
    return (rng or engine._system_rng).randint(a, b)


def get_card(state, uid) -> dict:
    """A card instance by uid."""
    try:
        return state["cards"][uid]
    except KeyError:
        raise RuleError(f"Unknown card: {uid}") from None


def _name(state, card, cc=None) -> str:
    """The card's display name (falls back to its id if the catalog doesn't know it)."""
    d = _cc(cc).cards.get(card["card"])
    return d["name"] if d else card["card"]


def _hp_bonus(defn) -> int:
    """Extra host HP this card gives while attached."""
    return sum(e.get("hp", 0) for e in defn["on_attach"] if e["type"] == "attach_bonus")


def attached_cards(state, unit_id) -> list:
    """Cards on this unit that are still in the game."""
    return [c for c in state["cards"].values() if c["host"] == unit_id and c["status"] not in DEAD]


def has_unrevealed(state, unit_id) -> bool:
    """Does this unit carry a card its enemy hasn't seen?"""
    return any(not c["revealed"] for c in attached_cards(state, unit_id))


def resync_host_hp(state, unit_id):
    """After an umpire HP edit: remember the new HP so the sweep doesn't treat the edit as a hit."""
    for c in attached_cards(state, unit_id):
        c["host_hp"] = state["units"][unit_id]["hp"]


def _private(card, text, kind="info", public=None) -> dict:
    """An event about a card: private to its owner while unrevealed (no public text), otherwise public."""
    if card["revealed"]:
        return ev(kind, text)
    return ev(kind, text, team=card["owner"], public=public)


def reveal_card(state, uid, why, cc=None) -> list:
    """Mark a card revealed (it never goes back). Returns the public event, or nothing if it already was."""
    c = state["cards"].get(uid)
    if c is None or c["revealed"]:
        return []
    c["revealed"] = True
    host = state["units"][c["host"]]["name"] if c["host"] else None
    name = _name(state, c, cc)
    return [ev("info", f"{host}'s {name} is revealed ({why})" if host else f"{name} is revealed ({why})")]


def new_card(state, cc, card_id, owner) -> dict:
    """Create a card instance in the owner's hand."""
    defn = _cc(cc).get(card_id)
    # uid numbers are 2k+1 for Blue and 2k+2 for Red (k = that team's own counter), so a team can't count the other
    # team's hidden cards from the gaps in its own uids
    seq = state.setdefault("card_seq", {"blue": 0, "red": 0})
    n = 2 * seq[owner] + (1 if owner == "blue" else 2)
    seq[owner] += 1
    uid = f"c{n}"
    state["next_card"] = max(state["next_card"], n + 1)  # stays "1 + the highest uid number" (invariant S7)
    card = {"uid": uid, "card": defn["id"], "owner": owner, "host": None, "hp": defn["hp"], "status": "ready",
            "nullified_until": None, "charges": defn["charges"], "revealed": False, "deployed": False, "host_hp": None,
            "interceptor": None, "bought_turn": None,
            "defended_turn": None, "legacy_attach": False, "cap_rolls_turn": None, "cap_rolls_used": 0}  # bought_turn = the turn it was bought (None for an umpire-added card); interceptor = {left, roll, until_turn} while a card_interceptor effect is armed
    state["cards"][uid] = card
    return card


# ---------------------------------------------------------------- modifiers

def add_modifier(state, cc, card, spec, host=None, selected=(), while_active=False, own_card=None) -> dict:
    """Create a rating modifier from a card. spec follows the `modifier` effect: kinds, delta, who, units
    (null = the team, "host", "selected" or limited by categories), against ("selected" units, or "own_card": the
    owner's card named by own_card, which the modifier protects), card_tags, block / blocks, count, shield_check,
    consume, duration."""
    owner = card["owner"]
    team = owner if spec.get("who", "own") == "own" else _foe(owner)
    units = spec.get("units")
    if units == "host":
        units = [host["id"]] if host else []
    elif units == "selected":
        units = list(selected)
    elif spec.get("categories"):  # categories become a list of units when the modifier is created
        units = [u["id"] for u in state["units"].values() if u["team"] == team
                 and _cc(cc).unit_cat.types[u["type"]]["category"] in spec["categories"]]
    against = list(selected) if spec.get("against") == "selected" else None
    shield = "shield" in spec["kinds"]  # a shield only works while the card that armed it is in play
    m = {"id": state["next_modifier"], "source": card["uid"], "label": spec.get("label") or _name(state, card, cc),
         "team": team, "kinds": list(spec["kinds"]), "delta": spec.get("delta", 0), "units": units, "against": against,
         "card_tags": spec.get("card_tags"), "block": spec.get("block"),
         "ignore_bmd_penalty": bool(spec.get("ignore_bmd_penalty")),
         "until_turn": state["turn"] if spec.get("duration", "turn") == "turn" else None, "while_active": while_active or shield,
         "blocks": spec.get("blocks"), "uses_left": spec.get("count"), "shield_check": spec.get("shield_check"),
         "consume": spec.get("consume"), "against_cards": [own_card] if spec.get("against") == "own_card" and own_card else None,
         "halve": bool(spec.get("halve")), "extend_tags": spec.get("extend_if_tags"), "extended": False}
    state["next_modifier"] += 1
    state["modifiers"].append(m)
    return m


def _drop_modifiers(state, card):
    """Remove every modifier a card caused (it was destroyed, discarded or removed)."""
    state["modifiers"] = [m for m in state["modifiers"] if m["source"] != card["uid"]]


def card_roll_parts(state, cc, card, kind, base, target=None):
    """(rating, [(label, delta)]) of a card's own roll, e.g. a card strike: the base value after the owner's
    tactical network penalty, team-wide modifiers and modifiers scoped by card_tags. Also returns the modifiers used."""
    defn = _cc(cc).cards[card["card"]]
    parts, used = [], []
    if kind in engine.NETWORK_KINDS:
        pen = engine.network_penalty(state["network"][card["owner"]])
        if pen:
            parts.append(("network", -pen))
    tid = target["id"] if target else None
    for m in state["modifiers"]:
        if m["delta"] and engine.modifier_applies(state, m, card["owner"], kind, target=tid, tags=defn["tags"]):
            parts.append((m["label"], m["delta"]))
            used.append(m)
    cur = base + sum(d for _, d in parts)
    hm = engine.halve_modifier(state, card["owner"], kind, target=tid, tags=defn["tags"])  # Breaking Link 16: halve LRS once
    if hm and cur > 0:
        parts.append((hm["label"], cur // 2 - cur))
        used.append(hm)
    return base + sum(d for _, d in parts), parts, used


def card_roll(state, card, kind, base, target=None, cc=None) -> int:
    """A card's own rating (see card_roll_parts)."""
    return card_roll_parts(state, cc, card, kind, base, target)[0]


def _locked(state, card, defn):
    """The card_lock modifier that blocks this card, if any. By default it blocks cards still in the hand
    (block = "hand"); block = "all" also blocks attached cards. card_tags limits it to cards with those tags."""
    for m in state["modifiers"]:
        if engine.modifier_applies(state, m, card["owner"], "card_lock", tags=defn["tags"] if m["card_tags"] else None):
            if card["host"] is None or m["block"] == "all":
                return m
    return None


# ---------------------------------------------------------------- card life cycle

def _sync_host(state, cc, unit_id):
    """Rebuild a host's hp_bonus, card_slots and card_weapons from the cards attached to it. Slots of destroyed
    cards are dropped (and their supply), weapons of a nullified card are switched off but its bonus HP is kept, and
    HP above the new maximum is lowered."""
    cc = _cc(cc)
    u = state["units"][unit_id]
    slots, weapons, bonus = [], [], 0
    taken = {w["key"] for w in cc.unit_cat.types[u["type"]]["weapons"]}
    for c in attached_cards(state, unit_id):
        defn = cc.cards[c["card"]]
        off = engine.card_nullified(state, c)
        for e in defn["on_attach"]:
            if e["type"] != "attach_bonus":
                continue
            bonus += e.get("hp", 0)
            for s in e.get("slots", []):
                slots.append({"key": f"{c['uid']}.{s['key']}", "label": s["label"], "start": s["start"], "card": c["uid"]})
            for w in e.get("weapons", []):
                key = w["key"] if w["key"] not in taken else f"{w['key']}-{c['uid']}"  # keep weapon keys unique on the unit
                taken.add(key)
                weapons.append({"key": key, "kind": w["kind"], "label": w["label"], "roll": w["roll"],
                                "supply": f"{c['uid']}.{w['slot']}" if w.get("slot") else None, "card": c["uid"],
                                "bmd": bool(w.get("bmd")), "bmd_roll": w.get("bmd_roll"), "off": off})
    old = {s["key"] for s in u.get("card_slots", [])}
    u["card_slots"], u["card_weapons"], u["hp_bonus"] = slots, weapons, bonus
    for s in slots:  # a new slot starts full
        if s["key"] not in old:
            u["supply"].setdefault(s["key"], s["start"])
    for key in old - {s["key"] for s in slots}:  # a gone slot takes its supply with it
        u["supply"].pop(key, None)
    top = cc.unit_cat.types[u["type"]]["hp"] + bonus
    if u["hp"] > top:
        u["hp"] = top


def _attach(state, cat, cc, card, host):
    """Attach a card to a host: bonus HP, slots, weapons and host-scoped modifiers. Returns nothing; no phase rules."""
    defn = _cc(cc).cards[card["card"]]
    card["host"] = host["id"]
    if engine.is_alive(host):
        host["hp"] += _hp_bonus(defn)  # the bonus is extra health right now, not only a higher maximum
    for e in defn["on_attach"]:
        if e["type"] != "attach_bonus":
            continue
        for spec in e.get("modifiers", []):  # modifiers that come with a card are persistent unless they say otherwise
            add_modifier(state, cc, card, {**spec, "duration": spec.get("duration", "persistent")}, host=host, while_active=True)
        if e.get("ignore_bmd_penalty"):
            add_modifier(state, cc, card, {"kinds": ["intercept"], "delta": 0, "ignore_bmd_penalty": True, "units": "host",
                                           "duration": "persistent"}, host=host, while_active=True)
    _sync_host(state, cc, host["id"])
    card["host_hp"] = host["hp"]


def _check_attachable(state, cat, cc, card, defn, host):
    """Is this unit a legal host for the card (own unit, right category / type / weapon)? No phase rules here."""
    att = defn["attach"]
    if att is None:
        raise RuleError(f"{defn['name']} can't be attached to a unit")
    if host["team"] != card["owner"]:
        raise RuleError(f"{host['name']} is not one of {card['owner'].title()}'s units")
    t = engine.unit_type(cat, host)
    if t["category"] not in att["categories"]:
        raise RuleError(f"{defn['name']} can only attach to a {' or '.join(att['categories'])} unit, not {host['name']}")
    if att.get("types") and host["type"] not in att["types"]:
        raise RuleError(f"{defn['name']} can't attach to {host['name']} ({t['label']})")
    need = att.get("needs_weapon")
    if need and not any(w["key"] == need for w in t["weapons"]):
        raise RuleError(f"{defn['name']} needs a unit with {need}; {host['name']} has none")


def attach_card(state, cat, cc, uid, unit):
    """Attach a card from the hand to one of the owner's own units, alive and landed. Allowed during the owner's buy step
    (any own unit) or during the owner's activation in the engage phase (a host in the acting task force). Costs no AP.
    The event is private to the owner: an unplayed card is never shown to the other team."""
    engine.require_no_pending(state)
    card, cc = get_card(state, uid), _cc(cc)
    defn = cc.cards[card["card"]]
    if card["status"] != "ready":
        raise RuleError(f"{defn['name']} is {card['status']}")
    if card["host"] is not None:
        raise RuleError(f"{defn['name']} is already attached to {state['units'][card['host']]['name']}")
    host = engine.get_unit(state, unit)
    engine.require_ready(state, host)
    _check_attachable(state, cat, cc, card, defn, host)  # own unit, right category, type and weapon, before the timing rules
    phase = state.get("phase")
    if card.get("bought_turn") is not None and not card.get("legacy_attach"):  # V0.93: a bought card attaches in its own buy step only
        if phase != "buy" or state["buy_team"] != card["owner"] or card["bought_turn"] != state["turn"]:
            raise RuleError(f"{defn['name']} can only be attached in the buy step it was bought in")
    if phase == "buy":
        if state["buy_team"] != card["owner"]:
            raise RuleError(f"It is {state['buy_team'].title()}'s turn to buy")
    elif phase == "engage":
        if state["task_forces"][state["active_tf"]]["team"] != card["owner"]:
            raise RuleError("Cards are attached during your own activation")
        engine.require_acting(state, host)
    else:
        raise RuleError("Cards are attached while buying or during your activation's engagements")
    _attach(state, cat, cc, card, host)
    _log_use(state, cc, card, "attach")
    return [ev("info", f"{defn['name']} attached to {host['name']}", team=card["owner"])]


def _log_use(state, cc, card, how):
    """Record a card use or attach for the end screen: the card's name (so a card the umpire removes still reads right), the
    turn and the task force that was acting (None in the buy step)."""
    tf = state["task_forces"][state["active_tf"]]["name"] if state.get("phase") == "engage" or how == "use" else None
    entry = {"card": card["uid"], "id": card["card"], "name": _name(state, card, cc), "team": card["owner"],
             "turn": state["turn"], "tf": tf, "how": how}
    state.setdefault("card_uses", []).append(entry)
    return entry


def destroy_card(state, cc, card, why="destroyed") -> list:
    """Remove a card from play for good (HP 0, or its host died). An unrevealed card goes quietly."""
    if card["status"] in DEAD:
        return []
    card["status"], card["hp"] = "destroyed", 0
    host = card["host"]
    _drop_modifiers(state, card)
    if host:
        _sync_host(state, cc, host)
    return [_private(card, f"{_name(state, card, cc)} {why}")]


def damage_card(state, cc, card, n=1) -> list:
    """The card loses HP; at 0 it is destroyed."""
    card["hp"] = max(0, card["hp"] - n)
    if card["hp"] > 0:
        return [_private(card, f"{_name(state, card, cc)} hit: {card['hp']} HP left", "hit")]
    return destroy_card(state, cc, card, "hit: DESTROYED")


def discard_card(state, cc, card) -> list:
    """Discard a card (Cut the link): it is revealed, and named publicly."""
    card["status"], card["revealed"] = "discarded", True
    _drop_modifiers(state, card)
    if card["host"]:
        _sync_host(state, cc, card["host"])
    return [ev("info", f"{_name(state, card, cc)} is discarded")]


def nullify_card(state, cc, card, duration="permanent") -> list:
    """Make a card unusable, for this turn or for good (a card with nullify_max_turns is nullified for at most that many
    turns). The card is revealed. Its weapons switch off, but its bonus HP stays."""
    defn = _cc(cc).cards[card["card"]]
    until = state["turn"] if duration == "turn" else "permanent"
    if defn["nullify_max_turns"]:
        cap = state["turn"] + defn["nullify_max_turns"] - 1
        until = cap if until == "permanent" else min(until, cap)
    old = card["nullified_until"]  # a new nullify never shortens one that lasts longer
    if old == "permanent" or (isinstance(old, int) and until != "permanent" and old > until):
        until = old
    card["nullified_until"] = until
    card["revealed"] = True
    if card["host"]:
        _sync_host(state, cc, card["host"])
    how = "permanently" if until == "permanent" else f"until turn {until + 1}"
    return [ev("info", f"{_name(state, card, cc)} is nullified {how}")]


def turn_reset(state, cc=None, rng=None) -> list:
    """Run at the start of every turn: used cards are ready again, expired modifiers and card interceptors are dropped,
    turn-length nullifies end, effects scheduled for this turn happen (after the AP refill), and the on_turn_start
    effects of deployed cards run (Helo ASW), in uid order. rng feeds their dice."""
    cc = _cc(cc)
    events, ended = [], {}
    for c in state["cards"].values():
        if c["status"] == "used":
            c["status"] = "ready"
        icp = c.get("interceptor")
        if icp and icp["until_turn"] < state["turn"]:  # ready intercept rolls last only to the end of the turn they were armed
            c["interceptor"] = None
        until = c["nullified_until"]
        if isinstance(until, int) and until < state["turn"]:
            c["nullified_until"] = None
            if c["host"]:
                _sync_host(state, cc, c["host"])
            ended[_name(state, c, cc)] = c
    keep = []
    for m in state["modifiers"]:
        if m["until_turn"] is not None and m["until_turn"] < state["turn"]:
            src = state["cards"].get(m["source"])
            ended.setdefault(m["label"], src)
        else:
            keep.append(m)
    state["modifiers"] = keep
    for label, src in ended.items():
        events.append(ev("info", f"Turn {state['turn']}: {label} effect ended") if src is None or src["revealed"]
                      else ev("info", f"Turn {state['turn']}: {label} effect ended", team=src["owner"]))
    due = [s for s in state["scheduled"] if s["turn"] <= state["turn"]]
    state["scheduled"] = [s for s in state["scheduled"] if s["turn"] > state["turn"]]
    for s in due:
        events += _apply_ap(state, s["team"], s["delta"], s["tfs"], s["label"])
    for c in sorted(state["cards"].values(), key=lambda c: int(c["uid"][1:])):  # deployed cards act on their own at turn start
        defn = cc.cards.get(c["card"])  # a card the catalog doesn't know (a test's custom card) has no turn-start effects
        if defn is None or not c.get("deployed") or c["status"] in DEAD or engine.card_nullified(state, c) or not defn["on_turn_start"]:
            continue
        if c["host"] and not engine.is_alive(state["units"][c["host"]]):
            continue
        ctx = _make_ctx(state, None, cc, c, defn, _new_plan(), None, rng, events)
        _run_effects(ctx, defn["on_turn_start"])  # the card was revealed when it was used, so these events are public
    return events


def sweep(state, cc=None, seen=()) -> list:
    """Run after every action. A card dies with its host (HP 0). A card with bonus HP is revealed when its host loses
    HP (otherwise the other team would see 'hit: 2 HP left' on a unit it was shown as 2/2). Then host_hp is updated.
    `seen` = the events of this action: a host that died after a public non-lethal "hit" line also reveals its card."""
    cc = _cc(cc)
    events = []
    for c in list(state["cards"].values()):
        if c["host"] is None or c["status"] in DEAD:
            continue
        host = state["units"][c["host"]]
        if not engine.is_alive(host):
            # If extra HP absorbed hits on the way down, the public log showed "N HP left" on a unit the other team
            # thought was lower: reveal the card. A kill with no such hit line (ASW, umpire) stays quiet.
            if not c["revealed"] and _hp_bonus(cc.cards[c["card"]]) and any(
                    e["kind"] == "hit" and e["text"].startswith(f"{host['name']} hit:") for e in seen):
                events += reveal_card(state, c["uid"], "extra HP", cc)
            events += destroy_card(state, cc, c, f"destroyed with {host['name']}")
    for c in state["cards"].values():
        if c["host"] is None or c["status"] in DEAD:
            continue
        host = state["units"][c["host"]]
        if not c["revealed"] and _hp_bonus(cc.cards[c["card"]]) and c["host_hp"] is not None and host["hp"] < c["host_hp"]:
            events += reveal_card(state, c["uid"], "extra HP", cc)
        c["host_hp"] = host["hp"]
    return events


# ---------------------------------------------------------------- buying

def buy_card(state, cc, team, card_id):
    """Buy a card for command points during the buy step. Costs no AP. The event is private to the buyer."""
    cc = _cc(cc)
    team = engine.team_key(team)  # an umpire buy without a team gives a clear error, not a crash
    if state.get("phase") != "buy":
        raise RuleError("Cards can only be bought at the start of the game and at the start of turns 3 and 5")
    if not cc.buyable(team):
        raise RuleError(f"{team.title()} has no cards to buy yet")
    if state["buy_team"] != team:
        raise RuleError(f"It is {state['buy_team'].title()}'s turn to buy")
    defn = cc.get(card_id)
    if defn["team"] != team:
        raise RuleError(f"{defn['name']} is not a {team.title()} card")
    held = held_copy(state, team, card_id)
    if held:
        raise RuleError(f"{team.title()} already holds {defn['name']} ({held_where(state, held)}). A team holds one copy of each card: "
                        "buy it again once it is used up, destroyed or discarded")
    have = state["command_points"][team]
    if defn["cost"] > have:
        raise RuleError(f"Not enough command points: {defn['name']} costs {defn['cost']} CP, {team.title()} has {have}")
    if defn["attach"] is not None and not any(  # V0.93: a card that attaches needs a unit that can carry it
            _can_carry(state, engine_cat(cc), cc, team, defn, u) for u in state["units"].values()):
        raise RuleError(f"{defn['name']} can't be bought: no {team.title()} unit can carry it")
    state["command_points"][team] = have - defn["cost"]
    card = new_card(state, cc, card_id, team)
    card["bought_turn"] = state["turn"]
    return [ev("info", f"{team.title()} bought {defn['name']} for {defn['cost']} CP ({state['command_points'][team]} left)", team=team)]


def engine_cat(cc):
    """The unit catalog that goes with a card catalog."""
    return cc.unit_cat


def _can_carry(state, cat, cc, team, defn, host) -> bool:
    """Could this living, landed own unit carry a card of this definition (the attach rules, ignoring timing)?"""
    if host["team"] != team or not engine.is_alive(host) or not engine.tf_in_play(engine.task_force_of(state, host["id"]) or {}):
        return False
    try:
        _check_attachable(state, cat, cc, {"owner": team}, defn, host)
    except RuleError:
        return False
    return True


def unbuy_card(state, cat, cc, team, uid) -> list:
    """Take a card bought in this buy step back out of the cart: detach it (host HP drops by its bonus, never below 1),
    delete it and its use records, and refund the full cost. card_seq is not rolled back, so uids are never reused."""
    cc = _cc(cc)
    team = engine.team_key(team)
    if state.get("phase") != "buy":
        raise RuleError("Cards can only be removed from the cart while buying")
    if state["buy_team"] != team:
        raise RuleError(f"It is {state['buy_team'].title()}'s turn to buy")
    card = state["cards"].get(uid)
    if card is None or card["owner"] != team:
        raise RuleError(f"Unknown card: {uid}")
    defn = cc.cards[card["card"]]
    if card.get("bought_turn") != state["turn"]:
        raise RuleError(f"{defn['name']} was not bought in this buy step")
    host_id = card["host"]
    bonus = _hp_bonus(defn)
    _drop_modifiers(state, card)
    del state["cards"][uid]
    state["card_uses"] = [x for x in state.get("card_uses", []) if x["card"] != uid]
    for item in [k for k in state.get("trackers", {}).get(team, {}) if k == f"card:{uid}" or k.startswith(f"card:{uid}:")]:
        del state["trackers"][team][item]  # a removed card leaves no tracker history behind (it would show in the end-of-game reveal)
    if host_id:
        host = state["units"][host_id]
        if engine.is_alive(host):
            host["hp"] = max(1, host["hp"] - bonus)  # the bonus HP goes away with the card
        _sync_host(state, cc, host_id)
        resync_host_hp(state, host_id)  # other cards on the host must not read this drop as a hit
    state["command_points"][team] += defn["cost"]
    return [ev("info", f"{team.title()} removed {defn['name']} from the cart: +{defn['cost']} CP ({state['command_points'][team]} left)", team=team)]


# ---------------------------------------------------------------- using a card

def effective_detection(defn, option):
    """The detection profile that applies to this use: the card's own, else the chosen choice option's (or None)."""
    if defn["detection"]:
        return defn["detection"]
    for e in defn["effects"]:
        if e["type"] == "choice" and option is not None and 0 <= option < len(e["options"]):
            return e["options"][option].get("detection")
    return None


def _need_effects(defn, option) -> list:
    """The effects that decide what the player must supply: the plain ones plus the chosen option's."""
    out = []
    for e in defn["effects"]:
        if e["type"] == "choice":
            if option is None or not 0 <= option < len(e["options"]):
                raise RuleError(f"Choose an option for {defn['name']}")
            out += e["options"][option]["effects"]
        else:
            out.append(e)
    return out


def _flat(effects):
    """Every effect including those inside the options of a choice."""
    for e in effects:
        yield e
        if e["type"] == "choice":
            for o in e["options"]:
                yield from o["effects"]


def _ap_cost(defn) -> int:
    """Action points one use of this card costs: 0 for a reaction card (free, played out of turn), else 1 plus the card's
    extra_ap (Offensive cyber is 2). Attaching a card never costs AP, so this is only asked for a use."""
    return 0 if defn["timing"] == "reaction" else 1 + defn["extra_ap"]


def _enemy_ready(state, uid, owner, what="target"):
    """An enemy unit that is alive and landed."""
    u = engine.get_unit(state, uid)
    engine.require_ready(state, u)
    if u["team"] == owner:
        raise RuleError(f"{u['name']} is on your own team: pick an enemy {what}")
    return u


def _new_plan() -> dict:
    """An empty plan (what a use needs from the player): used by on_turn_start effects, which have no input."""
    return {"option": None, "targets": [], "units": [], "cards": [], "supply": [], "sub": None, "attacks": [],
            "subs": [], "tf": None, "confirm": False, "own_card": None}


def _plan(state, cat, cc, card, defn, payload) -> dict:
    """Validate the player's input for a use and return it in normal form (ids and ints only, so it can wait in
    state["pending"]). Checks everything that does not need a die roll; changes nothing."""
    owner, foe = card["owner"], _foe(card["owner"])
    option = None
    if any(e["type"] == "choice" for e in defn["effects"]):
        if payload.get("option") is None or payload.get("option") == "":
            raise RuleError(f"Choose an option for {defn['name']}")
        option = whole_number(payload.get("option"), "Option")
        if option in options_off(state, cc, card):
            raise RuleError("No revealed enemy aviation card to nullify")
    top = _need_effects(defn, option)
    effects = list(_walk_branches(top))  # the chosen option's effects, and the branches of dice / opposed_roll
    in_dice = {id(x) for x in _dice_branch_effects(top)}
    plan = {**_new_plan(), "option": option, "confirm": bool(payload.get("confirm"))}
    sel = defn["select"]
    if sel and sel["when"] == "after":  # the units are picked in a follow-up step, once the dice have rolled
        plan["units"] = None
    elif sel:  # the units a hex effect or modifier applies to
        plan["units"] = _pick_units(state, cat, sel, owner, payload.get("units"), exact=True, name=defn["name"])
    for e in effects:
        t = e["type"]
        if t == "card_strike":
            rows = {}
            for row in payload.get("targets") or []:
                n = whole_number(row.get("shots"), "Shots")
                if not n:
                    continue
                u = _enemy_ready(state, row.get("unit"), owner)
                cats = e.get("targets", {}).get("categories")
                if cats and cat.types[u["type"]]["category"] not in cats:
                    raise RuleError(f"{defn['name']} can't target {u['name']}: it hits {' or '.join(cats)} units only")
                rows[u["id"]] = rows.get(u["id"], 0) + n
            total = sum(rows.values())
            if e.get("from_charges"):  # a pool of rolls: any 1..charges-left per use
                if not 1 <= total <= card["charges"]:
                    raise RuleError(f"Assign 1 to {card['charges']} shot(s) ({card['charges']} left)")
            elif total != e["shots"]:
                raise RuleError(f"Assign exactly {e['shots']} shot(s) to targets (assigned {total})")
            plan["targets"] = [{"unit": uid, "shots": n} for uid, n in rows.items()]
        elif t == "nullify":
            plan["cards"] = _plan_nullify_picks(state, cc, owner, e, payload, in_dice=id(e) in in_dice)
        elif t == "modifier" and e.get("against") == "own_card":
            own = state["cards"].get(payload.get("own_card"))
            want = " or ".join(e["pick_tags"])
            if (own is None or own["owner"] != owner or own["status"] in DEAD
                    or not set(e["pick_tags"]) & set(cc.cards[own["card"]]["tags"])):
                raise RuleError(f"Pick one of your own {want} cards")
            plan["own_card"] = own["uid"]
        elif t == "resupply":
            plan["supply"] = _plan_resupply(state, cat, card, defn, e, payload)
        elif t == "torpedo" and e["shooter"] == "own_sub":
            sub = engine.get_unit(state, payload.get("sub"))
            engine.require_ready(state, sub)
            engine.require_acting(state, sub)
            if sub["team"] != owner or cat.types[sub["type"]]["category"] != "sub":
                raise RuleError("Pick one of your own submarines")
            engine.require_not_blocked(state, sub)
            engine.weapon(cat, sub, "torpedo", "torpedo")
            rows = payload.get("attacks") or []
            if not 1 <= len(rows) <= e["attacks"]:
                raise RuleError(f"Give 1 to {e['attacks']} torpedo attack(s)")
            for row in rows:
                tgt = _enemy_ready(state, row.get("target"), owner, "ship")
                engine.check_torpedo_target(cat, tgt, row.get("distance"))
                plan["attacks"].append({"target": tgt["id"], "distance": whole_number(row.get("distance"), "Distance")})
            plan["sub"] = sub["id"]
        elif t == "torpedo":  # the card is its own sub: it only needs targets
            rows = payload.get("attacks") or []
            if not 1 <= len(rows) <= e["attacks"]:
                raise RuleError(f"Give 1 to {e['attacks']} torpedo attack(s)")
            for row in rows:
                tgt = _enemy_ready(state, row.get("target"), owner, "ship")
                engine.check_torpedo_target(cat, tgt, row.get("distance"))
                plan["attacks"].append({"target": tgt["id"], "distance": whole_number(row.get("distance"), "Distance")})
        elif t == "asw":
            subs = list(dict.fromkeys(payload.get("subs") or []))
            if not 1 <= len(subs) <= e["max_targets"]:
                raise RuleError(f"Pick 1 to {e['max_targets']} enemy submarine(s) to search for")
            for sid in subs:
                s = _enemy_ready(state, sid, owner, "submarine")
                if cat.types[s["type"]]["category"] != "sub":
                    raise RuleError(f"{s['name']} is not a submarine")
            plan["subs"] = subs
        elif t == "ap_delta" and e["tf"] == "choose":
            i = whole_number(payload.get("tf"), "Task force")
            side = owner if e["who"] == "own" else foe
            if i >= len(state["task_forces"]) or state["task_forces"][i]["team"] != side:
                raise RuleError(f"Pick one of {side.title()}'s task forces")
            plan["tf"] = i
    return plan


def _walk_branches(effects):
    """The effects themselves plus the effects inside the branches of dice and opposed_roll (input they need is
    collected up front, before any roll)."""
    for e in effects:
        yield e
        if e["type"] == "dice":
            yield from _walk_branches(e["success"] + e["fail"])
        elif e["type"] == "opposed_roll":
            yield from _walk_branches(e["win"] + e["lose"])


def _dice_branch_effects(effects) -> list:
    """The effects that sit inside a dice effect's branches (their picks are a priority list of any length)."""
    return [x for e in effects if e["type"] == "dice" for x in e["success"] + e["fail"]]


def _pick_units(state, cat, sel, owner, picked, exact, name) -> list:
    """Validate units picked for a card's select: alive, landed, on the right side and in the right categories.
    exact=True demands exactly min(count, eligible); otherwise any number up to count (None = no limit) is fine."""
    side = _foe(owner) if sel["team"] == "enemy" else owner
    eligible = [u["id"] for u in state["units"].values() if u["team"] == side and engine.is_alive(u)
                and engine.tf_in_play(engine.task_force_of(state, u["id"]) or {}) and (
                    not sel.get("categories") or cat.types[u["type"]]["category"] in sel["categories"])]
    picked = list(dict.fromkeys(picked or []))
    if exact:
        need = min(sel["count"], len(eligible))
        if len(picked) != need or any(p not in eligible for p in picked):
            raise RuleError(f"Select {need} {sel['team']} unit(s) for {name}")
        return picked
    if any(p not in eligible for p in picked):
        raise RuleError(f"Select {sel['team']} {' or '.join(sel.get('categories') or ['units'])} that are in play for {name}")
    if sel.get("count") is not None and len(picked) > sel["count"]:
        raise RuleError(f"Select at most {sel['count']} unit(s) for {name}")
    return picked


def _plan_nullify_picks(state, cc, owner, e, payload, in_dice) -> list:
    """The player's priority list of revealed cards to nullify. Every entry must be a revealed candidate. A plain
    nullify needs min(count, revealed) picks (the rest is filled at random); inside a dice effect any number up to the
    revealed candidates is fine, because how many dice succeed isn't known yet."""
    revealed = [c for c in _nullify_candidates(state, cc, owner, e) if c["revealed"]]
    picked = list(dict.fromkeys(payload.get("cards") or []))
    if any(p not in {c["uid"] for c in revealed} for p in picked):
        raise RuleError("Pick only revealed enemy cards that can be nullified")
    if not in_dice and revealed:
        need = min(e["count"], len(revealed))
        if len(picked) != need:
            raise RuleError(f"Choose {need} revealed card(s) to nullify")
    return picked


def _nullify_candidates(state, cc, owner, e) -> list:
    """Enemy cards a nullify effect could hit: matching tags (no tags = any card), not excluded, still in play (a spent
    card counts while it is deployed: Helo ASW), not already nullified for good."""
    out = []
    for c in state["cards"].values():
        defn = _cc(cc).cards[c["card"]]
        gone = c["status"] in DEAD or (c["status"] == "spent" and not c.get("deployed"))
        if c["owner"] == owner or gone or c["nullified_until"] == "permanent":
            continue
        if e["tags"] and not set(e["tags"]) & set(defn["tags"]) or set(e["exclude_tags"]) & set(defn["tags"]):
            continue
        if e["attached"] is not None and (c["host"] is not None) != e["attached"]:
            continue
        out.append(c)
    return out


def _plan_resupply(state, cat, card, defn, e, payload) -> list:
    """Check the units, slots and amounts a resupply card hands out: at most `count` distinct units of the allowed
    categories, each amount within `each` (or all within `total`), and no unit above its starting amount unless
    over_cap. With no each or total (a host-supplied resupply) only the host's supply and the caps limit it. Enemy
    resupply subtracts exactly `each`, whatever amount the payload gives."""
    owner = card["owner"]
    rows, seen = [], set()
    for row in payload.get("supply") or []:
        u = engine.get_unit(state, row.get("unit"))
        engine.require_ready(state, u)
        want = owner if e["team"] == "own" else _foe(owner)
        if u["team"] != want:
            raise RuleError(f"{u['name']} is not on the {want} team")
        if e["categories"] and cat.types[u["type"]]["category"] not in e["categories"]:
            raise RuleError(f"{defn['name']} only works on {' or '.join(e['categories'])} units, not {u['name']}")
        if u["id"] in seen:
            raise RuleError(f"{u['name']} is listed twice")
        seen.add(u["id"])
        slot = row.get("slot")
        if slot not in u["supply"]:
            raise RuleError(f"{u['name']} has no supply slot {slot}")
        n = whole_number(row.get("amount"), "Amount")
        if e["team"] == "enemy" and "each" in e:
            n = e["each"]  # the drained amount is fixed by the card
        if n < 1:
            raise RuleError("Amount must be at least 1")
        if "each" in e and n > e["each"]:
            raise RuleError(f"{defn['name']} gives at most {e['each']} to each unit")
        cap = engine.slot_def(cat, u, slot)["start"]
        if e["team"] == "own" and not e["over_cap"] and n > cap - u["supply"][slot]:
            raise RuleError(f"{u['name']} can only take {cap - u['supply'][slot]} more (full is {cap})")
        rows.append({"unit": u["id"], "slot": slot, "amount": n})
    if not 1 <= len(rows) <= e["count"]:
        raise RuleError(f"Give supply to 1 to {e['count']} unit(s)")
    if "total" in e and sum(r["amount"] for r in rows) > e["total"]:
        raise RuleError(f"{defn['name']} gives {e['total']} supply in total")
    if e["source"] == "host":
        if card["host"] is None:
            raise RuleError(f"{defn['name']} must be attached to a supply unit first")
        if sum(r["amount"] for r in rows) > state["units"][card["host"]]["supply"]["s1"]:
            raise RuleError(f"{state['units'][card['host']]['name']} doesn't have that much supply")
    return rows


def _needs_defender(defn, plan) -> bool:
    """A card needs the other team to respond if it has a detection profile (on the card, or on the chosen option) or strikes."""
    return effective_detection(defn, plan["option"]) is not None or any(e["type"] == "card_strike" for e in _need_effects(defn, plan["option"]))


def use_card(state, cat, cc, uid, payload, rng=None):
    """Use a card. Checks (nothing pending, status, nullify, card lock, requires, attachment, timing, payload), then AP.
    A card with a detection profile or a strike is declared and waits for the other team (state["pending"]); any other
    card resolves at once."""
    payload = payload or {}
    engine.require_no_pending(state)
    card, cc = get_card(state, uid), _cc(cc)
    defn = cc.cards[card["card"]]
    name = defn["name"]
    if state.get("phase") == "buy":
        raise RuleError("Finish buying cards first")
    if defn["uses"] is None:
        raise RuleError(f"{name} has no use button: it only attaches to a unit")
    if card["status"] == "used":
        raise RuleError(f"{name} was already used this turn")
    if card["status"] != "ready":
        raise RuleError(f"{name} is {card['status']}")
    if engine.card_nullified(state, card):
        raise RuleError(f"{name} is nullified")
    lock = _locked(state, card, defn)
    if lock:
        raise RuleError(f"{name} is blocked by {lock['label']}")
    req = defn["requires"] or {}
    if "network_max" in req and state["network"][card["owner"]] > req["network_max"]:
        raise RuleError(f"{name} needs the tactical network at {req['network_max']} cube(s) or fewer")
    if req.get("confirm") and not payload.get("confirm"):
        raise RuleError(f"Confirm first: {req['confirm']}")
    if defn["attach"] and card["host"] is None:
        raise RuleError(f"{name} must be attached to a unit first")
    if defn["timing"] == "action":  # an action card: the owner's activation, in the engage phase, host in the acting task force
        engine.require_phase(state, "engage")
        acting = state["task_forces"][state["active_tf"]]["team"]
        if acting != card["owner"]:
            raise RuleError(f"It is {acting.title()}'s activation: {name} can't be used now")
        if card["host"]:
            engine.require_acting(state, state["units"][card["host"]])
    plan = _plan(state, cat, cc, card, defn, payload)
    engine.check_ap(state, _ap_cost(defn), name)
    card["revealed"] = True  # set at declaration, so the defender's screen can name the card
    if _needs_defender(defn, plan):
        foe = _foe(card["owner"])
        state["pending"] = {"kind": "card", "attacker": card["owner"], "defender": foe, "card": uid, "payload": plan}
        shots = sum(t["shots"] for t in plan["targets"])
        what = f": {shots} shot(s) at {len(plan['targets'])} target(s)" if shots else ""
        return [ev("info", f"{card['owner'].title()} uses {name}{what}. Waiting for {foe.title()}.")]
    return _resolve(state, cat, cc, card, plan, None, rng, announce=True)


def commit_card(state, cat, cc, defense, rng=None):
    """The defender's step for a waiting card use: defense = {detect: {unit, weapon}?, intercepts: [...]}. Clears the
    pending use first so the normal strike code can run, and puts it back if that refuses."""
    pend = state.get("pending")
    if not pend or pend["kind"] != "card":
        raise RuleError("No card use is waiting")
    state["pending"] = None
    try:
        return _resolve(state, cat, _cc(cc), get_card(state, pend["card"]), pend["payload"], defense or {}, rng, announce=False)
    except Exception:
        state["pending"] = pend
        raise


def pending_card_incoming(state, cc=None) -> dict:
    """What the defender may see of a waiting card use: its name, detection profile, any BMD penalty and the per-target
    shot totals. Never the payload (selected units, supply rows) or who is firing."""
    pend = state["pending"]
    cc = _cc(cc)
    card = get_card(state, pend["card"])
    defn = cc.cards[card["card"]]
    totals = [{"target": t["unit"], "name": state["units"][t["unit"]]["name"], "shots": t["shots"]}
              for t in pend["payload"]["targets"]]
    strike = next((e for e in _flat(_need_effects(defn, pend["payload"]["option"])) if e["type"] == "card_strike"), None)
    bmd = strike.get("bmd_penalty") if strike else None
    ballistic = bool(strike and (strike.get("ballistic") or strike.get("bmd_penalty")))
    return {"card_name": defn["name"], "detection": effective_detection(defn, pend["payload"]["option"]), "bmd_penalty": bmd,
            "ballistic": ballistic, "targets": totals, "tags": list(defn["tags"])}


def pending_select_view(state, cc=None) -> dict:
    """What the owner may see of a waiting card selection: the card's name and the select rule (team, categories, count)."""
    pend = state["pending"]
    card = get_card(state, pend["card"])
    defn = _cc(cc).cards[card["card"]]
    return {"card_name": defn["name"], "select": defn["select"]}


def commit_select(state, cat, cc, units, rng=None):
    """The owner's follow-up step after a roll that opened a selection (select.when == "after"): pick the units the
    deferred effects apply to (any number up to select.count, zero is fine). Clears the pending selection, runs the
    deferred effects (they carry no checks), sweeps and returns the events."""
    pend = state.get("pending")
    if not pend or pend["kind"] != "card_select":
        raise RuleError("No card selection is waiting")
    cc = _cc(cc)
    card = get_card(state, pend["card"])
    defn = cc.cards[card["card"]]
    plan = copy.deepcopy(pend["payload"])
    if len(set(units or [])) != len(units or []):
        raise RuleError("A unit is listed twice")
    plan["units"] = _pick_units(state, cat, defn["select"], card["owner"], units, exact=False, name=defn["name"])
    state["pending"] = None
    events = []
    ctx = _make_ctx(state, cat, cc, card, defn, plan, None, rng, events)
    names = ", ".join(state["units"][u]["name"] for u in plan["units"]) or "no units"
    events.append(ev("info", f"{defn['name']}: {card['owner'].title()} selected {names}"))
    _run_effects(ctx, pend["deferred"])
    events += sweep(state, cc, events)
    return events


def _check_defense(state, cat, card, defn, plan, defense, cc=None) -> dict:
    """Validate the defender's response before anything is spent: the detecting unit and weapon (1 supply) and the
    intercept rows (every attempt costs supply). Returns {respond: (unit, weapon)|None, intercepts: [...]}."""
    owner, foe = card["owner"], _foe(card["owner"])
    strikes = any(e["type"] == "card_strike" for e in _need_effects(defn, plan["option"]))
    prof = effective_detection(defn, plan["option"])
    demand, respond = {}, None
    det = defense.get("detect")
    if det and det.get("unit"):
        if not prof:
            raise RuleError(f"{defn['name']} can't be detected")
        u = engine.get_unit(state, det["unit"])
        engine.require_ready(state, u)
        if u["team"] != foe:
            raise RuleError(f"{u['name']} is not on the defending team")
        w = engine.weapon(cat, u, det.get("weapon"))
        by = prof["by"]
        # For now any air-defense unit also acts as a fighter: an intercept weapon answers fighter and ada profiles
        if not ((w["kind"] == "intercept" and ({"fighter", "ada"} & set(by))) or (w["kind"] == "lrs" and "lrs" in by)):
            raise RuleError(f"{u['name']} can't detect {defn['name']} with {w['label']}")
        if not responder_allowed(cat, u, w, prof):  # V0.93: a satellite only answers to certain responders
            raise RuleError(only_text(defn))
        if w["kind"] == "intercept":
            engine.require_can_intercept(state, u)  # a unit blocked from intercepting can't respond with an intercept weapon either
        engine.require_not_defended(state, u)  # one defence per unit per turn
        respond = (u, w)
        demand[(u["id"], w["key"])] = 1
    rows = defense.get("intercepts") or []
    if prof and prof.get("only"):  # every intercept row (unit or card) must pass the card's `only` rule, strike or not
        for i in rows:
            if i.get("card") is not None:
                c = state["cards"].get(i["card"])
                if c is None or c["owner"] != foe:
                    raise RuleError(f"Unknown card: {i['card']}")
                if whole_number(i.get("attempts"), "Intercept attempts"):
                    raise RuleError(only_text(defn))
                continue
            d = engine.get_unit(state, i.get("unit"))
            if d["team"] != foe:
                raise RuleError(f"{d['name']} is not on the defending team")
            dw = engine.weapon(cat, d, i.get("weapon"), "intercept")
            if whole_number(i.get("attempts"), "Intercept attempts") and not responder_allowed(cat, d, dw, prof):
                raise RuleError(only_text(defn))
    intercepts = rows if strikes else []
    pool = engine._intercept_pool(state, cat, intercepts, {foe}, demand, attacker_tags=defn["tags"], cc=cc)
    engine.check_supply(state, cat, demand)  # detection supply and every intercept attempt, together
    return {"respond": respond, "intercepts": intercepts, "pool": pool}


def _make_ctx(state, cat, cc, card, defn, plan, defense, rng, events) -> dict:
    """The dict every handler gets: the state, catalogs, the card and its plan, the rng and the event list."""
    return {"state": state, "cat": cat or cc.unit_cat, "cc": cc, "card": card, "defn": defn, "plan": plan, "defense": defense,
            "rng": rng, "ev": events, "owner": card["owner"], "foe": _foe(card["owner"]), "last_check": None, "missed": False}


def _resolve(state, cat, cc, card, plan, defense, rng, announce):
    """Pay, mark the use, run the detection check, then the card-level check and the card's effects, then open a
    selection if one was deferred, then sweep. Returns the events."""
    defn = cc.cards[card["card"]]
    owner = card["owner"]
    events = [ev("info", f"{owner.title()} uses {defn['name']}")] if announce else []
    checked = _check_defense(state, cat, card, defn, plan, defense or {}, cc) if defense is not None else None
    events += engine.spend_ap(state, _ap_cost(defn), defn["name"])
    if checked:  # every declared intercept attempt costs supply, even if detection destroys the card before it fires
        engine._spend_pool(state, checked["pool"])
    card["revealed"] = True
    use_entry = _log_use(state, cc, card, "use")
    if defn["charges"] is not None:  # a card with charges is spent after its last one
        pool_use = any(e.get("from_charges") for e in _flat(_need_effects(defn, plan["option"])) if e["type"] == "card_strike")
        card["charges"] -= sum(t["shots"] for t in plan["targets"]) if pool_use else 1  # a from_charges strike spends the rolls it fires
    if defn["uses"] == "per_turn":
        card["status"] = "used"
    if defn["uses"] == "once" or (defn["charges"] is not None and card["charges"] <= 0):
        card["status"] = "spent"
    if defn["on_turn_start"]:  # a card with start-of-turn effects stays in play after it is "spent" (Helo ASW)
        card["deployed"] = True
    ctx = _make_ctx(state, cat, cc, card, defn, plan, checked, rng, events)
    prof = effective_detection(defn, plan["option"])
    if prof:
        events.append(ev("info", f"{defn['name']} may be detected by {' or '.join(prof['by'])} (detect ≤{prof['detect']})"))
        detection_check(ctx, prof)
    if card["status"] not in DEAD and not engine.card_nullified(state, card):
        if defn["check"] is None or _check(ctx, {"check": defn["check"]}, any(_effect_nullifies(ctx, e) for e in defn["effects"])):
            _run_effects(ctx, defn["effects"])
    use_entry["ok"] = card["status"] not in DEAD and not engine.card_nullified(state, card) and not ctx["missed"]
    events += _extend_pairs(state, cc, owner)
    unused = sum(p["left"] for p in checked["pool"]) if checked and not ctx.get("fired") else 0
    if unused:
        events.append(ev("info", f"{unused} intercept attempt(s) not needed; their supply is still spent"))
    if ctx.get("deferred"):  # a "selected" effect waits for the player to pick the units, now that the dice have rolled
        state["pending"] = {"kind": "card_select", "attacker": owner, "defender": owner, "card": card["uid"],
                            "payload": plan, "deferred": ctx["deferred"]}
        events.append(ev("info", f"{owner.title()}: select the units for {defn['name']}"))
    events += sweep(state, cc, events)
    return events


def _extend_pairs(state, cc, owner) -> list:
    """Breaking Link 16 style pairing: a live modifier of the owner's card with extend_tags that ends this turn lasts one
    more turn (once) if another card of the owner's, with one of those tags, succeeded this turn. Works in either order of play."""
    events = []
    for m in state["modifiers"]:
        src = state["cards"].get(m["source"])
        if not m.get("extend_tags") or m.get("extended") or m["until_turn"] != state["turn"] or src is None or src["owner"] != owner:
            continue
        mate = next((u for u in state.get("card_uses", []) if u.get("ok") and u["team"] == owner and u["turn"] == state["turn"]
                     and u["card"] != m["source"] and set(_cc(cc).cards[u["id"]]["tags"]) & set(m["extend_tags"])), None)
        if mate:
            m["until_turn"] += 1
            m["extended"] = True
            events.append(ev("info", f"{m['label']} lasts until the end of turn {m['until_turn']} (paired with {mate['name']})"))
    return events


def detection_check(ctx, profile=None):
    """The defender's detect-then-intercept response to a card with a detection profile (the card's, or the chosen
    option's). response = ctx["defense"]["respond"] is (unit, weapon) or None. Detection succeeds on d20 <= detect;
    then the intercept succeeds on d20 <= the profile's intercept, or the responder's own effective rating, plus the
    responder team's card_attack modifiers (and nullify-kind ones when the profile nullifies; each counts once, and a
    modifier that protects one card counts only for that card). A hit damages the card (−1 HP, destroyed at 0) or
    nullifies it for good, as the profile says."""
    state, cc, card, defn, events, rng = ctx["state"], ctx["cc"], ctx["card"], ctx["defn"], ctx["ev"], ctx["rng"]
    prof = profile or defn["detection"]
    resp = (ctx["defense"] or {}).get("respond")
    if resp is None:
        events.append(ev("info", f"{ctx['foe'].title()} does not respond"))
        return
    u, w = resp
    u["defended_turn"] = state["turn"]  # answering a card is this unit's defence for the turn
    r = d20(rng)  # the detect roll is free: supply is spent only if detection succeeds (V0.93)
    if not succeeds(r, prof["detect"]):
        events.append(ev("miss", f"{u['name']} detect roll {r} > {prof['detect']}: {defn['name']} not detected"))
        return
    events.append(ev("info", f"{u['name']} detect roll {r} ≤ {prof['detect']}: {defn['name']} detected"))
    if prof["intercept"] is not None:
        rating, parts = prof["intercept"], []
    else:
        rating, parts = engine.roll_parts(state, u, w)
    kinds = ("card_attack", "nullify") if prof["on_detect"] == "nullify" else ("card_attack",)
    for m in state["modifiers"]:
        if m["delta"] and any(engine.modifier_applies(state, m, u["team"], k, tags=defn["tags"], card=card["uid"]) for k in kinds if k in m["kinds"]):
            parts.append((m["label"], m["delta"]))
            rating += m["delta"]
            events += reveal_card(state, m["source"], "used in a roll", cc)
    if w.get("card"):
        events += reveal_card(state, w["card"], "used in a roll", cc)
    engine.spend(u, w)  # the intercept roll costs 1 supply
    ir = d20(rng)
    shown = engine.format_rating(prof["intercept"] if prof["intercept"] is not None else w["roll"], rating, parts)[1:]
    if not succeeds(ir, rating):
        events.append(ev("miss", f"{u['name']} intercept roll {ir} > {shown}: {defn['name']} gets through"))
        return
    events.append(ev("intercept", f"{u['name']} intercept roll {ir} ≤ {shown}: {defn['name']} intercepted"))
    if prof["on_detect"] == "damage":
        events += damage_card(state, cc, card)
    else:
        events += nullify_card(state, cc, card, "permanent")


# ---------------------------------------------------------------- effects

def _effect_nullifies(ctx, e) -> bool:
    """Does this effect try to nullify (or hand_random-nullify) a card? Then the owner's nullify-kind modifiers change its
    check. A choice counts when the chosen option does."""
    t = e["type"]
    if t == "nullify" or (t == "hand_random" and e["action"] == "nullify"):
        return True
    if t == "choice":
        opt = ctx["plan"]["option"]
        return opt is not None and any(_effect_nullifies(ctx, x) for x in e["options"][opt]["effects"])
    if t == "dice":
        return any(_effect_nullifies(ctx, x) for x in e["success"])
    return False


def _check_value(ctx, v, nullifies) -> int:
    """The value a roll must make after the owner's modifiers: card_check ones (scoped by the card's tags) and, when the
    roll nullifies a card, nullify-kind ones. Each modifier counts once; its source card is revealed."""
    state, card = ctx["state"], ctx["card"]
    kinds = ("card_check", "nullify") if nullifies else ("card_check",)
    for m in state["modifiers"]:
        if m["delta"] and any(engine.modifier_applies(state, m, card["owner"], k, tags=ctx["defn"]["tags"]) for k in kinds if k in m["kinds"]):
            v += m["delta"]
            ctx["ev"] += reveal_card(state, m["source"], "used in a roll", ctx["cc"])
    return v


def _check(ctx, e, nullifies=False) -> bool:
    """An effect with a "check" first rolls a d20: it happens only on a roll at or under the value (a natural 1 always
    succeeds). card_check modifiers change the value, and so do nullify-kind ones when the effect nullifies a card.
    The roll and the final value are kept in ctx["last_check"] for the per-target deltas of a nullify."""
    v = e.get("check")
    if v is None:
        return True
    v = _check_value(ctx, v, nullifies)
    r = d20(ctx["rng"])
    ctx["last_check"] = (r, v)
    name = ctx["defn"]["name"]
    if succeeds(r, v):
        ctx["ev"].append(ev("info", f"Card {name}: rolled {r} ≤ {v}"))
        return True
    ctx["ev"].append(ev("miss", f"Card {name}: rolled {r} > {v}, no effect"))
    ctx["missed"] = True  # the use did not fully succeed (Breaking Link 16 pairing looks at this)
    return False


def _defers(ctx, e) -> bool:
    """Is this effect waiting for units that the player selects after the roll?"""
    sel = ctx["defn"]["select"]
    return bool(sel and sel["when"] == "after" and ctx["plan"]["units"] is None and _refers_selected(e))


def _run_effects(ctx, effects):
    """Run each effect: its check first, then its handler. An effect that needs the units selected after the roll is not
    run now: it is kept in ctx["deferred"] for commit_select."""
    for e in effects:
        if _defers(ctx, e):
            ctx.setdefault("deferred", []).append(e)
            continue
        if not _check(ctx, e, _effect_nullifies(ctx, e)):
            continue
        handler = HANDLERS.get(e["type"])
        if handler is None:
            raise RuleError(f"{e['type']} effects are not implemented yet")
        handler(ctx, e)


def _h_card_strike(ctx, e):
    """The card fires `shots` LRS rolls at the assigned targets against the defender's intercept pool. The defender's
    supply was checked up front; the attempts are spent now, because the card really fires."""
    state, cat, cc, card = ctx["state"], ctx["cat"], ctx["cc"], ctx["card"]
    events = ctx["ev"]
    foe = ctx["foe"]
    pool = (ctx["defense"] or {}).get("pool", [])  # validated and already paid for in _resolve
    ctx["fired"] = True
    ctx_roll = ({"bmd_penalty": e.get("bmd_penalty") or 0, "ballistic": True}
                if e.get("bmd_penalty") or e.get("ballistic") else None)  # ballistic: PATRIOT uses its BMD roll
    shots = []
    for t in ctx["plan"]["targets"]:
        target = state["units"][t["unit"]]
        eff, parts, used = card_roll_parts(state, cc, card, "lrs", e["roll"], target)
        for m in used:
            events += reveal_card(state, m["source"], "used in a roll", cc)
        shots.append({"who": ctx["defn"]["name"], "label": "LRS", "eff": eff, "target": target, "n": t["shots"],
                      "text": engine.format_rating(e["roll"], eff, parts)})
    if e.get("bmd_penalty"):
        events.append(ev("info", f"{foe.title()} intercepts are −{e['bmd_penalty']} against {ctx['defn']['name']} (BMD)"))
    engine._fire(state, shots, pool, events, ctx["rng"], ctx_roll, record=("card_strike", ctx["owner"]))


def _use_up(state, m):
    """A block or shield modifier with a limited count loses one use; with none left a block is removed (a shield
    stays but is skipped: modifier_applies ignores uses_left == 0)."""
    if m.get("uses_left") is None:
        return
    m["uses_left"] -= 1
    if m["uses_left"] <= 0 and "block" in m["kinds"]:
        state["modifiers"] = [x for x in state["modifiers"] if x["id"] != m["id"]]


def _find_block(state, team, what, unit=None):
    """The live block modifier of `what` that protects `team` (or `unit`), if any."""
    return next((m for m in state["modifiers"] if m.get("blocks") == what
                 and engine.modifier_applies(state, m, team, "block", unit=unit)), None)


def _add_cubes(ctx, team, delta, label):
    """Add cubes to a team's tactical network (delta > 0), unless a network_add block of that team cancels the whole
    attempt (it is used up). label is the text before the change, e.g. 'Attacking AI:'."""
    state = ctx["state"]
    m = _find_block(state, team, "network_add")
    if m:
        ctx["ev"] += reveal_card(state, m["source"], "used in a roll", ctx["cc"])
        _use_up(state, m)
        ctx["ev"].append(ev("info", f"{m['label']} blocks {ctx['owner'].title()}'s attempt to add {delta} cube{'' if delta == 1 else 's'}"))
        return
    old = state["network"][team]
    state["network"][team] = old + delta
    ctx["ev"].append(ev("info", f"{label} {team.title()} network {old} → {state['network'][team]}"))


def _influence_blocked(ctx) -> bool:
    """A Censorship-style block of the enemy: the attempt to move the influence meter is nullified (the block is used up)."""
    state = ctx["state"]
    m = _find_block(state, ctx["foe"], "influence")
    if not m:
        return False
    ctx["ev"] += reveal_card(state, m["source"], "used in a roll", ctx["cc"])
    _use_up(state, m)
    ctx["ev"].append(ev("info", f"{m['label']} blocks {ctx['owner'].title()}'s attempt to move the influence meter"))
    return True


def _h_roll_table(ctx, e):
    """Roll 1 d20 and apply the first band whose max roll is at or above it: to the influence meter (counted from the
    owner's side, so Red's gain is negative), or to a team's tactical network (it can't go below 0; cubes added to the
    enemy can be blocked)."""
    state, owner, foe, name = ctx["state"], ctx["owner"], ctx["foe"], ctx["defn"]["name"]
    r = d20(ctx["rng"])
    delta = next(d for top, d in e["bands"] if r <= top)
    if e["track"] == "influence":
        if _influence_blocked(ctx):
            return
        ctx["ev"] += engine.change_influence(state, delta if owner == "blue" else -delta, f"{name} (rolled {r})")
        return
    team = foe if e["track"] == "enemy_network" else owner
    if team == foe and delta > 0:
        _add_cubes(ctx, team, delta, f"{name}: rolled {r},")
        return
    old = state["network"][team]
    state["network"][team] = max(0, old + delta)
    ctx["ev"].append(ev("info", f"{name}: rolled {r}, {team.title()} network {old} → {state['network'][team]}"))


def _h_network_delta(ctx, e):
    """Add or remove tactical network cubes (not below 0). Adding cubes to the enemy can be blocked."""
    state = ctx["state"]
    team = ctx["foe"] if e["who"] == "enemy" else ctx["owner"]
    if team == ctx["foe"] and e["delta"] > 0:
        _add_cubes(ctx, team, e["delta"], f"{ctx['defn']['name']}:")
        return
    old = state["network"][team]
    state["network"][team] = max(0, old + e["delta"])
    ctx["ev"].append(ev("info", f"{ctx['defn']['name']}: {team.title()} network {old} → {state['network'][team]}"))


def _apply_ap(state, team, delta, tfs, label) -> list:
    """Add or remove action points (never below 0) on the given task forces (per_tf mode) or the team pool."""
    mode = state["ap_rules"]["mode"]
    if mode == "off":
        return [ev("info", "Action points are off: no effect")]
    if mode == "team":
        state["ap_pool"][team] = max(0, state["ap_pool"][team] + delta)
        return [ev("ap", f"{label}: {team.title()} pool {delta:+d} AP ({state['ap_pool'][team]} now)")]
    out = []
    for i in tfs:
        tf = state["task_forces"][i]
        tf["ap"] = max(0, tf["ap"] + delta)
        out.append(ev("ap", f"{label}: {tf['name']} {delta:+d} AP ({tf['ap']} now)"))
    return out


def _h_ap_delta(ctx, e):
    """Change action points now, or at the start of next turn (after the refill). An AP loss for the enemy first meets
    an ap_loss block of theirs (checked now, also for next_turn)."""
    state, name = ctx["state"], ctx["defn"]["name"]
    team = ctx["foe"] if e["who"] == "enemy" else ctx["owner"]
    mine = [i for i, tf in enumerate(state["task_forces"]) if tf["team"] == team]
    tfs = [state["active_tf"]] if e["tf"] == "acting" else [ctx["plan"]["tf"]] if e["tf"] == "choose" else mine
    delta = e["delta"]
    if e["tf"] == "others":  # the team's other playable task forces (not the acting one)
        tfs = [i for i in mine if i != state["active_tf"] and engine.playable(state, state["task_forces"][i])]
    if state["ap_rules"]["mode"] == "off":
        ctx["ev"].append(ev("info", "Action points are off: no effect"))
        return
    if e["tf"] == "others":
        if not tfs:
            ctx["ev"].append(ev("info", f"{name}: no other task force, no effect"))
            return
        if state["ap_rules"]["mode"] == "team":
            delta *= len(tfs)  # one shared pool: every other task force adds its share
    if e["who"] == "enemy" and e["delta"] < 0:
        m = _find_block(state, team, "ap_loss")
        if m:
            ctx["ev"] += reveal_card(state, m["source"], "used in a roll", ctx["cc"])
            _use_up(state, m)
            ctx["ev"].append(ev("info", f"{m['label']} blocks the AP loss"))
            return
    if e["at"] == "next_turn":
        state["scheduled"].append({"turn": state["turn"] + 1, "team": team, "delta": delta, "tfs": tfs, "label": name})
        ctx["ev"].append(ev("info", f"{name}: {delta:+d} AP for {team.title()} at the start of next turn"))
    else:
        ctx["ev"] += _apply_ap(state, team, delta, tfs, name)


def _h_influence_delta(ctx, e):
    """Move the influence meter; delta is counted from the owner's side."""
    if _influence_blocked(ctx):
        return
    d = e["delta"] if ctx["owner"] == "blue" else -e["delta"]
    ctx["ev"] += engine.change_influence(ctx["state"], d, ctx["defn"]["name"])


def _target_delta(state, cc, rolling, target) -> tuple:
    """(change to the roll needed against one target card, the cards behind it): the live nullify-kind modifiers of the
    rolling team that protect that card (CAP option B), plus the target's own `resist` entries naming the rolling card
    (NGAD against Unmanned hacking)."""
    total, sources = 0, []
    defn = _cc(cc).cards[rolling["card"]]
    for m in state["modifiers"]:
        if m["delta"] and m.get("against_cards") is not None and engine.modifier_applies(
                state, m, rolling["owner"], "nullify", tags=defn["tags"], card=target["uid"]):
            total += m["delta"]
            sources.append(m["source"])
    for r in _cc(cc).cards[target["card"]]["resist"]:
        if r["by"] == rolling["card"]:
            total += r["delta"]
    return total, sources


def _shielded(ctx, target) -> bool:
    """True when a shield of the target's owner cancels this attack (nullify, discard) on `target`. The first matching
    live shield rolls d20 <= shield_check; either way it loses a use and may discard its source card. Automatic: the
    shielded team isn't at the screen."""
    state, cc = ctx["state"], ctx["cc"]
    tdefn = cc.cards[target["card"]]
    m = next((m for m in state["modifiers"] if engine.modifier_applies(state, m, target["owner"], "shield", tags=tdefn["tags"])), None)
    if m is None:
        return False
    src = state["cards"][m["source"]]
    r = d20(ctx["rng"])
    ok = succeeds(r, m["shield_check"])
    ctx["ev"] += reveal_card(state, src["uid"], "shield", cc) + reveal_card(state, target["uid"], "attacked", cc)
    if ok:
        ctx["ev"].append(ev("info", f"{m['label']} shields {_name(state, target, cc)}: rolled {r} ≤ {m['shield_check']}, attack nullified"))
    else:
        ctx["ev"].append(ev("miss", f"{m['label']} shields {_name(state, target, cc)}: rolled {r} > {m['shield_check']}, the shield fails"))
    _use_up(state, m)
    if m.get("consume") == "discard":
        ctx["ev"] += discard_card(state, cc, src)
    return ok


def _h_nullify(ctx, e):
    """Nullify enemy cards with matching tags (no tags = any card). The player's priority list of revealed cards goes
    first (those still candidates); any remaining count is filled at random (rng.randint(1, n)) from the other
    candidates, and a randomly picked card is revealed. Inside a dice effect the count is count × successes. Each target
    then meets, in order, its per-target delta (CAP option B, NGAD resist) and any shield. Nothing matching means no effect."""
    state, cc, rng = ctx["state"], ctx["cc"], ctx["rng"]
    times = ctx.get("times", 1)
    total = e["count"] * times
    cands = _nullify_candidates(state, cc, ctx["owner"], e)
    tag = " or ".join(e["tags"]) or "matching"
    if not cands:
        ctx["ev"].append(ev("info", f"{ctx['foe'].title()} has no {tag} card to nullify: no effect"))
        return
    by_uid = {c["uid"]: c for c in cands}
    picked = []
    for uid in ctx["plan"]["cards"]:  # the priority list: the first `total` entries that are still candidates
        if uid in by_uid and by_uid[uid] not in picked and len(picked) < total:
            picked.append(by_uid[uid])
    rest = [c for c in cands if c not in picked]
    while len(picked) < total and rest:
        picked.append(rest.pop(_randint(rng, 1, len(rest)) - 1))
    dice = sorted(ctx["dice"]) if ctx.get("dice") is not None else None
    deltas = {c["uid"]: _target_delta(state, cc, ctx["card"], c) for c in picked}
    if dice is not None:  # targets with a negative delta take their dice first
        picked.sort(key=lambda c: deltas[c["uid"]][0])
    for c in picked:
        delta, sources = deltas[c["uid"]]
        for src in sources:
            ctx["ev"] += reveal_card(state, src, "used in a roll", cc)
        if dice is not None:  # each target takes the lowest unused success die that also meets v + delta
            v = ctx["dice_v"] + delta
            die = next((d for d in dice if succeeds(d, v)), None)
            if die is None:
                ctx["ev"] += reveal_card(state, c["uid"], "attacked", cc)
                ctx["ev"].append(ev("miss", f"{_name(state, c, cc)} resists: no die of {', '.join(map(str, ctx['dice']))} makes ≤{v}"))
                continue
            dice.remove(die)
        elif delta and ctx.get("last_check"):  # a single check: the one die must meet v + delta (no new die is rolled)
            r, v = ctx["last_check"]
            if not succeeds(r, v + delta):
                ctx["ev"] += reveal_card(state, c["uid"], "attacked", cc)
                ctx["ev"].append(ev("miss", f"{_name(state, c, cc)} resists: rolled {r} > {v + delta}"))
                continue
        if _shielded(ctx, c):
            continue
        if c["status"] in DEAD:  # the shield discarded its own card (Logistics resiliency shielding itself) and then failed: nothing left to nullify
            continue
        ctx["ev"] += nullify_card(state, cc, c, e["duration"])


def _h_resupply(ctx, e):
    """Hand out (or, for an enemy team, take away) supply as the player assigned. The amounts are private to the
    owner's team; the other team sees only how many units were resupplied."""
    state, cat, name = ctx["state"], ctx["cat"], ctx["defn"]["name"]
    rows, lines = ctx["plan"]["supply"], []
    for r in rows:
        u = state["units"][r["unit"]]
        if e["team"] == "own":
            u["supply"][r["slot"]] += r["amount"]
        else:
            u["supply"][r["slot"]] = max(0, u["supply"][r["slot"]] - r["amount"])
        lines.append(f"{u['name']} {engine.slot_def(cat, u, r['slot'])['label']} {r['amount']:+d} ({u['supply'][r['slot']]})"
                     if e["team"] == "own" else f"{u['name']} {r['slot']} −{r['amount']}")
    if e["source"] == "host":
        state["units"][ctx["card"]["host"]]["supply"]["s1"] -= sum(r["amount"] for r in rows)
    verb = "resupplied" if e["team"] == "own" else "drained"
    ctx["ev"].append(ev("info", f"{name} {verb}: " + "; ".join(lines), team=ctx["owner"],
                        public=f"{name} {verb} {len(rows)} unit{'' if len(rows) == 1 else 's'}"))


def _h_modifier(ctx, e):
    """Add a rating modifier (this turn, or persistent). A modifier aimed at units selected after the roll that selected
    none does nothing."""
    state, cc = ctx["state"], ctx["cc"]
    if _refers_selected(e) and not ctx["plan"]["units"]:
        ctx["ev"].append(ev("info", f"{ctx['defn']['name']}: no units selected, no effect"))
        return
    m = add_modifier(state, cc, ctx["card"], e, selected=ctx["plan"]["units"] or [], own_card=ctx["plan"].get("own_card"))
    kinds = "/".join(m["kinds"])
    when = "this turn" if m["until_turn"] is not None else "from now on"
    names = ", ".join(state["units"][u]["name"] for u in m["units"]) if m["units"] is not None else None
    who = f"units {names}" if names else f"{m['team'].title()}"
    name = ctx["defn"]["name"]
    if m["halve"]:
        ctx["ev"].append(ev("info", f"{name}: {m['team'].title()} LRS ratings halved {when}"))
    elif "joint_fires" in m["kinds"]:
        ctx["ev"].append(ev("info", f"{name}: {m['team'].title()} units in other task forces may act {when}, paying from the acting task force's AP"))
    elif "card_lock" in m["kinds"]:
        tags = " or ".join(m["card_tags"]) if m["card_tags"] else "any"
        ctx["ev"].append(ev("info", f"{name}: {m['team'].title()} can't play {tags} cards {when}"))
    elif "block" in m["kinds"]:  # say what is blocked, not "block +0"
        text = {"intercept": f"{names or m['team'].title()} can't intercept {when}",
                "actions": f"{names or m['team'].title()} can't take core actions {when}",
                "network_add": f"the next enemy attempt to add cubes to {m['team'].title()}'s network {when} is blocked",
                "influence": f"every enemy attempt to move the influence meter {when} is blocked",
                "resupply": f"{names or m['team'].title()} can't resupply {when}",
                "ap_loss": f"the next enemy attack on {m['team'].title()}'s action points {when} is blocked"}.get(m.get("blocks"))
        ctx["ev"].append(ev("info", f"{name}: {text or 'block ' + when}"))
    elif "shield" in m["kinds"]:
        ctx["ev"].append(ev("info", f"{name}: shield armed: the next enemy card attack on {m['team'].title()}'s matching cards "
                                    f"is cancelled on a roll of 1-{m.get('shield_check')}"))
    else:
        ctx["ev"].append(ev("info", f"{name}: {kinds} {m['delta']:+d} for {who} {when}"))


def _h_torpedo(ctx, e):
    """Torpedo attacks: from the player's own sub (its torpedo rating, the normal ASW pre-check of ASW-capable
    targets), or from the card itself (its own roll; an ASW-capable target searches first with the card's asw_detect)."""
    state, cat, events, rng = ctx["state"], ctx["cat"], ctx["ev"], ctx["rng"]
    plan = ctx["plan"]
    if e["shooter"] == "own_sub":
        sub = state["units"][plan["sub"]]
        w = engine.weapon(cat, sub, "torpedo", "torpedo")
        for a in plan["attacks"]:
            if not engine.is_alive(sub):
                break  # sunk by an ASW search: no more torpedoes
            target = state["units"][a["target"]]
            if not engine.is_alive(target):
                events.append(ev("info", f"{target['name']} already destroyed: torpedo not fired"))
                continue
            engine._torpedo_shot(state, cat, sub, w, target, events, rng)
        return
    name = ctx["defn"]["name"]
    for a in plan["attacks"]:
        target = state["units"][a["target"]]
        asw = cat.types[target["type"]]["asw"]
        survive = 1 - engine.p_roll(e["asw_detect"]) * engine.p_roll(engine.ASW_KILL_ROLL) if asw else 1.0
        rec = engine._record(state, "card_torpedo", ctx["owner"], [name], target, 1, 0,
                             survive * engine.p_roll(e["roll"]) * (target["hp"] == 1))
        if asw:
            events.append(ev("info", f"{target['name']} is ASW-capable and searches first"))
            dr = d20(rng)
            if succeeds(dr, e["asw_detect"]):
                ar = d20(rng)
                events.append(ev("info", f"{target['name']} ASW: detect roll {dr} ≤ {e['asw_detect']}, {name} detected"))
                if succeeds(ar, engine.ASW_KILL_ROLL):
                    events.append(ev("kill", f"ASW attack roll {ar} ≤ {engine.ASW_KILL_ROLL}: {name} DESTROYED"))
                    events += destroy_card(state, ctx["cc"], ctx["card"])
                    return
                events.append(ev("miss", f"ASW attack roll {ar} > {engine.ASW_KILL_ROLL}: {name} evades"))
            else:
                events.append(ev("miss", f"{target['name']} ASW: detect roll {dr} > {e['asw_detect']}, {name} not detected"))
        r = d20(rng)
        if succeeds(r, e["roll"]):
            events.append(ev("info", f"{name} torpedo rolled {r} ≤ {e['roll']}: hit"))
            engine.damage(target, events)
        else:
            events.append(ev("miss", f"{name} torpedo rolled {r} > {e['roll']}: miss"))
        rec["killed"] = not engine.is_alive(target)


def _h_asw(ctx, e):
    """Search the chosen enemy subs: a detect roll against each sub's detect rating, then a kill roll (e["kill"])."""
    state, cat = ctx["state"], ctx["cat"]
    for sid in ctx["plan"]["subs"]:
        sub = state["units"][sid]
        rec = engine._record(state, "asw", ctx["owner"], [ctx["defn"]["name"]], sub, 1, 0,
                             engine.p_roll(cat.types[sub["type"]]["detect"]) * engine.p_roll(e["kill"]))
        engine._asw_check(cat, {"name": ctx["defn"]["name"]}, sub, ctx["ev"], ctx["rng"], kill=e["kill"])
        rec["killed"] = not engine.is_alive(sub)


def _h_instruction(ctx, e):
    """Print a rule for the table to carry out (the app has no map). Inside a dice branch {n} is the number of dice in
    the branch, and a branch with none prints nothing."""
    times = ctx.get("times")
    if times is not None and times < 1:
        return
    text = e["text"].replace("{n}", str(times)) if times is not None else e["text"]
    ctx["ev"].append(ev("instruction", f"TABLE: {text}"))


def _h_choice(ctx, e):
    """Run the option the player picked in the use payload (its own effects do their checks)."""
    _run_effects(ctx, e["options"][ctx["plan"]["option"]]["effects"])


def _h_hand_random(ctx, e):
    """Pick random cards from the enemy's hand (unattached cards that are ready or used), with rng.randint(1, n), then
    reveal, discard or nullify them. The picked card is revealed, and named publicly. A discard or nullify first meets
    the target's shield."""
    state, cc, rng = ctx["state"], ctx["cc"], ctx["rng"]
    hand = [c for c in state["cards"].values() if c["owner"] == ctx["foe"] and c["host"] is None and c["status"] in ("ready", "used")]
    if not hand:
        ctx["ev"].append(ev("info", f"{ctx['foe'].title()} has no cards in hand: no effect"))
        return
    for _ in range(min(e["count"], len(hand))):
        c = hand.pop(_randint(rng, 1, len(hand)) - 1)
        if e["action"] == "reveal":
            ctx["ev"] += reveal_card(state, c["uid"], "revealed by " + ctx["defn"]["name"], cc)
        elif _shielded(ctx, c):
            continue
        elif c["status"] in DEAD:  # the shield discarded its own card and failed: it is already gone
            continue
        elif e["action"] == "discard":
            ctx["ev"] += discard_card(state, cc, c)
        else:
            ctx["ev"] += nullify_card(state, cc, c, e["duration"])


def _h_dice(ctx, e):
    """Roll `count` d20: every die at or under the value (roll, plus the owner's card_check modifiers for this card and,
    when the successes nullify, nullify-kind ones) is a success. Run the success effects once with times = successes and
    the fail effects once with times = failures; a branch with times 0 doesn't run."""
    state, cc, rng, name = ctx["state"], ctx["cc"], ctx["rng"], ctx["defn"]["name"]
    v = _check_value(ctx, e["roll"], any(_effect_nullifies(ctx, x) for x in e["success"]))
    rolls = [d20(rng) for _ in range(e["count"])]
    good = [r for r in rolls if succeeds(r, v)]
    bad = [r for r in rolls if not succeeds(r, v)]
    ctx["ev"].append(ev("info", f"{name}: rolled {', '.join(map(str, rolls))} vs ≤{v}: {len(good)} success{'' if len(good) == 1 else 'es'}"))
    if not good:
        ctx["missed"] = True
    old = {k: ctx.get(k) for k in ("times", "dice", "dice_v")}
    ctx["dice_v"] = v
    for effects, times, dice in ((e["success"], len(good), sorted(good)), (e["fail"], len(bad), None)):
        if times:
            ctx["times"], ctx["dice"] = times, dice
            _run_effects(ctx, effects)
    for k, val in old.items():  # leave the context as it was
        if val is None:
            ctx.pop(k, None)
        else:
            ctx[k] = val


def _h_direct_damage(ctx, e):
    """Each unit the player selected loses `amount` HP (a destroyed one is skipped)."""
    state = ctx["state"]
    for uid in ctx["plan"]["units"] or []:
        u = state["units"][uid]
        if not engine.is_alive(u):
            ctx["ev"].append(ev("info", f"{u['name']} already destroyed"))
            continue
        engine.damage(u, ctx["ev"], e["amount"])


def _h_damage_host(ctx, e):
    """The card's host loses `amount` × times HP (the sweep then destroys the card with a dead host)."""
    state, card = ctx["state"], ctx["card"]
    host = state["units"][card["host"]] if card["host"] else None
    if host is None or not engine.is_alive(host):
        ctx["ev"].append(ev("info", f"{ctx['defn']['name']}: no host, no effect"))
        return
    engine.damage(host, ctx["ev"], e["amount"] * ctx.get("times", 1))


def _h_spawn_unit(ctx, e):
    """Create a new unit of the card's team and add it to the acting task force (the card is an action card, so its
    owner is acting). The table gets an instruction to place its counter."""
    state, cat, owner = ctx["state"], ctx["cat"], ctx["owner"]
    t = cat.types[e["unit_type"]]
    tf = state["task_forces"][state["active_tf"]]
    for _ in range(e.get("count", 1)):
        name, k = e["name"], 1
        while f"{owner}:{name}" in state["units"]:  # a second copy is named "... 2", then "... 3"
            k += 1
            name = f"{e['name']} {k}"
        uid = f"{owner}:{name}"
        state["units"][uid] = {"id": uid, "name": name, "team": owner, "type": t["id"], "hp": t["hp"],
                               "supply": {s["key"]: s["start"] for s in t["supplies"]}, "spawned_by": ctx["card"]["uid"],
                               "fired_turn": None, "defended_turn": None}
        tf["units"].append(uid)
        ctx["ev"].append(ev("instruction", f"TABLE: {name} joins {tf['name']}: place its counter on the map"))


def _h_opposed_roll(ctx, e):
    """Both teams roll a d20 (the owner first); the owner wins only on a strictly higher roll. Then the win or lose effects run."""
    rng, owner, foe, name = ctx["rng"], ctx["owner"], ctx["foe"], ctx["defn"]["name"]
    mine, theirs = d20(rng), d20(rng)
    won = mine > theirs
    ctx["ev"].append(ev("info", f"{name}: {owner.title()} rolled {mine}, {foe.title()} rolled {theirs}: {(owner if won else foe).title()} wins"))
    _run_effects(ctx, e["win"] if won else e["lose"])


def _h_card_interceptor(ctx, e):
    """Arm the card: `attempts` intercept rolls at `roll` that the owner's defenses may use until the end of this turn.
    The count and rating stay private to the owner (the public line only says it is armed)."""
    state, card, owner = ctx["state"], ctx["card"], ctx["owner"]
    card["interceptor"] = {"left": e["attempts"], "roll": e["roll"], "until_turn": state["turn"]}
    name = ctx["defn"]["name"]
    ctx["ev"].append(ev("info", f"{name}: {e['attempts']} intercept rolls at ≤{e['roll']} ready until the end of turn {state['turn']}",
                        team=owner, public=f"{name}: intercepts ready until the end of turn {state['turn']}"))


HANDLERS = {"card_strike": _h_card_strike, "roll_table": _h_roll_table, "network_delta": _h_network_delta,
            "ap_delta": _h_ap_delta, "influence_delta": _h_influence_delta, "nullify": _h_nullify,
            "resupply": _h_resupply, "modifier": _h_modifier, "torpedo": _h_torpedo, "asw": _h_asw,
            "instruction": _h_instruction, "choice": _h_choice, "hand_random": _h_hand_random,
            "dice": _h_dice, "direct_damage": _h_direct_damage, "damage_host": _h_damage_host,
            "spawn_unit": _h_spawn_unit, "opposed_roll": _h_opposed_roll, "card_interceptor": _h_card_interceptor,
            "attach_bonus": lambda ctx, e: None}  # attach_bonus only matters when a card is attached


# ---------------------------------------------------------------- umpire edits

def umpire_card_edit(state, cat, cc, p) -> list:
    """Umpire edits of card instances: card_add {team, card, host?} (no CP; any team), card_remove {card}, card_status
    {card, value}, card_hp {card, value}, card_nullify {card, value: null | "permanent" | last turn} and card_charges
    {card, value}. An edit of an unrevealed card is private to its owner."""
    cc, what = _cc(cc), p.get("what")
    if what == "card_add":
        team = engine.team_key(p.get("team"))
        card = new_card(state, cc, p.get("card"), team)
        text = f"Umpire added {cc.cards[card['card']]['name']} to {team.title()}"
        if p.get("host"):
            host = engine.get_unit(state, p["host"])
            _check_attachable(state, cat, cc, card, cc.cards[card["card"]], host)
            _attach(state, cat, cc, card, host)
            text += f" on {host['name']}"
        return [_private(card, text)]
    card = get_card(state, p.get("card"))
    name = _name(state, card, cc)
    if what == "card_remove":
        host = card["host"]
        _drop_modifiers(state, card)
        del state["cards"][card["uid"]]
        if host:
            _sync_host(state, cc, host)
        return [_private(card, f"Umpire removed {name}")]
    if what == "card_attach":  # the umpire attaches regardless of timing
        if card["status"] != "ready":  # a destroyed / spent card must not come back into play through an attach (as attach_card)
            raise RuleError(f"{name} is {card['status']}")
        if card["host"] is not None:
            raise RuleError(f"{name} is already attached to {state['units'][card['host']]['name']}")
        host = engine.get_unit(state, p.get("unit"))
        _check_attachable(state, cat, cc, card, cc.cards[card["card"]], host)
        _attach(state, cat, cc, card, host)
        _log_use(state, cc, card, "attach")
        return [ev("info", f"Umpire attached {name} to {host['name']}", team=card["owner"])]
    if what == "card_status":
        if p.get("value") not in ("ready", "used", "spent", "destroyed", "discarded"):
            raise RuleError("Status must be ready, used, spent, destroyed or discarded")
        card["status"] = p["value"]
        if p["value"] in DEAD:
            _drop_modifiers(state, card)
        if card["host"]:
            _sync_host(state, cc, card["host"])
        text = f"Umpire set {name} to {p['value']}"
    elif what == "card_hp":
        card["hp"] = whole_number(p.get("value"), "Card HP")
        if card["hp"] == 0:
            card["status"] = "destroyed"
            _drop_modifiers(state, card)
            if card["host"]:
                _sync_host(state, cc, card["host"])
        text = f"Umpire set {name} HP to {card['hp']}"
    elif what == "card_nullify":
        v = p.get("value")
        card["nullified_until"] = None if v in (None, "", "none") else "permanent" if v == "permanent" else whole_number(v, "Turn")
        if card["host"]:
            _sync_host(state, cc, card["host"])
        text = f"Umpire set {name} nullified until {card['nullified_until']}"
    elif what == "card_charges":
        card["charges"] = whole_number(p.get("value"), "Charges")
        text = f"Umpire set {name} charges to {card['charges']}"
    else:
        raise RuleError(f"Unknown umpire edit {what}")
    return [_private(card, text)]


# ---------------------------------------------------------------- what each viewer may see

def visible_card(c, view) -> bool:
    """A player sees their own cards and the enemy's revealed ones; the umpire (and a finished game) sees all."""
    return view == "all" or c["owner"] == view or c["revealed"]


def card_view(state, cc, c, view="all") -> dict:
    """A card instance as the page gets it (no host_hp: that is bookkeeping). `deployed` and `spawned` (the units it
    created) are about a played card. `interceptor` (how many intercept rolls are ready) is only for the owner and the
    umpire."""
    d = _cc(cc).cards[c["card"]]
    out = {"uid": c["uid"], "card": c["card"], "name": d["name"], "owner": c["owner"], "host": c["host"], "hp": c["hp"],
           "status": c["status"], "nullified_until": c["nullified_until"], "charges": c["charges"], "revealed": c["revealed"],
           "deployed": bool(c.get("deployed")),
           "spawned": [u["id"] for u in state["units"].values() if u.get("spawned_by") == c["uid"]]}
    if view in (c["owner"], "all"):
        out["interceptor"] = c.get("interceptor")
        out["options_off"] = options_off(state, cc, c)
        out["defended_turn"] = c.get("defended_turn")
        out["bought_turn"] = c.get("bought_turn")
        out["legacy_attach"] = bool(c.get("legacy_attach"))
        if d.get("cap_intercept"):  # a CAP card shows how many intercept rolls it has left this turn
            out["intercept_rolls_left"] = (0 if c["status"] in DEAD or engine.card_nullified(state, c)
                                           else cap_rolls_left(state, c, d["cap_intercept"]))
    return out


def public_cards(state, cc, view) -> list:
    """The cards list for a viewer: no hand count, and nothing about an unrevealed enemy card."""
    return [card_view(state, cc, c, view) for c in state["cards"].values() if visible_card(c, view)]


def public_modifiers(state, view) -> list:
    """Modifiers for a viewer: those of unrevealed cards are left out of the other team's view, and a modifier that
    protects named cards (against_cards) lists only the revealed ones to a viewer who isn't its owner."""
    out = []
    for m in state["modifiers"]:
        src = state["cards"].get(m["source"])
        if view == "all" or (src and (src["owner"] == view or src["revealed"])):
            row = {k: v for k, v in m.items()}
            if view != "all":
                row.pop("id", None)  # gaps in the ids would reveal hidden attach-bonus modifiers
            if row.get("against_cards") is not None and view not in ("all", src["owner"] if src else None):
                row["against_cards"] = [u for u in row["against_cards"] if state["cards"].get(u, {}).get("revealed")]
            out.append(row)
    return out
