"""Rules engine: dice, supply checks, combat adjudication and turn flow.

Every action takes the game state (a plain dict, so it saves straight to JSON)
and the unit catalog, mutates the state in place, and returns a list of events
({"kind": ..., "text": ...}) describing each roll for the UI and the game log.
A d20 succeeds when it rolls at or under the unit's rating, and a natural 1 always succeeds.
"""
import copy
import random

ASW_KILL_ROLL = 10   # a detected sub is sunk on d20 <= 10
TORPEDO_RANGE = 2    # torpedoes reach ships up to 2 hexes away
INFLUENCE_MIN, INFLUENCE_MAX = -10, 10   # the influence meter: Blue wins at +10, Red wins at -10
NETWORK_KINDS = ("lrs", "intercept")     # weapon kinds that the tactical network penalty applies to
BUY_TURNS = (1, 3, 5)                    # cards can only be bought at the start of the game and of turns 3 and 5

_system_rng = random.SystemRandom()


class RuleError(ValueError):
    """An action the rules don't allow; the message is shown to the player."""


def d20(rng=None) -> int:
    return (rng or _system_rng).randint(1, 20)


def ev(kind: str, text: str, team=None, public=None) -> dict:
    """An event for the log. With a team, the full text is private to that team and `public` is what
    everyone else sees (no public text means the other team doesn't see the event at all)."""
    e = {"kind": kind, "text": text}
    if team:
        e["team"], e["public"] = team, public
    return e


# ---------------------------------------------------------------- lookups

def get_unit(state, uid):
    try:
        return state["units"][uid]
    except KeyError:
        raise RuleError(f"Unknown unit: {uid}") from None


def is_alive(u) -> bool:
    return u["hp"] >= 1


def unit_type(cat, u) -> dict:
    return cat.types[u["type"]]


def unit_weapons(cat, u) -> list:
    """The type's weapons plus the weapons granted by attached cards (not those of a nullified card)."""
    return unit_type(cat, u)["weapons"] + [w for w in u.get("card_weapons", []) if not w.get("off")]


def slot_def(cat, u, key) -> dict:
    """A supply slot {key, label, start} of a unit: a slot from an attached card, else one of its type's."""
    for s in u.get("card_slots", []):
        if s["key"] == key:
            return s
    return cat.supply_def(u["type"], key)


def max_hp(cat, u) -> int:
    """The type's HP plus the extra HP from attached cards."""
    return unit_type(cat, u)["hp"] + u.get("hp_bonus", 0)


def weapon(cat, u, key, kind=None) -> dict:
    for w in unit_weapons(cat, u):
        if w["key"] == key and (kind is None or w["kind"] == kind):
            return w
    raise RuleError(f"{u['name']} has no {kind or key} weapon")


def first_weapon(cat, u, kind):
    return next((w for w in unit_weapons(cat, u) if w["kind"] == kind), None)


def supply_left(u, w):
    """Rolls left for a weapon; None means unlimited."""
    return None if w["supply"] is None else u["supply"][w["supply"]]


def spend(u, w, n=1):
    if w["supply"] is not None:
        u["supply"][w["supply"]] -= n


def damage(u, events, n=1):
    u["hp"] = max(0, u["hp"] - n)
    if is_alive(u):
        events.append(ev("hit", f"{u['name']} hit: {u['hp']} HP left"))
    else:
        events.append(ev("kill", f"{u['name']} hit: DESTROYED"))


def require_alive(u):
    if not is_alive(u):
        raise RuleError(f"{u['name']} is destroyed")


def require_enemies(a, b):
    if a["team"] == b["team"]:
        raise RuleError(f"{a['name']} and {b['name']} are on the same team")


def whole_number(value, what) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise RuleError(f"{what} must be a whole number") from None
    if n < 0:
        raise RuleError(f"{what} cannot be negative")
    return n


def signed_number(value, what) -> int:
    """Like whole_number but negative values are fine (the influence meter goes below zero)."""
    try:
        return int(value)  # int() also accepts numeric strings from the UI's input boxes
    except (TypeError, ValueError):
        raise RuleError(f"{what} must be a whole number") from None


def team_key(value) -> str:
    """Validate a team name from an umpire edit; returns "blue" or "red"."""
    if value not in ("blue", "red"):
        raise RuleError("Team must be blue or red")
    return value


# ---------------------------------------------------------------- rolls

def network_penalty(cubes) -> int:
    """Rating penalty for LRS and intercept from a team's tactical network cubes."""
    if cubes <= 1:
        return 0
    if cubes <= 3:
        return 4
    return 7


def card_nullified(state, c) -> bool:
    """A card is nullified permanently, or up to and including the turn stored in nullified_until."""
    until = c.get("nullified_until")
    return until == "permanent" or (until is not None and until >= state["turn"])


def modifier_applies(state, m, team, kind, unit=None, target=None, tags=None, public=False, card=None) -> bool:
    """Does card modifier m change a `kind` roll of `team`? unit / target are unit ids, tags the tags of the
    rolling card (None for a unit weapon), card the uid of the card the roll is aimed at (a modifier that protects
    named cards, against_cards, applies only to those; a caller that doesn't know the card passes None, so it stays
    out). With public=True a modifier of an unrevealed card doesn't count."""
    if m["team"] != team or kind not in m["kinds"]:
        return False
    if m.get("against_cards") is not None and card not in m["against_cards"]:
        return False
    if m.get("uses_left") == 0:  # a block or shield that has been used up
        return False
    if m["until_turn"] is not None and m["until_turn"] < state["turn"]:  # expired (it is dropped at the next turn start)
        return False
    if m["units"] is not None and unit not in m["units"]:
        return False
    if m["against"] is not None and target not in m["against"]:
        return False
    if m["card_tags"] and not (tags and set(tags) & set(m["card_tags"])):  # a tag-scoped modifier only touches cards
        return False
    src = state.get("cards", {}).get(m["source"])
    if m["while_active"] and (src is None or src["status"] not in ("ready", "used") or card_nullified(state, src)):
        return False  # an attached card's own modifiers work only while the card does
    return not (public and (src is None or not src["revealed"]))


def halve_modifier(state, team, kind, unit=None, target=None, tags=None, public=False):
    """The first live `halve` modifier (Breaking Link 16) that halves `team`'s `kind` rolls, or None. Only lrs is halved."""
    if kind != "lrs":
        return None
    return next((m for m in state.get("modifiers", []) if m.get("halve")
                 and modifier_applies(state, m, team, "lrs", unit=unit, target=target, tags=tags, public=public)), None)


def _bmd_ignorer(state, u, public=False):
    """The live modifier that lets unit u ignore the BMD intercept penalty (Glide phase interceptor), if any."""
    return next((m for m in state.get("modifiers", []) if m["ignore_bmd_penalty"]
                 and modifier_applies(state, m, u["team"], "intercept", unit=u["id"], public=public)), None)


def _roll_modifiers(state, u, w, target, public):
    """The live card modifiers (with a non-zero delta) that change this weapon's roll."""
    tid = target["id"] if target else None
    return [m for m in state.get("modifiers", []) if m["delta"]
            and modifier_applies(state, m, u["team"], w["kind"], unit=u["id"], target=tid, public=public)]


def roll_parts(state, u, w, target=None, ctx=None, public=False):
    """(effective rating, [(label, delta), ...]): the base rating plus every change, in order: the tactical network,
    live card modifiers, then the BMD penalty of a hypersonic card (ctx["bmd_penalty"]) on intercepts.
    public=True leaves out modifiers of unrevealed cards (what the other team may see)."""
    parts = []
    if w["kind"] in NETWORK_KINDS:  # only LRS and intercept suffer from a degraded network
        pen = network_penalty(state["network"][u["team"]])
        if pen:
            parts.append(("network", -pen))
    parts += [(m["label"], m["delta"]) for m in _roll_modifiers(state, u, w, target, public)]
    if (ctx or {}).get("ballistic") and w.get("bmd_roll") and w["kind"] == "intercept":  # PATRIOT: its own rating against ballistic missiles
        from . import cards
        src = state.get("cards", {}).get(w.get("card"))
        parts.append((f"{cards._name(state, src) if src else w['label']} BMD", w["bmd_roll"] - w["roll"]))
    bmd = (ctx or {}).get("bmd_penalty")
    if bmd and w["kind"] == "intercept":
        ign = _bmd_ignorer(state, u, public)
        parts.append((f"{ign['label']} ignores BMD", 0) if ign else ("BMD", -bmd))
    cur = w["roll"] + sum(d for _, d in parts)
    hm = halve_modifier(state, u["team"], w["kind"], unit=u["id"], target=target["id"] if target else None, public=public)
    if hm and cur > 0:  # halved once, rounded down, after every additive change
        parts.append((hm["label"], cur // 2 - cur))
    return w["roll"] + sum(d for _, d in parts), parts


def effective_roll(state, u, w, target=None, ctx=None) -> int:
    """The single place that turns a weapon into a rating (may be below 1). Card modifiers plug in via roll_parts."""
    return roll_parts(state, u, w, target, ctx)[0]


def parts_text(parts) -> str:
    """'network −4, UGV +5': what changed a rating; a part with no change prints just its label."""
    return ", ".join(label if d == 0 else f"{label} {'+' if d > 0 else '−'}{abs(d)}" for label, d in parts)


def format_rating(base, eff, parts) -> str:
    """'≤9 (base 13, network −4)' for event text; notes a natural-1-only rating."""
    text = f"≤{eff}"
    if parts:  # show where the change came from so players can check the table
        text += f" (base {base}, {parts_text(parts)})"
    if eff < 1:
        text += " (natural 1 only)"
    return text


def succeeds(r, value) -> bool:
    """A d20 roll succeeds at or under the value; a natural 1 always succeeds."""
    return r == 1 or r <= value


def rating_text(state, u, w, target=None, ctx=None) -> str:
    """'≤6 (base 14, BMD −8)' for event text."""
    eff, parts = roll_parts(state, u, w, target, ctx)
    return format_rating(w["roll"], eff, parts)


def reveal_sources(state, u, w, target=None, ctx=None) -> list:
    """Mark as revealed every card behind this roll: its modifiers, a BMD-ignoring card that took effect, and the
    card that granted the weapon. Call wherever an event prints the rating. Returns the public reveal events."""
    from . import cards
    ids = [m["source"] for m in _roll_modifiers(state, u, w, target, False)]
    if (ctx or {}).get("bmd_penalty") and w["kind"] == "intercept":
        ign = _bmd_ignorer(state, u)
        if ign:
            ids.append(ign["source"])
    hm = halve_modifier(state, u["team"], w["kind"], unit=u["id"], target=target["id"] if target else None)
    if hm:
        ids.append(hm["source"])
    if w.get("card"):
        ids.append(w["card"])
    events = []
    for uid in dict.fromkeys(ids):  # each card once, in order
        events += cards.reveal_card(state, uid, "used in a roll")
    return events


# ---------------------------------------------------------------- action points

def ap_payer(state):
    """Who pays for the next action: (holder dict, key, label), or None when AP are off."""
    mode = state["ap_rules"]["mode"]
    if mode == "per_tf":  # the acting task force has its own AP
        tf = state["task_forces"][state["active_tf"]]
        return tf, "ap", tf["name"]
    if mode == "team":  # the acting team's shared pool
        team = state["task_forces"][state["active_tf"]]["team"]
        return state["ap_pool"], team, f"{team.title()} pool"
    return None


def ap_left(state):
    """AP the acting side has left, or None when AP are off."""
    payer = ap_payer(state)
    return None if payer is None else payer[0][payer[1]]


def check_ap(state, n, what):
    """Raise if the acting side can't pay n AP. Changes nothing (declaring a shot uses this)."""
    payer = ap_payer(state)
    if payer is None or n == 0:  # AP off, or a free action
        return
    holder, key, label = payer
    if n > holder[key]:
        raise RuleError(f"Not enough action points: {what} costs {n} AP, {label} has {holder[key]} left")


def spend_ap(state, n, what):
    """Charge n AP for an action. Raises (changing nothing) if there aren't enough."""
    check_ap(state, n, what)
    payer = ap_payer(state)
    if payer is None or n == 0:  # AP off, or a free action
        return []
    holder, key, label = payer
    holder[key] -= n
    return [ev("ap", f"{what}: {n} AP spent, {holder[key]} left ({label})")]


def refill_ap(state):
    """Fill every AP holder back up to the per-turn amount."""
    rules = state["ap_rules"]
    if rules["mode"] == "per_tf":
        for tf in state["task_forces"]:
            tf["ap"] = rules["per_turn"]
    elif rules["mode"] == "team":
        state["ap_pool"] = {"blue": rules["per_turn"], "red": rules["per_turn"]}


def _card_turn_reset(state, cc=None, rng=None) -> list:
    """Start-of-turn card bookkeeping (used cards ready, expired modifiers and nullifies end, deployed cards roll);
    see cards.turn_reset."""
    from . import cards
    return cards.turn_reset(state, cc, rng)


def begin_turn(state, cc=None, rng=None):
    """Start-of-turn bookkeeping, called only from end_turn at the rollover: refill AP, pay out CP grants, reset cards.
    A team's CP total is private to that team (a drop would give its card purchases away)."""
    refill_ap(state)
    events = []
    for g in state["cp_grants"]:
        if g["turn"] == state["turn"]:
            for team in ("blue", "red"):
                state["command_points"][team] += g[team]
                events.append(ev("info", f"Turn {state['turn']}: {team.title()} +{g[team]} CP ({state['command_points'][team]})",
                                 team=team, public=f"Turn {state['turn']}: {team.title()} +{g[team]} CP"))
    return events + _card_turn_reset(state, cc, rng)


def require_acting(state, u):
    """The unit must belong to the task force that is acting right now."""
    tf = state["task_forces"][state["active_tf"]]
    if u["id"] in tf["units"]:
        return
    if u["team"] == tf["team"] and any(modifier_applies(state, m, tf["team"], "joint_fires") for m in state.get("modifiers", [])):
        return  # Joint fires: this team's units in other task forces may act, paying from the acting task force's AP
    raise RuleError(f"{u['name']} is not in {tf['name']}, which is acting")


def blocked(state, u, what):
    """The live `block` modifier that stops unit u from doing `what` ("actions" or "intercept") this turn, or None."""
    return next((m for m in state.get("modifiers", []) if m.get("blocks") == what
                 and modifier_applies(state, m, u["team"], "block", unit=u["id"])), None)


def require_not_blocked(state, u):
    """Refuse a core action (fire, assault, ASW, torpedo, move, resupply) by a unit that a card has blocked. Free
    defender actions (return fire, intercepts, detection responses) never call this."""
    m = blocked(state, u, "actions")
    if m:
        raise RuleError(f"{u['name']} can't act this turn ({m['label']})")


def require_can_intercept(state, u):
    """Refuse an intercept by a unit that a card has blocked from intercepting this turn."""
    m = blocked(state, u, "intercept")
    if m:
        raise RuleError(f"{u['name']} can't intercept this turn ({m['label']})")


def require_not_fired(state, u):
    """A unit fires in at most one attack per turn (V0.93): refuse a second long-range strike or assault in the same turn."""
    if u.get("fired_turn") == state["turn"]:  # fired_turn holds the turn number of its last attack, None if never
        raise RuleError(f"{u['name']} has already fired this turn")


def require_not_defended(state, u):
    """A unit makes at most one defence per turn (V0.93): an intercept, a detection response or a close-combat return fire."""
    if u.get("defended_turn") == state["turn"]:  # defended_turn holds the turn number of its last defence
        raise RuleError(f"{u['name']} has already defended this turn")


def move_unit(state, cat, uid):
    """Move action: costs 1 AP; the unit itself is moved on the physical map."""
    require_phase(state, "engage")
    u = get_unit(state, uid)
    require_ready(state, u)
    require_acting(state, u)
    require_not_blocked(state, u)
    events = spend_ap(state, 1, f"{u['name']} move")
    return events + [ev("info", f"{u['name']} moves: move it on the map")]


# ---------------------------------------------------------------- influence

def check_influence_win(state):
    """Ends the game at +10 (Blue) or -10 (Red). Returns the events (empty if nobody won)."""
    if state["influence"] >= INFLUENCE_MAX:
        state["winner"], state["win_reason"] = "blue", "influence"
        return [ev("kill", f"Blue reaches +{INFLUENCE_MAX} influence: game over")]
    if state["influence"] <= INFLUENCE_MIN:
        state["winner"], state["win_reason"] = "red", "influence"
        return [ev("kill", f"Red reaches {INFLUENCE_MIN} influence: game over")]
    return []


def change_influence(state, delta, source):
    """Move the meter (clamped to -10..+10), log it, and check for a win right away."""
    old = state["influence"]
    state["influence"] = max(INFLUENCE_MIN, min(INFLUENCE_MAX, old + delta))
    events = [ev("info", f"{source}: influence {old} → {state['influence']}")]
    return events + check_influence_win(state)


def check_supply(state, cat, demand):
    """demand maps (unit id, weapon key) -> rolls wanted; raise if any supply slot is overdrawn."""
    per_slot = {}
    for (uid, wkey), n in demand.items():
        w = weapon(cat, get_unit(state, uid), wkey)
        if w["supply"] is not None:
            per_slot[(uid, w["supply"])] = per_slot.get((uid, w["supply"]), 0) + n
    for (uid, slot), n in per_slot.items():
        u = get_unit(state, uid)
        have = u["supply"][slot]
        if n > have:
            label = slot_def(cat, u, slot)["label"]
            raise RuleError(f"{u['name']} needs {n} {label} supply but has {have}. Resupply it first.")


def task_force_of(state, uid):
    return next((tf for tf in state["task_forces"] if uid in tf["units"]), None)


def tf_in_play(tf) -> bool:
    """A task force flagged requires_landing stays out of play until the umpire marks it landed."""
    return tf.get("landed", True)


def require_in_play(state, u):
    tf = task_force_of(state, u["id"])
    if tf is not None and not tf_in_play(tf):
        raise RuleError(f"{u['name']} is in {tf['name']}, which has not landed yet")


def require_ready(state, u):
    require_alive(u)
    require_in_play(state, u)


PENDING_NAMES = {"lrs": "long-range strike", "close": "close assault", "attack": "attack", "card": "card use",
                 "card_select": "card selection"}  # how a waiting engagement is described


def require_no_pending(state):
    """Nothing else may happen while an engagement waits for the defender."""
    pend = state.get("pending")
    if pend:
        name = PENDING_NAMES[pend["kind"]]
        article = "An" if name[0] in "aeiou" else "A"  # "An attack", but "A close assault"
        raise RuleError(f"{article} {name} is waiting for {pend['defender'].title()}. Resolve or cancel it first")


def require_phase(state, phase):
    require_no_pending(state)  # covers strikes, assaults, ASW, torpedo, move, resupply and end_engagements
    current = state.get("phase", "engage")
    if current == "buy":  # the buy step comes first; nothing else may happen during it
        raise RuleError("Finish buying cards first")
    if current == "order" and phase != "order":
        raise RuleError("Set the turn order for this turn first")
    if current != phase:
        if phase == "engage":
            raise RuleError("Engagements are finished for this activation; only resupply is allowed now")
        raise RuleError("Resupply happens after engagements. Click 'Engagements done' first.")


# ---------------------------------------------------------------- supply checks

def supply_report(cat, u, state=None) -> list[str]:
    """The supply check messages from the turn flow, for one unit.

    With a game state, ratings shown are the effective ones (network penalty applied), e.g.
    'at 10 (base 14, network −4)' or 'at natural 1 only (base 4, network −7)'. Without a state
    (or with no penalty) the plain base rating is shown, as in V0.9.
    """
    t = unit_type(cat, u)
    if not is_alive(u):
        return ["UNIT DEAD"]
    msgs = []
    if t["category"] in ("logistics", "sub"):
        n = u["supply"]["s1"]
        msgs.append(f"There is {n} supply remaining" if n >= 1 else "Out of supply")
    for w in unit_weapons(cat, u):
        left = supply_left(u, w)
        base = w["roll"]
        eff, parts = roll_parts(state, u, w) if state is not None else (base, [])  # the rating actually rolled against
        if not parts:
            rating = f"{base}"
        elif eff < 1:  # only a natural 1 can succeed
            rating = f"natural 1 only (base {base}, {parts_text(parts)})"
        else:
            rating = f"{eff} (base {base}, {parts_text(parts)})"
        if left is None:
            msgs.append(f"{w['label']} supply: ∞ at {rating}")
        elif left >= 1:
            msgs.append(f"You have {left} {w['label']} rolls at {rating}")
        else:
            msgs.append(f"No supply for {w['label']}: consider resupplying from a nearby logistics unit")
    return msgs


# ---------------------------------------------------------------- long-range strike

def _lrs_lines(state, cat, attacks):
    """Validate the attacker's side of a strike. Returns (lines, demand): lines are (shooter, weapon, target, shots)
    for every line with shots, and demand maps (unit id, weapon key) -> rolls wanted."""
    lines, demand = [], {}
    for a in attacks:
        s, t = get_unit(state, a.get("shooter")), get_unit(state, a.get("target"))
        require_ready(state, s)
        require_acting(state, s)  # only the acting task force may shoot (checked before the weapon lookup, so a refusal never tells whether an enemy unit has a hidden card weapon)
        require_not_blocked(state, s)  # a unit an Active denial system (or similar card) blocked can't fire this turn
        w = weapon(cat, s, a.get("weapon"), "lrs")  # the shooter's LRS weapon (own or card-granted)
        require_ready(state, t)
        require_enemies(s, t)
        n = whole_number(a.get("shots"), "Shots")
        if n:
            require_not_fired(state, s)  # a row with 0 shots is neither checked nor marked
            demand[(s["id"], w["key"])] = demand.get((s["id"], w["key"]), 0) + n
            lines.append((s, w, t, n))
    if not lines:
        raise RuleError("Enter at least one shot")
    return lines, demand


def _card_intercept_row(state, i, defending_teams, taken, attacker_tags=None, cc=None):
    """One intercept row that names a card, {card, attempts}: a card armed by card_interceptor (F-22) or a CAP card
    (cap_intercept: a fixed number of rolls once per turn, only against an aviation card strike). The card must
    belong to a defending team (otherwise "Unknown card", the same text as for an unrevealed card, so a uid can't be
    probed) and must be in play and not nullified, with enough rolls left. attacker_tags = the tags of the striking
    card (None for a unit strike). Returns the pool entry, or None for 0 attempts."""
    from . import cards
    uid = i.get("card")
    c = state.get("cards", {}).get(uid)
    if c is None or c["owner"] not in defending_teams:
        raise RuleError(f"Unknown card: {uid}")
    n = whole_number(i.get("attempts"), "Intercept attempts")
    if not n:
        return None
    name = cards._name(state, c)
    cap = (cards._cc(cc).cards[c["card"]].get("cap_intercept"))
    if cap:  # a CAP card: its own rules, the F-22 armed-roll pool does not apply
        if not attacker_tags or not set(attacker_tags) & set(cap["vs_tags"]):
            raise RuleError(f"{name} can only intercept enemy aviation card strikes")
        live = c["status"] not in cards.DEAD and not card_nullified(state, c)
        left = cards.cap_rolls_left(state, c, cap) if live else 0  # a per-turn budget, may be split across strikes
        taken[uid] = taken.get(uid, 0) + n
        if taken[uid] > left:
            raise RuleError(f"{name} has only {left} intercept roll(s) left")
        return {"unit": None, "card": c, "left": n, "cap": True,
                "weapon": {"key": f"card:{uid}", "kind": "intercept", "label": name, "roll": cap["roll"], "supply": None, "card": uid}}
    icp = c.get("interceptor")
    live = (c["status"] in ("ready", "used") and not card_nullified(state, c)
            and icp and icp["until_turn"] >= state["turn"])
    taken[uid] = taken.get(uid, 0) + n
    if not live or icp["left"] < taken[uid]:
        raise RuleError(f"{name} has only {icp['left'] if live else 0} intercept roll(s) left")
    return {"unit": None, "card": c, "left": n,
            "weapon": {"key": f"card:{uid}", "kind": "intercept", "label": name, "roll": icp["roll"], "supply": None, "card": uid}}


def _intercept_pool(state, cat, intercepts, defending_teams, demand, attacker_tags=None, cc=None):
    """Validate the defender's intercept rows: [{unit, weapon, attempts}] or [{card, attempts}]. Adds every unit
    attempt to demand (so the caller's check_supply covers it; a card's armed rolls are not supply) and returns the
    pool [{unit, weapon, left}] (a card entry has unit None and card set). A unit that a card blocked can't intercept,
    and neither can one that already defended this turn. attacker_tags = the striking card's tags (None for a unit strike)."""
    pool, taken = [], {}
    for i in intercepts:
        if i.get("card") is not None:
            p = _card_intercept_row(state, i, defending_teams, taken, attacker_tags, cc)
            if p:
                pool.append(p)
            continue
        d = get_unit(state, i.get("unit"))
        if d["team"] not in defending_teams:  # checked before the weapon lookup: otherwise the error text would
            raise RuleError(f"{d['name']} is not on the defending team")  # reveal whether an enemy unit has a hidden card weapon
        w = weapon(cat, d, i.get("weapon"), "intercept")
        n = whole_number(i.get("attempts"), "Intercept attempts")
        if not n:
            continue
        require_ready(state, d)
        require_can_intercept(state, d)
        require_not_defended(state, d)
        demand[(d["id"], w["key"])] = demand.get((d["id"], w["key"]), 0) + n
        pool.append({"unit": d, "weapon": w, "left": n})
    return pool


def _spend_pool(state, pool):
    """Pay for every declared intercept attempt: unit supply, or the armed rolls of a card interceptor."""
    for p in pool:
        if p.get("card") is not None:
            if p.get("cap"):  # a CAP card spends from its per-turn budget of rolls
                c = p["card"]
                c["cap_rolls_used"] = (c.get("cap_rolls_used", 0) if c.get("cap_rolls_turn") == state["turn"] else 0) + p["left"]
                c["cap_rolls_turn"] = state["turn"]
            else:
                p["card"]["interceptor"]["left"] -= p["left"]
        else:
            spend(p["unit"], p["weapon"], p["left"])
            p["unit"]["defended_turn"] = state["turn"]  # one defence per unit per turn


def _pool_name(p) -> str:
    """The interceptor's name for event text: the unit, or the card."""
    from . import cards
    return p["unit"]["name"] if p.get("card") is None else cards._name(None, p["card"])


def _pool_alive(state, p) -> bool:
    """Can this interceptor still act? A unit must be alive; a card must be in play and not nullified."""
    if p.get("card") is None:
        return is_alive(p["unit"])
    return p["card"]["status"] not in ("destroyed", "discarded") and not card_nullified(state, p["card"])


def _pool_rating(state, p, ctx=None):
    """(rating, printed rating text) of a pool entry. A unit goes through roll_parts. A card entry goes through
    cards.card_roll_parts (network penalty, team-wide intercept modifiers, card_tags modifiers such as AEW&C), then the
    BMD penalty of a hypersonic card; GPI doesn't apply to a card. The cards behind the modifiers are revealed by _pool_reveal."""
    if p.get("card") is None:
        eff, parts = roll_parts(state, p["unit"], p["weapon"], ctx=ctx)
        return eff, format_rating(p["weapon"]["roll"], eff, parts)
    from . import cards
    eff, parts, _ = cards.card_roll_parts(state, None, p["card"], "intercept", p["weapon"]["roll"])
    bmd = (ctx or {}).get("bmd_penalty")
    if bmd:
        parts.append(("BMD", -bmd))
        eff -= bmd
    return eff, format_rating(p["weapon"]["roll"], eff, parts)


def _pool_reveal(state, p, ctx=None) -> list:
    """Reveal the cards behind an interceptor's printed rating (like reveal_sources, for a pool entry)."""
    from . import cards
    if p.get("card") is None:
        return reveal_sources(state, p["unit"], p["weapon"], ctx=ctx)
    _, _, used = cards.card_roll_parts(state, None, p["card"], "intercept", p["weapon"]["roll"])
    events = []
    for uid in dict.fromkeys([p["card"]["uid"]] + [m["source"] for m in used]):
        events += cards.reveal_card(state, uid, "used in a roll")
    return events


# ---------------------------------------------------------------- attack records and the theoretical probability of kill

def p_roll(rating) -> float:
    """The chance that a d20 succeeds at this rating: a natural 1 always does (so never below 1/20), and 20 is the cap."""
    return min(20, max(1, rating)) / 20


def _record(state, kind, team, by, target, shots, intercepts, pk) -> dict:
    """Append one attack record (for the end screen) just before its dice are rolled. `killed` is filled in afterwards."""
    rec = {"turn": state["turn"], "team": team, "kind": kind, "by": list(by), "target": target["id"], "target_hp": target["hp"],
           "shots": shots, "intercepts": intercepts, "pk": round(pk, 4), "killed": False}
    state.setdefault("attack_log", []).append(rec)
    return rec


def strike_pk(hp0, lines, attempts) -> list:
    """The exact chance that each target ends a strike at 0 HP, by enumerating the process of _fire.
    hp0 = the HP of every target; lines = [(target index, shots, chance a shot is on target)] in firing order;
    attempts = [(chance the intercept succeeds, index of the interceptor among the targets or None, alive at the start)]
    flattened in the pool's sorted order. A state is (pointer into the attempts, HP of every target). A shot at a dead
    target is skipped; an on-target shot meets the next attempt whose interceptor is alive (a pool unit that is also a target
    and has been destroyed is skipped)."""
    dist = {(0, tuple(hp0)): 1.0}

    def first_alive(ptr, hp):
        while ptr < len(attempts):
            _, tix, ok = attempts[ptr]
            if (hp[tix] > 0) if tix is not None else ok:
                return ptr
            ptr += 1
        return None

    for tix, n, p in lines:
        for _ in range(n):
            new = {}

            def add(key, pr):
                new[key] = new.get(key, 0.0) + pr

            for (ptr, hp), pr in dist.items():
                if hp[tix] <= 0:  # already destroyed: the shot is wasted
                    add((ptr, hp), pr)
                    continue
                add((ptr, hp), pr * (1 - p))  # a miss
                hit = pr * p
                hurt = hp[:tix] + (hp[tix] - 1,) + hp[tix + 1:]
                a = first_alive(ptr, hp)
                if a is None:  # no intercepts left
                    add((ptr, hurt), hit)
                else:
                    q = attempts[a][0]
                    add((a + 1, hp), hit * q)  # intercepted
                    add((a + 1, hurt), hit * (1 - q))
            dist = new
    return [sum(pr for (_, hp), pr in dist.items() if hp[j] <= 0) for j in range(len(hp0))]


def close_pk(d_hp, ahp, aleft, dshots, p_att, p_ret) -> float:
    """The exact chance that the defender is destroyed in an assault, by enumerating the loop of _close_fight.
    ahp / aleft = HP and shots left of each attacker, p_att = each attacker's chance to hit, p_ret = the defender's chance to
    hit each attacker, dshots = its return shots. The state is (defender HP, attacker HPs, attacker shots left, return shots,
    exchange number); the return fire of exchange k goes to living attacker (k - 1) mod (number living)."""
    from functools import lru_cache

    @lru_cache(maxsize=None)
    def start(dh, hps, left, ds, rnd):
        if dh <= 0:
            return 1.0
        if not any(h > 0 for h in hps):
            return 0.0
        if not any(n and h > 0 for n, h in zip(left, hps)) and not ds:
            return 0.0
        rnd += 1
        dist = {(dh, left): 1.0}  # the attackers fire in order (none of them can die before the return fire)
        for i in range(len(hps)):
            new = {}
            for (d, lf), pr in dist.items():
                if lf[i] and hps[i] > 0 and d > 0:
                    lf2 = lf[:i] + (lf[i] - 1,) + lf[i + 1:]
                    new[(d - 1, lf2)] = new.get((d - 1, lf2), 0.0) + pr * p_att[i]
                    new[(d, lf2)] = new.get((d, lf2), 0.0) + pr * (1 - p_att[i])
                else:
                    new[(d, lf)] = new.get((d, lf), 0.0) + pr
            dist = new
        living = [i for i, h in enumerate(hps) if h > 0]
        total = 0.0
        for (d, lf), pr in dist.items():
            if ds and d > 0 and living:
                t = living[(rnd - 1) % len(living)]
                hurt = hps[:t] + (hps[t] - 1,) + hps[t + 1:]
                total += pr * (p_ret[t] * start(d, hurt, lf, ds - 1, rnd) + (1 - p_ret[t]) * start(d, hps, lf, ds - 1, rnd))
            else:
                total += pr * start(d, hps, lf, ds, rnd)
        return total

    return start(d_hp, tuple(ahp), tuple(aleft), dshots, 0)


def _strike_records(state, shots, pool, record) -> list:
    """One record per target of a strike (the pool is already sorted and rated): [(record, target)]. record = (kind, team)."""
    kind, team = record
    targets, by = [], {}
    for sh in shots:
        if sh["target"]["id"] not in by:
            targets.append(sh["target"])
            by[sh["target"]["id"]] = []
        if sh["who"] not in by[sh["target"]["id"]]:
            by[sh["target"]["id"]].append(sh["who"])
    index = {t["id"]: i for i, t in enumerate(targets)}
    lines = [(index[sh["target"]["id"]], sh["n"], p_roll(sh["eff"])) for sh in shots]
    attempts = [(p_roll(p["eff"]), index.get(p["unit"]["id"]) if p.get("card") is None else None, _pool_alive(state, p))
                for p in pool for _ in range(p["left"])]
    pks = strike_pk([t["hp"] for t in targets], lines, attempts)
    return [(_record(state, kind, team, by[t["id"]], t, sum(sh["n"] for sh in shots if sh["target"] is t), len(attempts), pk), t)
            for t, pk in zip(targets, pks)]


def _fire(state, shots, pool, events, rng=None, ctx=None, record=None):
    """Roll a strike against the interceptor pool and append the events. Supply and AP are already spent.

    shots: [{who, label, eff, text, target, n}], one per line: `who` fires n × `label` at the unit `target`, hitting on
    `eff` (`text` is its printed rating). Each shot on target meets the next interceptor attempt (best rating first, unlimited
    supply before finite at equal rating); a failed intercept, or no attempts left, costs the target 1 HP. The
    interceptors' ratings come from effective_roll with ctx (e.g. a card's BMD penalty).
    record = (kind, team): write one attack record per target (with its exact probability of kill) before the dice roll."""
    for p in pool:  # the rating each interceptor really rolls against (network penalty, card modifiers, BMD)
        p["eff"], p["text"] = _pool_rating(state, p, ctx)
    # Best interceptors first; at equal rating, unlimited-supply ones before finite ones.
    pool.sort(key=lambda p: (-p["eff"], p["weapon"]["supply"] is not None))
    records = _strike_records(state, shots, pool, record) if record else []  # written before any die is rolled
    for p in pool:
        what = _pool_name(p) if p.get("card") is not None else f"{_pool_name(p)} commits {p['left']} × {p['weapon']['label']}"
        events.append(ev("info", (f"{what} commits {p['left']} intercept roll(s)" if p.get("card") is not None else what)
                         + f" (intercepts on {p['text']})"))
        events.extend(_pool_reveal(state, p, ctx))
    for sh in shots:
        t, n = sh["target"], sh["n"]
        events.append(ev("info", f"{sh['who']} fires {n} × {sh['label']} at {t['name']} (hits on {sh['text']})"))
        for k in range(n):
            if not is_alive(t):
                events.append(ev("info", f"{t['name']} already destroyed: {n - k} shot(s) wasted; their supply is still spent"))
                break
            r = d20(rng)
            if not succeeds(r, sh["eff"]):
                events.append(ev("miss", f"Shot {k + 1}: rolled {r}, miss"))
                continue
            p = next((p for p in pool if p["left"] > 0 and _pool_alive(state, p)), None)
            if p:
                p["left"] -= 1
                ir = d20(rng)
                who = _pool_name(p) if p.get("card") is not None else f"{_pool_name(p)} {p['weapon']['label']}"
                if succeeds(ir, p["eff"]):
                    why = "natural 1" if ir == 1 and p["eff"] < 1 else f"≤ {p['eff']}"  # a natural 1 beats a sub-1 rating
                    events.append(ev("intercept", f"Shot {k + 1}: rolled {r}, on target; INTERCEPTED by {who} (rolled {ir} {why})"))
                    continue
                events.append(ev("info", f"Shot {k + 1}: rolled {r}, on target; {who} failed to intercept (rolled {ir})"))
            else:
                events.append(ev("info", f"Shot {k + 1}: rolled {r}, on target; no intercepts left"))
            damage(t, events)
    for rec, t in records:
        rec["killed"] = not is_alive(t)
    unused = sum(p["left"] for p in pool)
    if unused:
        events.append(ev("info", f"{unused} intercept attempt(s) not needed; their supply is still spent"))


def long_range_strike(state, cat, attacks, intercepts, rng=None):
    """attacks: [{shooter, weapon, target, shots}]; intercepts: [{unit, weapon, attempts}].

    Each shot rolls against the shooter's LRS rating. A shot on target is met by
    the next available intercept attempt (best rating first); if that fails, or
    no attempts are left, the target loses 1 HP. Every declared shot and intercept
    attempt costs supply, whether or not it ends up being rolled. Costs 1 AP per distinct
    shooter unit (intercepts are free). Ratings go through effective_roll (network, cards).
    """
    require_phase(state, "engage")
    lines, demand = _lrs_lines(state, cat, attacks)

    defending_teams = {t["team"] for _, _, t, _ in lines}
    pool = _intercept_pool(state, cat, intercepts, defending_teams, demand)
    check_supply(state, cat, demand)
    shooters = {s["id"] for s, _, _, _ in lines}  # 1 AP per distinct shooter, however many shots
    events = spend_ap(state, len(shooters), "Long-range strike")
    for s, w, _, n in lines:  # all declared shots and attempts are spent up front
        spend(s, w, n)
        s["fired_turn"] = state["turn"]  # this unit has fired this turn
    _spend_pool(state, pool)
    _lrs_fight(state, lines, pool, events, rng)
    return events


def _lrs_fight(state, lines, pool, events, rng=None):
    """The spend-free part of a strike: build each line's shots (effective rating, printed text), reveal the cards behind
    the ratings, then roll everything against the intercept pool with _fire. Supply and AP are already spent by the caller."""
    shots = []
    for s, w, t, n in lines:
        shots.append({"who": s["name"], "label": w["label"], "eff": effective_roll(state, s, w, t),
                      "text": rating_text(state, s, w, t), "target": t, "n": n})
        events.extend(reveal_sources(state, s, w, t))
    _fire(state, shots, pool, events, rng, record=("lrs", lines[0][0]["team"]))


# ---------------------------------------------------------------- close combat

def _close_side(state, cat, attackers, d):
    """Validate the attacking side of a close assault on unit d. Returns (side, demand): side is a list of
    {unit, weapon, left} for each attacker with shots, and demand maps (unit id, weapon key) -> rolls wanted."""
    side, demand = [], {}
    for a in attackers:
        u = get_unit(state, a.get("unit"))
        w = first_weapon(cat, u, "close")
        if w is None:
            raise RuleError(f"{u['name']} has no close assault weapon")
        require_ready(state, u)
        require_acting(state, u)  # only the acting task force may assault
        require_not_blocked(state, u)
        require_enemies(u, d)
        n = whole_number(a.get("shots"), "Shots")
        if any(x["unit"] is u for x in side):
            raise RuleError(f"{u['name']} is listed twice")
        if n:
            require_not_fired(state, u)  # a row with 0 shots is neither checked nor marked
            demand[(u["id"], w["key"])] = n
            side.append({"unit": u, "weapon": w, "left": n})
    if not side:
        raise RuleError("Enter at least one attacking shot")
    return side, demand


def _close_defense(state, cat, d, shots, demand):
    """Validate the defender's return fire in an assault on unit d. shots is the defender's input. Returns
    (dshots, dw, fixed): the return shots, the weapon and the fixed return-fire count of the unit type (0 or None
    when it has none). Adds the defender's demand when it pays supply (never for a fixed return fire)."""
    dshots = whole_number(shots, "Defender shots")
    fixed = unit_type(cat, d).get("fixed_return_fire")  # a unit type like the card-made special forces always returns exactly this
    if fixed:
        dshots = fixed  # the defender's input is ignored, and the return fire has unlimited supply
    dw = first_weapon(cat, d, "close")
    if dshots and dw is None:
        raise RuleError(f"{d['name']} has no close assault weapon to fire back with")
    if dshots and not fixed:
        require_not_defended(state, d)  # fixed return fire (SOF) is exempt from the once-per-turn defence
        demand[(d["id"], dw["key"])] = demand.get((d["id"], dw["key"]), 0) + dshots
    return dshots, dw, fixed


def _close_fight(state, side, d, dshots, dw, events, rng=None):
    """The spend-free part of an assault: effective ratings, the printed line, the reveals and the exchanges.
    Supply and AP are already spent by the caller. Appends to events."""
    for x in side:  # effective rating per attacker against this defender (card modifiers plug in here)
        x["eff"] = effective_roll(state, x["unit"], x["weapon"], d)
    ret = [p_roll(effective_roll(state, d, dw, x["unit"])) if dshots else 0.0 for x in side]  # the defender's chance against each attacker
    if any(is_alive(x["unit"]) for x in side):  # an assault whose attackers all died in an earlier assault of the same attack never happens:
        rec = _record(state, "close", side[0]["unit"]["team"], [x["unit"]["name"] for x in side], d, sum(x["left"] for x in side), 0,
                      close_pk(d["hp"], [x["unit"]["hp"] for x in side], [x["left"] for x in side], dshots,
                               [p_roll(x["eff"]) for x in side], ret))  # return fire is modelled but not recorded as an attack
    else:  # no record then: a Pk-0 "attack" would drag the end screen's average down and inflate its attack count
        rec = {}
    events.append(ev("info", f"Close assault on {d['name']}: " + ", ".join(
        f"{x['unit']['name']} {x['left']} shot(s) at {rating_text(state, x['unit'], x['weapon'], d)}" for x in side)
        + (f"; defender returns {dshots} at {rating_text(state, d, dw)}" if dshots else "; defender does not fire back")))
    for x in side:  # every card behind a printed rating is now revealed
        events.extend(reveal_sources(state, x["unit"], x["weapon"], d))
    if dshots:
        events.extend(reveal_sources(state, d, dw))
    rnd = 0
    while is_alive(d) and any(is_alive(x["unit"]) for x in side):
        attackers_can = any(x["left"] and is_alive(x["unit"]) for x in side)
        if not attackers_can and not dshots:
            break
        rnd += 1
        events.append(ev("info", f"Exchange {rnd}"))
        for x in side:
            if x["left"] and is_alive(x["unit"]) and is_alive(d):
                x["left"] -= 1
                r = d20(rng)
                if succeeds(r, x["eff"]):
                    events.append(ev("info", f"{x['unit']['name']} rolled {r}: hit"))
                    damage(d, events)
                else:
                    events.append(ev("miss", f"{x['unit']['name']} rolled {r}: miss"))
        living = [x for x in side if is_alive(x["unit"])]
        if dshots and is_alive(d) and living:
            target = living[(rnd - 1) % len(living)]["unit"]
            dshots -= 1
            events.extend(reveal_sources(state, d, dw, target))  # modifiers aimed at this attacker change the roll too
            r = d20(rng)
            if succeeds(r, effective_roll(state, d, dw, target)):
                events.append(ev("info", f"{d['name']} fires at {target['name']}, rolled {r}: hit"))
                damage(target, events)
            else:
                events.append(ev("miss", f"{d['name']} fires at {target['name']}, rolled {r}: miss"))
    if not any(is_alive(x["unit"]) for x in side):
        events.append(ev("kill", "All attacking units destroyed: the attack stops"))
    elif is_alive(d):
        events.append(ev("info", f"{d['name']} holds with {d['hp']} HP"))
    rec["killed"] = not is_alive(d)
    wasted = sum(x["left"] for x in side) + dshots
    if wasted:
        events.append(ev("info", f"{wasted} shot(s) not fired; their supply is still spent"))


def close_combat(state, cat, attackers, defender, rng=None):
    """attackers: [{unit, shots}]; defender: {unit, shots}.

    Fought in exchanges: each living attacker with shots left fires once at the
    defender, then the defender (if alive) fires once at the attackers in turn.
    Ends when the defender or every attacker is destroyed, or all shots are spent.
    Every declared shot, attacker's and defender's, costs supply even if never fired.
    The assault costs 1 AP; return fire is free.
    """
    require_phase(state, "engage")
    d = get_unit(state, defender.get("unit"))
    require_ready(state, d)
    side, demand = _close_side(state, cat, attackers, d)
    dshots, dw, fixed = _close_defense(state, cat, d, defender.get("shots", 0), demand)
    check_supply(state, cat, demand)
    events = spend_ap(state, 1, "Close assault")  # one AP per assault, before any supply or dice
    for x in side:  # all declared shots are spent up front
        spend(x["unit"], x["weapon"], x["left"])
        x["unit"]["fired_turn"] = state["turn"]  # every attacker with shots has fired this turn
    if dshots and not fixed:
        spend(d, dw, dshots)
        d["defended_turn"] = state["turn"]  # the defender rolled return fire: its defence for the turn
    _close_fight(state, side, d, dshots, dw, events, rng)
    return events


# ---------------------------------------------------------------- pending engagements (hidden shots)

def other_team(team) -> str:
    return "red" if team == "blue" else "blue"


def declare_lrs(state, cat, attacks):
    """Step 1 of a hidden strike: check only the attacker's side, then store the declaration in state["pending"].
    Spends nothing and rolls nothing; commit_defense runs the real strike once the defender has chosen intercepts."""
    require_phase(state, "engage")
    lines, demand = _lrs_lines(state, cat, attacks)
    check_supply(state, cat, demand)  # the attacker's supply only; the defender's is checked at resolution
    shooters = {s["id"] for s, _, _, _ in lines}
    check_ap(state, len(shooters), "Long-range strike")  # can they pay? (charged when it resolves)
    attacker = lines[0][0]["team"]
    state["pending"] = {"kind": "lrs", "attacker": attacker, "defender": other_team(attacker),
                        "attacks": [{"shooter": s["id"], "weapon": w["key"], "target": t["id"], "shots": n}
                                    for s, w, t, n in lines]}
    shots, targets = sum(n for _, _, _, n in lines), len({t["id"] for _, _, t, _ in lines})
    return [ev("info", f"{attacker.title()} declares a long-range strike: {shots} shot(s) at {targets} target(s). "
                       f"Waiting for {other_team(attacker).title()} to choose intercepts.")]


def declare_close(state, cat, attackers, target):
    """Step 1 of a hidden close assault: check the attackers, then store the declaration. Spends and rolls nothing."""
    require_phase(state, "engage")
    d = get_unit(state, target)
    require_ready(state, d)
    side, demand = _close_side(state, cat, attackers, d)
    check_supply(state, cat, demand)
    check_ap(state, 1, "Close assault")
    attacker = side[0]["unit"]["team"]
    state["pending"] = {"kind": "close", "attacker": attacker, "defender": other_team(attacker),
                        "attackers": [{"unit": x["unit"]["id"], "shots": x["left"]} for x in side], "target": d["id"]}
    shots = sum(x["left"] for x in side)
    return [ev("info", f"{attacker.title()} declares a close assault on {d['name']}: {shots} shot(s). "
                       f"Waiting for {other_team(attacker).title()} to choose return fire.")]


def _attack_parts(state, cat, attacks, assaults):
    """Validate the attacker's side of a combined attack (the same checks as a strike and as each assault).
    Returns (lines, assaults, demand): lines as _lrs_lines gives them ([] when no LRS row has shots), assaults as a list of
    (defender unit, side) in the declared order (an assault whose shots are all 0 is dropped), and demand = the attacker's
    supply wanted per (unit id, weapon key), summed over both parts."""
    rows = [a for a in attacks or [] if whole_number(a.get("shots"), "Shots") > 0]
    lines, demand = _lrs_lines(state, cat, rows) if rows else ([], {})
    parts, seen = [], set()
    for a in assaults or []:
        rows = a.get("attackers") or []
        if not any(whole_number(r.get("shots"), "Shots") > 0 for r in rows):
            continue  # an assault with no shots is not an assault
        d = get_unit(state, a.get("target"))
        require_ready(state, d)
        if d["id"] in seen:
            raise RuleError(f"{d['name']} is assaulted twice: put all its attackers in one assault")
        seen.add(d["id"])
        side, dem = _close_side(state, cat, rows, d)
        for k, n in dem.items():
            demand[k] = demand.get(k, 0) + n
        parts.append((d, side))
    if not lines and not parts:
        raise RuleError("Enter at least one shot")
    return lines, parts, demand


def _attack_label(lines, parts) -> str:
    """The AP label of a combined attack: the old names when only one part is present."""
    return "Attack" if lines and parts else "Long-range strike" if lines else "Close assault"


def _attack_ap(lines, parts) -> int:
    """1 AP per distinct LRS shooter plus 1 per assault (a unit that fires and assaults pays twice)."""
    return len({s["id"] for s, _, _, _ in lines}) + len(parts)


def declare_attack(state, cat, attacks, assaults):
    """Step 1 of a combined attack: long-range shots and close assaults declared together. Checks only the attacker's
    side, then stores one pending engagement. Spends and rolls nothing; commit_defense resolves it.
    attacks: [{shooter, weapon, target, shots}]; assaults: [{target, attackers: [{unit, shots}]}]; either may be empty."""
    require_phase(state, "engage")
    lines, parts, demand = _attack_parts(state, cat, attacks, assaults)
    check_supply(state, cat, demand)  # the attacker's supply only; the defender's is checked at resolution
    check_ap(state, _attack_ap(lines, parts), _attack_label(lines, parts))  # charged when it resolves
    attacker = lines[0][0]["team"] if lines else parts[0][1][0]["unit"]["team"]
    foe = other_team(attacker)
    state["pending"] = {"kind": "attack", "attacker": attacker, "defender": foe,
                        "attacks": [{"shooter": s["id"], "weapon": w["key"], "target": t["id"], "shots": n}
                                    for s, w, t, n in lines],
                        "assaults": [{"target": d["id"], "attackers": [{"unit": x["unit"]["id"], "shots": x["left"]} for x in side]}
                                     for d, side in parts]}
    shots, targets = sum(n for _, _, _, n in lines), len({t["id"] for _, _, t, _ in lines})
    if lines and not parts:  # the same words as a plain strike
        return [ev("info", f"{attacker.title()} declares a long-range strike: {shots} shot(s) at {targets} target(s). "
                           f"Waiting for {foe.title()} to choose intercepts.")]
    close_shots = sum(x["left"] for _, side in parts for x in side)
    if len(parts) == 1 and not lines:  # the same words as a plain assault
        return [ev("info", f"{attacker.title()} declares a close assault on {parts[0][0]['name']}: {close_shots} shot(s). "
                           f"Waiting for {foe.title()} to choose return fire.")]
    if not lines:
        return [ev("info", f"{attacker.title()} declares {len(parts)} close assaults: {close_shots} shot(s) at {len(parts)} target(s). "
                           f"Waiting for {foe.title()} to choose return fire.")]
    return [ev("info", f"{attacker.title()} declares an attack: {shots} long-range shot(s) at {targets} target(s) and "
                       f"{len(parts)} close assault(s) with {close_shots} shot(s). "
                       f"Waiting for {foe.title()} to choose intercepts and return fire.")]


def _resolve_attack(state, cat, pend, defense, rng=None):
    """Step 2 of a combined attack: validate everything (nothing is spent if any part is refused), spend AP and all
    supply up front, then resolve the long-range strike first and the assaults in the declared order.
    defense = {intercepts: [...], returns: [{target, shots}]}."""
    defense = defense or {}
    lines, parts, demand = _attack_parts(state, cat, pend["attacks"], pend["assaults"])
    intercepts = defense.get("intercepts") or []
    pool = []
    if lines:
        pool = _intercept_pool(state, cat, intercepts, {t["team"] for _, _, t, _ in lines}, demand)
    elif any(whole_number(i.get("attempts"), "Intercept attempts") for i in intercepts):
        raise RuleError("Nothing to intercept: no long-range shots are incoming")
    asked = {}  # assaulted unit id -> the defender's return shots
    for r in defense.get("returns") or []:
        d = get_unit(state, r.get("target"))
        if d["id"] not in {x["id"] for x, _ in parts}:
            raise RuleError(f"{d['name']} is not being assaulted")
        asked[d["id"]] = asked.get(d["id"], 0) + whole_number(r.get("shots", 0), "Defender shots")
    fights = []  # (defender, side, return shots, return weapon, fixed)
    for d, side in parts:
        dshots, dw, fixed = _close_defense(state, cat, d, asked.get(d["id"], 0), demand)
        fights.append((d, side, dshots, dw, fixed))
    check_supply(state, cat, demand)  # attacker and defender together, once
    events = spend_ap(state, _attack_ap(lines, parts), _attack_label(lines, parts))
    for s, w, _, n in lines:  # everything declared is spent up front
        spend(s, w, n)
        s["fired_turn"] = state["turn"]
    _spend_pool(state, pool)
    for d, side, dshots, dw, fixed in fights:
        for x in side:
            spend(x["unit"], x["weapon"], x["left"])
            x["unit"]["fired_turn"] = state["turn"]  # a unit that fires and assaults in one attack is marked once
        if dshots and not fixed:
            spend(d, dw, dshots)
            d["defended_turn"] = state["turn"]
    if lines and fights:
        events.append(ev("info", f"Attack: the long-range strike resolves first, then {len(fights)} close assault(s) in the declared order"))
    if lines:
        _lrs_fight(state, lines, pool, events, rng)
    for d, side, dshots, dw, fixed in fights:
        if not is_alive(d):
            declared = sum(x["left"] for x in side)
            events.append(ev("info", f"{d['name']} is already destroyed: the close assault on it is called off; "
                                     f"its {declared} declared shot(s) are still spent"))
            continue
        _close_fight(state, side, d, dshots, dw, events, rng)
    return events


def commit_defense(state, cat, p, rng=None):
    """Step 2: the defender's choice (p = {intercepts: [...]} for a strike, {shots: n} for an assault).
    Clears the pending engagement first so the normal strike / assault code can run, and puts it
    back if that code refuses (Api.action also rolls the whole state back on any error)."""
    pend = state.get("pending")
    if not pend:
        raise RuleError("No engagement is waiting")
    if pend["kind"] == "card":  # a card use has its own defender step (it needs the card catalog)
        raise RuleError("A card use is waiting: it is committed with cards.commit_card")
    if pend["kind"] == "card_select":  # the owner's follow-up step after a roll: cards.commit_select
        raise RuleError("A card selection is waiting: pick its units (or none) with card_select")
    state["pending"] = None  # must be cleared first, or require_phase would refuse
    try:
        if pend["kind"] == "attack":
            return _resolve_attack(state, cat, pend, p, rng)
        if pend["kind"] == "lrs":
            return long_range_strike(state, cat, pend["attacks"], p.get("intercepts", []), rng)
        shots = p["shots"] if "shots" in p else next((r.get("shots", 0) for r in p.get("returns") or []  # the combined form
                                                      if r.get("target") == pend["target"]), 0)
        return close_combat(state, cat, pend["attackers"], {"unit": pend["target"], "shots": shots}, rng)
    except Exception:
        state["pending"] = pend  # bad defender input: the engagement stays waiting
        raise


def cancel_pending(state, cc=None):
    """Withdraw a waiting engagement. Nothing was spent at declaration, so nothing is refunded. A card selection can't be
    withdrawn: the roll already happened."""
    pend = state.get("pending")
    if not pend:
        raise RuleError("No engagement is waiting")
    if pend["kind"] == "card_select":
        from . import cards
        name = cards.pending_select_view(state, cc)["card_name"]
        raise RuleError(f"Select the units (or none) to finish {name}")
    state["pending"] = None
    return [ev("info", f"{pend['attacker'].title()} cancels the {PENDING_NAMES[pend['kind']]}: nothing spent")]


def pending_incoming(state, cc=None):
    """What the defender may see: shot totals per target (strike), or attacker names and a total (assault).
    For a card use: {card_name, detection, bmd_penalty, targets: [per-target totals]}."""
    pend = state.get("pending")
    if not pend:
        return None
    if pend["kind"] == "card":
        from . import cards
        return cards.pending_card_incoming(state, cc)
    if pend["kind"] == "card_select":
        from . import cards
        return cards.pending_select_view(state, cc)
    if pend["kind"] in ("lrs", "attack"):
        totals = {}  # target id -> total shots, in the order targets first appear
        for a in pend["attacks"]:
            totals[a["target"]] = totals.get(a["target"], 0) + a["shots"]
        strikes = [{"target": uid, "name": state["units"][uid]["name"], "shots": n} for uid, n in totals.items()]
        if pend["kind"] == "lrs":
            return strikes
        return {"strikes": strikes,
                "assaults": [{"target": a["target"], "name": state["units"][a["target"]]["name"],
                              "attackers": [{"unit": x["unit"], "name": state["units"][x["unit"]]["name"]} for x in a["attackers"]],
                              "shots": sum(x["shots"] for x in a["attackers"])} for a in pend["assaults"]]}
    return {"target": pend["target"], "name": state["units"][pend["target"]]["name"],
            "attackers": [{"unit": a["unit"], "name": state["units"][a["unit"]]["name"]} for a in pend["attackers"]],
            "shots": sum(a["shots"] for a in pend["attackers"])}


# ---------------------------------------------------------------- submarines & ASW

def _asw_check(cat, hunter, sub, events, rng=None, kill=ASW_KILL_ROLL) -> bool:
    """Detect roll vs the sub's detect rating, then a d20 <= kill (10 unless a card says otherwise) sinks it. True if sunk."""
    detect = unit_type(cat, sub)["detect"]
    dr = d20(rng)
    if not succeeds(dr, detect):
        events.append(ev("miss", f"{hunter['name']} ASW: detect roll {dr} > {detect}, {sub['name']} not detected"))
        return False
    events.append(ev("info", f"{hunter['name']} ASW: detect roll {dr} ≤ {detect}, {sub['name']} detected"))
    ar = d20(rng)
    if succeeds(ar, kill):
        events.append(ev("info", f"ASW attack roll {ar} ≤ {kill}"))
        sub["hp"] = 0
        events.append(ev("kill", f"{sub['name']} DESTROYED"))
        return True
    events.append(ev("miss", f"ASW attack roll {ar} > {kill}: {sub['name']} evades"))
    return False


def asw_attack(state, cat, hunter_id, sub_id, rng=None):
    require_phase(state, "engage")
    hunter, sub = get_unit(state, hunter_id), get_unit(state, sub_id)
    require_ready(state, hunter)
    require_ready(state, sub)
    require_acting(state, hunter)  # the hunter must be in the acting task force
    require_not_blocked(state, hunter)
    require_enemies(hunter, sub)
    if not unit_type(cat, hunter)["asw"]:
        raise RuleError(f"{hunter['name']} has no ASW capability")
    if unit_type(cat, sub)["category"] != "sub":
        raise RuleError(f"{sub['name']} is not a submarine")
    events = spend_ap(state, 1, "ASW attack")  # 1 AP, charged before the dice
    rec = _record(state, "asw", hunter["team"], [hunter["name"]], sub, 1, 0, p_roll(unit_type(cat, sub)["detect"]) * p_roll(ASW_KILL_ROLL))
    _asw_check(cat, hunter, sub, events, rng)
    rec["killed"] = not is_alive(sub)
    return events


def check_torpedo_target(cat, target, distance):
    """A torpedo can only hit a ship up to TORPEDO_RANGE hexes away."""
    if unit_type(cat, target)["category"] != "ship":
        raise RuleError("Torpedoes can only target ships")
    if whole_number(distance, "Distance") > TORPEDO_RANGE:
        raise RuleError(f"Target is out of torpedo range (max {TORPEDO_RANGE} hexes)")


def _torpedo_shot(state, cat, sub, w, target, events, rng=None):
    """One torpedo from a sub: an ASW-capable target searches first, and the sub is sunk if it is found and hit.
    Otherwise the torpedo (unlimited supply) rolls against the sub's torpedo rating. True if the torpedo was fired."""
    eff, parts = roll_parts(state, sub, w, target)
    asw = unit_type(cat, target)["asw"]  # the chance the sub gets through the search is part of the probability of kill
    survive = 1 - p_roll(unit_type(cat, sub)["detect"]) * p_roll(ASW_KILL_ROLL) if asw else 1.0
    rec = _record(state, "torpedo", sub["team"], [sub["name"]], target, 1, 0, survive * p_roll(eff) * (target["hp"] == 1))
    if asw:
        events.append(ev("info", f"{target['name']} is ASW-capable and searches first"))
        if _asw_check(cat, target, sub, events, rng):
            events.append(ev("info", "Torpedo not fired"))
            return False
    spend(sub, w)
    shown = format_rating(w["roll"], eff, parts)[1:]
    events.extend(reveal_sources(state, sub, w, target))
    r = d20(rng)
    if succeeds(r, eff):
        events.append(ev("info", f"{sub['name']} torpedo rolled {r} ≤ {shown}: hit"))
        damage(target, events)
    else:
        events.append(ev("miss", f"{sub['name']} torpedo rolled {r} > {shown}: miss"))
    rec["killed"] = not is_alive(target)
    return True


def torpedo_attack(state, cat, sub_id, target_id, distance, rng=None):
    """ASW-capable targets get an ASW check first; if the sub survives it fires one torpedo (unlimited supply)."""
    require_phase(state, "engage")
    sub, target = get_unit(state, sub_id), get_unit(state, target_id)
    w = weapon(cat, sub, "torpedo", "torpedo")
    require_ready(state, sub)
    require_ready(state, target)
    require_acting(state, sub)  # the firing sub must be in the acting task force
    require_not_blocked(state, sub)
    require_enemies(sub, target)
    check_torpedo_target(cat, target, distance)
    check_supply(state, cat, {(sub["id"], "torpedo"): 1})
    events = spend_ap(state, 1, "Torpedo attack")  # charged even if the ASW search sinks the sub first
    _torpedo_shot(state, cat, sub, w, target, events, rng)
    return events


# ---------------------------------------------------------------- supply ops & manual edits

def resupply(state, cat, from_id, to_id, slot, amount):
    """Draw down a supply unit of the active task force to refill any unit on the same team.

    Only allowed in the resupply phase, i.e. after the task force's engagements.
    """
    require_phase(state, "resupply")
    src, dst = get_unit(state, from_id), get_unit(state, to_id)
    require_ready(state, src)
    require_ready(state, dst)
    if unit_type(cat, src)["category"] != "logistics":
        raise RuleError(f"{src['name']} is not a supply unit")
    active = state["task_forces"][state["active_tf"]]
    if from_id not in active["units"]:
        raise RuleError(f"{src['name']} is not in {active['name']}, which is acting")
    require_not_blocked(state, src)
    m = blocked(state, src, "resupply")  # Logistics attack
    if m:
        raise RuleError(f"{src['name']} can't resupply this turn ({m['label']})")
    if src is dst:
        raise RuleError("A supply unit cannot resupply itself")
    if src["team"] != dst["team"]:
        raise RuleError(f"{dst['name']} is not on your team")
    if slot not in dst["supply"]:
        raise RuleError(f"{dst['name']} has no supply slot {slot}")
    n = whole_number(amount, "Amount")
    cap = slot_def(cat, dst, slot)["start"]
    room = cap - dst["supply"][slot]
    if n < 1:
        raise RuleError("Amount must be at least 1")
    if n > src["supply"]["s1"]:
        raise RuleError(f"{src['name']} only has {src['supply']['s1']} supply")
    if n > room:
        raise RuleError(f"{dst['name']} can only take {room} more (full is {cap})")
    events = spend_ap(state, 1, "Resupply")  # 1 AP per transfer, after every rule check
    src["supply"]["s1"] -= n
    dst["supply"][slot] += n
    label = slot_def(cat, dst, slot)["label"]
    return events + [ev("info", f"{src['name']} gave {n} {label} supply to {dst['name']} "
                                f"({dst['supply'][slot]}/{cap}); {src['name']} has {src['supply']['s1']} left",
                        team=src["team"], public=f"{src['name']} resupplied {dst['name']}")]  # supply left stays private


def umpire_edit(state, cat, p, cc=None):
    """Umpire override of any game value; bypasses phase, landing and dead-unit locks.

    While an engagement is pending, active_tf, order and phase edits are refused.
    p["what"] is one of: unit (uid, field = "hp" or a supply slot, value), turn, active_tf,
    order (value = list of current task force indexes in their new order), phase,
    landed (tf, value), initiative, reopen, cp (team, value), ap (tf, value in per_tf mode or
    team, value in team mode), network (team, value) and influence (value, clamped to -10..+10).
    Phase may also be "buy" (Blue buys first). Card edits (card_add and so on) are in cards.umpire_card_edit.
    Editing turn or active_tf never refills AP or grants CP.
    """
    what = p.get("what")
    if str(what).startswith("card_"):  # edits of card instances
        from . import cards
        return cards.umpire_card_edit(state, cat, cc or cards.default_catalog(), p)
    if what in ("active_tf", "order", "phase"):  # every other edit is fine while an engagement waits
        require_no_pending(state)
    if what == "unit":
        u = get_unit(state, p.get("unit"))
        field, value = p.get("field"), whole_number(p.get("value"), "Value")
        if field == "hp":
            from . import cards
            u["hp"] = min(value, max_hp(cat, u))
            text = f"{u['name']} HP set to {u['hp']}"
            cards.resync_host_hp(state, u["id"])  # an edit is not a hit: it must not reveal the host's cards
            private = cards.has_unrevealed(state, u["id"])  # then the other team sees only that HP was edited
            kind, full = ("info", text) if is_alive(u) else ("kill", text + ": DESTROYED")
            if private:
                return [ev(kind, full, team=u["team"], public=f"Umpire edited {u['name']}'s HP")]
            return [ev(kind, full)]
        if field not in u["supply"]:
            raise RuleError(f"Unknown field {field}")
        s = slot_def(cat, u, field)
        u["supply"][field] = min(value, s["start"])
        return [ev("info", f"{u['name']} {s['label']} supply set to {u['supply'][field]}",
                   team=u["team"], public=f"Umpire edited {u['name']}'s supply")]  # the number is private
    if what == "turn":
        state["turn"] = max(1, whole_number(p.get("value"), "Turn"))
        return [ev("info", f"Turn number set to {state['turn']}")]
    if what == "active_tf":
        i = whole_number(p.get("value"), "Task force")
        if i >= len(state["task_forces"]):
            raise RuleError("No such task force")
        state["active_tf"], state["phase"], state["buy_team"] = i, "engage", None
        return [ev("info", f"{state['task_forces'][i]['name']} is now acting")]
    if what == "order":
        tfs = state["task_forces"]
        order = [whole_number(i, "Task force") for i in p.get("value") or []]
        if sorted(order) != list(range(len(tfs))):
            raise RuleError("Turn order must list every task force exactly once")
        active = tfs[state["active_tf"]]
        state["task_forces"] = [tfs[i] for i in order]
        state["active_tf"] = state["task_forces"].index(active)  # whoever had the turn keeps it
        return [ev("info", "Turn order: " + " → ".join(tf["name"] for tf in state["task_forces"]))]
    if what == "phase":
        names = {"buy": "buying cards", "order": "choosing turn order", "engage": "engagements", "resupply": "resupply"}
        if p.get("value") not in names:
            raise RuleError("Phase must be buy, order, engage or resupply")
        state["phase"] = p["value"]
        state["buy_team"] = "blue" if p["value"] == "buy" else None  # Blue buys first, as at the start of a game
        return [ev("info", f"Phase set to {names[p['value']]}")]
    if what == "landed":
        tf = state["task_forces"][whole_number(p.get("tf"), "Task force")]
        tf["landed"] = bool(p.get("value"))
        return [ev("info", f"{tf['name']} marked {'landed' if tf['landed'] else 'not landed'}")]
    if what == "initiative":
        state["initiative"]["value"] = int(p.get("value"))
        return [ev("info", f"Initiative set to {state['initiative']['value']}")]
    if what == "reopen":
        state["winner"], state["win_reason"] = None, None
        return [ev("info", "Game reopened")]
    if what == "cp":  # command points: whole number, no cap
        team, value = team_key(p.get("team")), whole_number(p.get("value"), "Command points")
        state["command_points"][team] = value  # the number is private: a change would give card purchases away
        return [ev("info", f"{team.title()} command points set to {value}",
                   team=team, public=f"Umpire edited {team.title()}'s command points")]
    if what == "ap":
        mode = state["ap_rules"]["mode"]
        if mode == "off":  # report this before complaining about the value
            raise RuleError("Action points are off in this game")
        value = whole_number(p.get("value"), "Action points")
        if mode == "per_tf":  # one number per task force
            i = whole_number(p.get("tf"), "Task force")
            if i >= len(state["task_forces"]):
                raise RuleError("No such task force")
            state["task_forces"][i]["ap"] = value
            return [ev("info", f"{state['task_forces'][i]['name']} action points set to {value}")]
        team = team_key(p.get("team"))  # team mode: one shared pool per team
        state["ap_pool"][team] = value
        return [ev("info", f"{team.title()} pool action points set to {value}")]
    if what == "network":  # cube count: whole number, no cap
        team, value = team_key(p.get("team")), whole_number(p.get("value"), "Network cubes")
        state["network"][team] = value
        return [ev("info", f"{team.title()} tactical network set to {value} cube(s): "
                           f"LRS and intercept ratings −{network_penalty(value)}")]
    if what == "influence":  # signed; clamped and win-checked by change_influence
        value = max(INFLUENCE_MIN, min(INFLUENCE_MAX, signed_number(p.get("value"), "Influence")))
        return change_influence(state, value - state["influence"], "Umpire")
    raise RuleError(f"Unknown umpire edit {what}")


def end_engagements(state):
    require_phase(state, "engage")
    state["phase"] = "resupply"
    return [ev("info", "Engagements done: resupply phase")]


# ---------------------------------------------------------------- out of supply (V0.93)

def unit_can_fire(cat, u) -> bool:
    """True if the unit has ANY weapon (lrs, close, torpedo, intercept/ADA/BMD, card-granted) that is not switched off
    and has unlimited supply or at least 1 roll left (user decision: all weapons count as ammo)."""
    return any(supply_left(u, w) is None or supply_left(u, w) > 0
               for w in unit_weapons(cat, u))  # unit_weapons already leaves out the weapons of a nullified card


def _can_be_resupplied(cat, u) -> bool:
    """Does a living unit have a finite weapon supply slot below its starting value (something a logistics unit could refill)?"""
    return any(w["supply"] is not None and u["supply"][w["supply"]] < slot_def(cat, u, w["supply"])["start"]
               for w in unit_weapons(cat, u))


def team_out_of_supply(state, cat, team) -> bool:
    """True when no living, can_play unit of the team can fire and the team has no logistics supply left to hand out
    (a living, can_play logistics unit with s1 >= 1 AND another living own unit that is short on offensive supply)."""
    mine = [u for u in state["units"].values() if u["team"] == team and is_alive(u)]
    if any(can_play(state, u) and unit_can_fire(cat, u) for u in mine):
        return False
    for lg in mine:
        if unit_type(cat, lg)["category"] == "logistics" and can_play(state, lg) and lg["supply"].get("s1", 0) >= 1:
            if any(u is not lg and _can_be_resupplied(cat, u) for u in mine):
                return False  # a logistics unit can still hand out supply to someone who needs it
    return True


# ---------------------------------------------------------------- trackers (V0.93)

import re as _re

TRACKED_CARDS = ("helo_asw", "red_helo_asw", "uuv_attack", "red_uuv_attack", "uuv_defense", "red_uuv_defense",
                 "uuv_isr", "red_uuv_isr", "unmanned_boats")  # card ids whose map markers a team may track
HELO_CARDS = ("helo_asw", "red_helo_asw")  # these have two cubes, tracked separately
GRID_TEXT = "Position must be a map square from A01 to ZZ32, like C07"


def parse_grid(s) -> str:
    """'c7' -> 'C07': one or two letters, then a number 1 to 32 (zero-padded to two digits). Anything else is refused."""
    # re.ASCII: \d must mean 0-9 only (without it Arabic-Indic or full-width digits would match and int() would accept them)
    m = _re.match(r"^\s*([A-Za-z]{1,2})\s*(\d{1,2})\s*$", s, _re.ASCII) if isinstance(s, str) else None
    if not m or not 1 <= int(m.group(2)) <= 32:
        raise RuleError(GRID_TEXT)
    return f"{m.group(1).upper()}{int(m.group(2)):02d}"


def tracker_card_deployed(c, used_uids=()) -> bool:
    """Is a tracked card on the map yet? Helo ASW: once its cubes are deployed (its one use). A card that attaches
    (UUV attack, UUV ISR, unmanned boats): once attached. Any other (UUV defense): once it has been used."""
    if c["card"] in HELO_CARDS:
        return bool(c.get("deployed"))
    return bool(c.get("host")) or c["uid"] in used_uids


def tracker_items(state, cat, cc, team) -> dict:
    """{item: label} for what a team can track now: its living subs ("unit:uid") and its held, in-play tracker cards
    ("card:uid", or "card:uid:1" / "card:uid:2" for the two cubes of a Helo ASW card)."""
    from . import cards
    cc = cc or cards.default_catalog()
    out = {}
    for uid, u in state["units"].items():  # subs: as soon as they are in play (user decision 2026-12-17)
        if u["team"] == team and is_alive(u) and can_play(state, u) and unit_type(cat, u)["category"] == "sub":
            out[f"unit:{uid}"] = u["name"]
    used = {x["card"] for x in state.get("card_uses", [])}
    for c in sorted(state["cards"].values(), key=lambda c: int(c["uid"][1:])):
        if c["owner"] != team or c["card"] not in TRACKED_CARDS or cards.card_gone(state, c):
            continue
        if not tracker_card_deployed(c, used):  # cards only once deployed on the map (user decision 2026-12-17)
            continue
        name = cards._name(state, c, cc)
        if c["card"] in HELO_CARDS:
            for n in (1, 2):
                out[f"card:{c['uid']}:{n}"] = f"{name} cube {n}"
        else:
            out[f"card:{c['uid']}"] = name
    return out


def _tracker_label(state, cc, item):
    """The label of any tracker item that is still known to the state (None if not): a unit name, a card name or 'name cube n'."""
    from . import cards
    kind, _, rest = str(item).partition(":")
    if kind == "unit" and rest in state["units"]:
        return state["units"][rest]["name"]
    if kind == "card":
        uid, _, cube = rest.partition(":")
        c = state["cards"].get(uid)
        if c is not None and c["card"] in TRACKED_CARDS and (cube in ("1", "2") if c["card"] in HELO_CARDS else cube == ""):
            return f"{cards._name(state, c, cc)} cube {cube}" if cube else cards._name(state, c, cc)
    return None


def _tracker_owner(state, item):
    """The team an item belongs to (the unit's or the card's), or None for an unknown item."""
    kind, _, rest = str(item).partition(":")
    if kind == "unit" and rest in state["units"]:
        return state["units"][rest]["team"]
    if kind == "card" and rest.partition(":")[0] in state["cards"]:
        return state["cards"][rest.partition(":")[0]]["owner"]
    return None


def track_position(state, cat, cc, team, item, pos):
    """Add a hand-entered map position (history is kept; the last entry is current) for one of the team's tracker items."""
    team = team_key(team)
    label = _tracker_label(state, cc, item)
    if label is None or _tracker_owner(state, item) != team:
        raise RuleError(f"Unknown tracker item: {item}")
    if item.startswith("unit:"):
        if unit_type(cat, state["units"][item[5:]])["category"] != "sub":
            raise RuleError(f"Unknown tracker item: {item}")
        require_alive(state["units"][item[5:]])  # "{name} is destroyed"
        if not can_play(state, state["units"][item[5:]]):
            raise RuleError(f"{label} is not in play yet")
    elif item not in tracker_items(state, cat, cc, team):
        from . import cards
        c = state["cards"][item[5:].partition(":")[0]]
        if not cards.card_gone(state, c) and not tracker_card_deployed(c, {x["card"] for x in state.get("card_uses", [])}):
            raise RuleError(f"{label} is not deployed yet")
        raise RuleError(f"{label} is no longer in play")
    pos = parse_grid(pos)
    state.setdefault("trackers", {"blue": {}, "red": {}}).setdefault(team, {}).setdefault(item, []).append({"pos": pos, "turn": state["turn"]})
    return []


def track_undo(state, team, item):
    """Take back the last position of an item (nothing else changes)."""
    team = team_key(team)
    label = _tracker_label(state, None, item)
    hist = state.setdefault("trackers", {"blue": {}, "red": {}}).setdefault(team, {}).get(item)
    if label is None and not hist:
        raise RuleError(f"Unknown tracker item: {item}")
    if label is not None and _tracker_owner(state, item) != team:
        raise RuleError(f"Unknown tracker item: {item}")
    if not hist:
        raise RuleError(f"Nothing to undo for {label or item}")
    hist.pop()
    return []


# ---------------------------------------------------------------- initiative & turns

def check_initiative(state):
    ini = state["initiative"]
    if ini["value"] >= ini["blue_wins_at"]:
        return "blue"
    if ini["value"] <= ini["red_wins_at"]:
        return "red"
    return None


def adjust_initiative(state, delta):
    require_no_pending(state)
    if state.get("phase") == "buy":
        raise RuleError("Finish buying cards first")
    state["initiative"]["value"] += int(delta)
    return [ev("info", f"Initiative now {state['initiative']['value']}")]


def playable(state, tf) -> bool:
    """Takes an activation this turn: landed and has at least one living unit."""
    return tf_in_play(tf) and any(is_alive(state["units"][uid]) for uid in tf["units"])


def check_alternation(state, tfs):
    """Playing task forces must alternate Red/Blue. Once one team has no task forces left
    to place, the other team's remaining ones may follow each other."""
    teams = [tf["team"] for tf in tfs if playable(state, tf)]
    for k in range(1, len(teams)):
        if teams[k] == teams[k - 1] and any(t != teams[k] for t in teams[k:]):
            other = "Red" if teams[k] == "blue" else "Blue"
            raise RuleError(f"Turns must alternate: two {teams[k].title()} task forces in a row "
                            f"while {other} still has a task force to place")


def set_round_order(state, order):
    """Players set the order for the turn (order = current task force indexes, new order).
    Does not refill AP: that happens once, at the turn rollover."""
    require_no_pending(state)
    if state.get("phase") == "buy":
        raise RuleError("Finish buying cards first")
    if state.get("phase") != "order":
        raise RuleError("The turn order is chosen at the start of a turn")
    tfs = state["task_forces"]
    try:
        order = [int(i) for i in order]
    except (TypeError, ValueError):
        raise RuleError("Invalid turn order") from None
    if sorted(order) != list(range(len(tfs))):
        raise RuleError("Turn order must list every task force exactly once")
    new = [tfs[i] for i in order]
    check_alternation(state, new)
    first = next((k for k, tf in enumerate(new) if playable(state, tf)), None)
    if first is None:
        raise RuleError("No task force can play")
    state["task_forces"], state["active_tf"], state["phase"] = new, first, "engage"
    names = " → ".join(tf["name"] for tf in new if playable(state, tf))
    return [ev("info", f"Turn {state['turn']} order: {names}"), ev("info", f"{new[first]['name']} is acting")]


def _next_buyer(state, after, cc=None):
    """Hand the buy step to the next team after `after` (None = from the start): Blue, then Red, skipping any team
    with no card it can buy. When nobody is left the turn-order phase begins. Returns the events."""
    from . import cards
    cc = cc or cards.default_catalog()
    order = ("blue", "red")
    rest = order if after is None else order[order.index(after) + 1:]
    nxt = next((t for t in rest if cc.buyable(t)), None)
    state["buy_team"] = nxt
    if nxt is None:
        state["phase"] = "order"
        return []
    return [ev("info", f"Turn {state['turn']}: {nxt.title()} is buying cards")]


def end_buy(state, cc=None):
    """The team that is buying has finished. The public event doesn't say what or how many cards were bought."""
    require_no_pending(state)
    if state.get("phase") != "buy":
        raise RuleError("Nobody is buying cards now")
    team = state["buy_team"]
    from . import cards
    loose = cards.unattached_bought(state, cc, team)  # attach cards bought in this step that still sit in the hand
    if loose:
        raise RuleError(f"Attach {', '.join(loose)} to a unit before you finish buying")
    events = [ev("info", f"{team.title()} finished buying", team=team, public=f"{team.title()} has finished buying")]
    return events + _next_buyer(state, team, cc)


def end_turn(state, cc=None, rng=None):
    """End the acting task force's activation: check influence, then initiative, then pass to the
    next playing task force in this turn's order. After the last one, the next turn starts with
    the buy step (turns 3 and 5) and choosing its turn order (and AP refill / CP grants via begin_turn)."""
    require_no_pending(state)
    if state.get("phase") == "buy":
        raise RuleError("Finish buying cards first")
    if state.get("phase") == "order":
        raise RuleError("Set the turn order for this turn first")
    won = check_influence_win(state)  # influence is checked before initiative
    if won:
        return won
    winner = check_initiative(state)
    if winner:
        state["winner"], state["win_reason"] = winner, "initiative"
        return [ev("kill", f"{winner.title()} meets the initiative condition: game over")]
    tfs, i = state["task_forces"], state["active_tf"]
    j = next((k for k in range(i + 1, len(tfs)) if playable(state, tfs[k])), None)
    if j is not None:
        state["active_tf"], state["phase"] = j, "engage"
        return [ev("info", f"{tfs[j]['name']} is acting")]
    # turn over: the out-of-supply check (V0.93) runs once, after every task force has played
    from . import cards
    out = {t: team_out_of_supply(state, (cc or cards.default_catalog()).unit_cat, t) for t in ("blue", "red")}
    if out["blue"] and out["red"]:
        state["winner"], state["win_reason"] = "tie", "supply"
        return [ev("kill", "Both teams are out of supply: the game is a tie")]
    if out["blue"] or out["red"]:
        loser = "blue" if out["blue"] else "red"
        state["winner"], state["win_reason"] = other_team(loser), "supply"
        return [ev("kill", f"{loser.title()} is out of supply: {other_team(loser).title()} team has won, GG")]
    # turn over: the team that did not go last chooses who goes first next turn
    chooser = "red" if tfs[i]["team"] == "blue" else "blue"
    state["turn"] += 1
    state["phase"], state["chooser"] = "order", chooser
    events = [ev("info", f"Turn {state['turn'] - 1} complete. {tfs[i]['name']} ({tfs[i]['team'].title()}) went last, "
                         f"so {chooser.title()} chooses which task force goes first in turn {state['turn']}")]
    events += begin_turn(state, cc, rng)  # AP refill, CP grants and the card reset come before buying, so grants can be spent at once
    if state["turn"] in BUY_TURNS:
        state["phase"] = "buy"
        events += _next_buyer(state, None, cc)
    return events


def can_play(state, u) -> bool:
    """Is this unit in a task force that can currently play (in play, or landed where a landing flag applies)? A unit
    in no task force counts too. Only such units keep a team alive for the annihilation rule."""
    tf = task_force_of(state, u["id"])
    return tf is None or tf_in_play(tf)


def _count_text(steps) -> str:
    """'3', '3 and 6', '3, 6 and 9': the loss counts of a milestone sentence."""
    steps = [str(n) for n in steps]
    return steps[0] if len(steps) == 1 else ", ".join(steps[:-1]) + " and " + steps[-1]


def after_action(state, cc=None, events=(), over_before=False, cause=None) -> list:
    """The hook that runs after every action (Api.action and the test harnesses call it instead of a bare cards.sweep).
    1. Sweep the cards (a card dies with its host).
    2. Record deaths, read from the state (so every kill path counts: dice, cards, umpire HP edits); a unit that is alive
       again loses its record.
    3. Every 3rd loss of a team moves the influence meter 1 (+1 for a Red loss, -1 for a Blue loss). The milestone is a
       high-water mark: a revival never lowers it. Several milestones in one action give one meter move and one event.
    4. A team with no living unit in a task force that can play (can_play) loses by annihilation. That overrides any
       other win of this action. If both teams are wiped out, the acting team wins.
    5. A win drops a waiting engagement.
    over_before = the game was already over before this action: deaths are still recorded, but the meter doesn't move
    and nobody wins. cause = the log title of the action, kept with each death. Returns the events."""
    from . import cards
    out = cards.sweep(state, cc, events)
    dead = {uid for uid, u in state["units"].items() if not is_alive(u)}
    state["deaths"] = [d for d in state["deaths"] if d["unit"] in dead]  # an umpire revival removes the record
    known = {d["unit"] for d in state["deaths"]}
    for uid, u in state["units"].items():
        if uid in dead and uid not in known:
            state["deaths"].append({"unit": uid, "team": u["team"], "turn": state["turn"], "cause": cause})
    if not over_before:
        if not state["winner"]:  # a win declared earlier in this same action stops the meter
            out += _loss_milestones(state)
        out += _annihilation(state)
    pend = state.get("pending")
    if state["winner"] and pend is not None:
        state["pending"] = None
        out.append(ev("info", f"The game is over: the waiting {PENDING_NAMES[pend['kind']]} is dropped"))
    return out


def _loss_milestones(state) -> list:
    """Pay every new loss milestone (3, 6, 9 ... losses of a team) into the influence meter, in one move."""
    moves, said = {"blue": 0, "red": 0}, []
    for t in ("blue", "red"):  # Blue first, as in the event text
        steps = len([d for d in state["deaths"] if d["team"] == t]) // 3
        old = state["loss_steps"][t]
        if steps > old:
            moves[t] = steps - old
            said.append(f"{t.title()} losses reach {_count_text([3 * k for k in range(old + 1, steps + 1)])} units")
            state["loss_steps"][t] = steps  # high-water mark: only ever goes up
    if not said:
        return []
    return change_influence(state, moves["red"] - moves["blue"], ", ".join(said))


def _annihilation(state) -> list:
    """If a team has no living unit in a task force that can play, the other team wins (the acting team if both)."""
    alive = {t: any(is_alive(u) and u["team"] == t and can_play(state, u) for u in state["units"].values()) for t in ("blue", "red")}
    if all(alive.values()):
        return []
    if not any(alive.values()):
        winner = state["task_forces"][state["active_tf"]]["team"]  # a double wipe-out goes to the acting team
        loser = other_team(winner)
    else:
        loser = "red" if alive["blue"] else "blue"
        winner = other_team(loser)
    state["winner"], state["win_reason"] = winner, "annihilation"
    return [ev("kill", f"All {loser.title()} units are destroyed: {winner.title()} team has won, GG")]


# ---------------------------------------------------------------- the end screen

def _pk_row(records) -> dict:
    """attacks, mean probability of kill (None with no attacks), expected kills (sum of pk) and real kills of some records."""
    n = len(records)
    return {"attacks": n, "mean_pk": round(sum(r["pk"] for r in records) / n, 4) if n else None,
            "expected_kills": round(sum(r["pk"] for r in records), 4), "kills": sum(1 for r in records if r["killed"])}


def game_summary(state, cc=None) -> dict:
    """Everything the game-over screen shows: the banner and reason, the cards each team held and used (the distinct cards
    a team used or attached over the whole game are listed together as `combos`), each team's losses, the theoretical
    probability of kill per turn and over all turns, and every attack record with names. Plain JSON, no hidden-information
    filter: it is only sent to the page when the game is over."""
    from . import cards
    cc = cc or cards.default_catalog()
    win, reason = state["winner"], state.get("win_reason")
    loser = other_team(win) if win in ("blue", "red") else None  # a tie has no loser (other_team("tie") would say blue)
    reason_text = {"annihilation": f"All {loser.title() if loser else ''} units are destroyed",
                   "influence": "Influence reached +10" if win == "blue" else "Influence reached −10",
                   "initiative": "Initiative condition met",
                   "supply": "Both teams are out of supply" if win == "tie" else f"{loser.title() if loser else ''} is out of supply"
                   }.get(reason, "")
    teams = ("blue", "red")
    uses = state.get("card_uses", [])
    cards_out = {t: [] for t in teams}
    for c in state["cards"].values():  # every card a team held, with how often and when it was used
        turns = [u["turn"] for u in uses if u["card"] == c["uid"]]
        cards_out[c["owner"]].append({"name": cards._name(state, c, cc), "uses": len(turns), "turns": turns, "status": c["status"]})
    for uid in dict.fromkeys(u["card"] for u in uses if u["card"] not in state["cards"]):  # removed by the umpire after a use
        mine = [u for u in uses if u["card"] == uid]
        cards_out[mine[0]["team"]].append({"name": mine[0]["name"], "uses": len(mine), "turns": [u["turn"] for u in mine], "status": "removed"})
    combos = {t: sorted({u["name"] for u in uses if u["team"] == t}) for t in teams}
    losses = {t: [] for t in teams}
    for d in state.get("deaths", []):
        u = state["units"].get(d["unit"])
        if u is not None:
            losses[d["team"]].append({"name": u["name"], "type_label": cc.unit_cat.types[u["type"]]["label"],
                                      "turn": d["turn"], "cause": d["cause"]})
    log = state.get("attack_log", [])
    turns = sorted({r["turn"] for r in log})
    banner = "The game is a tie" if win == "tie" else f"{win.title() if win else ''} team has won, GG"
    return {"winner": win, "win_reason": reason, "banner": banner, "reason_text": reason_text,
            "trackers": copy.deepcopy(state.get("trackers", {"blue": {}, "red": {}})),  # both teams' positions are revealed at the end
            "cards": cards_out, "combos": combos, "losses": losses, "loss_totals": {t: len(losses[t]) for t in teams},
            "legacy_losses": any(d["turn"] is None for d in state.get("deaths", [])),
            "pk_by_turn": [{"turn": n, **{t: _pk_row([r for r in log if r["turn"] == n and r["team"] == t]) for t in teams}} for n in turns],
            "pk_all": {t: _pk_row([r for r in log if r["team"] == t]) for t in teams},
            "attacks": [{**r, "target_name": state["units"][r["target"]]["name"]} for r in log if r["target"] in state["units"]]}


def migrate(state):
    """Bring a saved game from an older version up to the current data model (in place)."""
    state.setdefault("phase", "engage")  # saves from before turn phases existed
    state.setdefault("command_points", {"blue": 0, "red": 0})
    state.setdefault("cp_grants", [])
    state.setdefault("ap_rules", {"mode": "off", "per_turn": 0})
    state.setdefault("ap_pool", {"blue": 0, "red": 0})
    state.setdefault("network", {"blue": 0, "red": 0})
    state.setdefault("influence", 0)
    state.setdefault("pending", None)  # saves from before hidden shots had no waiting engagement
    state.setdefault("win_reason", "initiative" if state.get("winner") else None)  # old wins were all initiative
    state.setdefault("cards", {})       # V0.91 stage 3: card instances by uid, and the modifiers they cause
    state.setdefault("next_card", 1)
    if "card_seq" not in state:  # a V0.91 save: its card uids came from one shared counter, so they have no team parity
        # New uids start above every old one (no collisions): Blue's first is c(2N+1), Red's c(2N+2), where N = next_card.
        state["card_seq"] = {"blue": state["next_card"], "red": state["next_card"]}
        # Migrate-time baseline: uids numbered below it are legacy, so invariant S7 skips the parity rule for them (and only them).
        state["uid_legacy"] = state["next_card"]
    state.setdefault("modifiers", [])
    state.setdefault("next_modifier", 1)
    state.setdefault("scheduled", [])
    state.setdefault("buy_team", None)  # an old save keeps its phase: a game in progress doesn't jump into a buy step
    for tf in state["task_forces"]:
        tf.setdefault("ap", 0)
    if "loss_steps" not in state:  # stage 7: losses before this version don't move the meter after the fact
        dead = {t: [uid for uid, u in state["units"].items() if u["team"] == t and u["hp"] < 1] for t in ("blue", "red")}
        state["loss_steps"] = {t: len(dead[t]) // 3 for t in dead}
        state["deaths"] = [{"unit": uid, "team": t, "turn": None, "cause": "before this version"} for t in dead for uid in dead[t]]
    state.setdefault("attack_log", [])
    state.setdefault("card_uses", [])
    pre_093 = "trackers" not in state  # a V0.92 (or older) save: its unattached cards keep the old attach timing
    state.setdefault("trackers", {"blue": {}, "red": {}})  # V0.93: hand-entered sub / ASW positions per team (private)
    for c in state["cards"].values():  # stage 7: when the card was bought (None = unknown / umpire-added)
        c.setdefault("bought_turn", None)
        c.setdefault("defended_turn", None)  # V0.93: kept for the save format (CAP no longer uses it)
        c.setdefault("cap_rolls_turn", None)  # V0.93: the turn of the CAP intercept budget
        c.setdefault("cap_rolls_used", 0)
        if pre_093 and c.get("host") is None:
            c["legacy_attach"] = True
        c.setdefault("legacy_attach", False)
    for u in state["units"].values():  # V0.93: the turn a unit last fired / defended (None = never)
        u.setdefault("fired_turn", None)
        u.setdefault("defended_turn", None)
    return state


def new_game(cat, scenario, game_id, use_ap=True, cc=None):
    """Start a game from a situation. use_ap=False switches AP off (the S5 opt-in choice).
    The game opens with the turn-1 buy step (Blue first) when any team has cards to buy (cc = the card catalog)."""
    tfs = scenario["task_forces"]
    if not any(tf["team"] == "blue" for tf in tfs) or not any(tf["team"] == "red" for tf in tfs):
        raise RuleError("A situation needs at least one Blue and one Red task force")
    for tf in tfs:
        if not tf["units"]:
            raise RuleError(f"{tf['name']} has no units yet. Edit the situation to add some.")
    for team in ("blue", "red"):  # otherwise the annihilation rule would end the game on the first action (user decision 2026-11-25)
        if all(tf.get("requires_landing") for tf in tfs if tf["team"] == team):
            raise RuleError(f"Every {team.title()} task force is waiting to land. At least one {team.title()} task force "
                            "must start in play, or the game would end at once. Edit the situation first.")
    first = next(i for i, tf in enumerate(tfs) if not tf.get("requires_landing"))
    ini = scenario["initiative"]
    cp = scenario.get("command_points", {})
    cp_start = cp.get("start", {})
    ap = scenario.get("action_points", {})
    mode = ap.get("mode", "off") if use_ap else "off"  # players declined optional AP: forced off
    state = {
        "id": game_id,
        "scenario": scenario["name"],
        "map": scenario.get("map", ""),
        "turn": 1,               # turn number; every playing task force activates once per turn
        "active_tf": first,
        "phase": "buy",          # buy (turns 1, 3, 5) -> order -> engage -> resupply -> (next task force) engage ...
        "buy_team": None,        # whose turn it is to buy cards during the buy phase
        "chooser": None,         # team choosing who goes first; None = players decide together (turn 1)
        "winner": None,
        "win_reason": None,      # "initiative", "influence", "annihilation" or "supply", set together with winner (winner may be "tie")
        "loss_steps": {"blue": 0, "red": 0},  # loss milestones (multiples of 3) already paid into the influence meter
        "deaths": [],            # [{unit, team, turn, cause}] one entry per unit that is dead now (private)
        "attack_log": [],        # one record per attack at a target, for the end screen (private)
        "card_uses": [],         # every card used or attached, for the end screen (private)
        "command_points": {"blue": int(cp_start.get("blue", 0)), "red": int(cp_start.get("red", 0))},
        "cp_grants": [dict(g) for g in cp.get("grants", [])],
        "ap_rules": {"mode": mode, "per_turn": int(ap.get("per_turn", 0)) if mode != "off" else 0},
        "ap_pool": {"blue": 0, "red": 0},   # shared pools, used in team mode
        "network": {"blue": 0, "red": 0},   # tactical network cubes per team
        "influence": 0,          # -10 (Red wins) .. +10 (Blue wins)
        "pending": None,         # a declared strike / assault / card use waiting for the defender (ids and ints only)
        "cards": {},             # card instances by uid ("c1", ...): see cards.py
        "next_card": 1,
        "card_seq": {"blue": 0, "red": 0},   # per-team uid counters (private)
        "modifiers": [],         # rating changes caused by cards
        "next_modifier": 1,
        "scheduled": [],         # effects due at the start of a later turn
        "initiative": {"value": ini["start"], "blue_wins_at": ini["blue_wins_at"], "red_wins_at": ini["red_wins_at"]},
        "task_forces": [{"name": tf["name"], "team": tf["team"], "units": list(tf["units"]),
                         "requires_landing": bool(tf.get("requires_landing")),
                         "landed": not tf.get("requires_landing"), "ap": 0} for tf in tfs],
        "units": {uid: {**cat.new_unit_state(uid), "fired_turn": None, "defended_turn": None} for tf in tfs for uid in tf["units"]},
        "trackers": {"blue": {}, "red": {}},  # hand-entered sub / ASW map positions per team (private)
        "log": [],
    }
    refill_ap(state)  # turn 1 starts with full AP (and no grants: grant turns are >= 2)
    _next_buyer(state, None, cc)  # Blue buys first; with nobody able to buy, the turn order opens at once
    return state
