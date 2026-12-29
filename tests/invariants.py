"""Stage 5 shared test helpers: state, privacy, undo and refusal invariants, a memory storage and rng helpers.

Every check_* returns a list of violation strings (empty = fine) so one failure shows every broken rule at once.
Every assert_* wraps a check_* and adds `where` (seed, pair, step) to the message. Plain functions, standard library only.
"""
import copy
import json
import random
import re
import zlib

from lcip import cards, engine
from lcip.api import Api
from lcip.paths import resource_dir
from lcip.storage import Storage

STATUSES = {"ready", "used", "spent", "destroyed", "discarded"}   # every legal card status
DEAD = ("destroyed", "discarded")                                  # a card in one of these is gone for good
PHASES = {"buy", "order", "engage", "resupply"}


# ---------------------------------------------------------------- helpers

def canon(g) -> str:
    """The state as sorted JSON without the `saved` stamp: used for every equality check (also proves it is plain JSON)."""
    return json.dumps({k: v for k, v in g.items() if k != "saved"}, sort_keys=True)


def canon_no_trackers(g) -> str:
    """canon without the trackers: a game undo keeps the positions typed in since, so the undo comparison leaves them out."""
    return json.dumps({k: v for k, v in g.items() if k not in ("saved", "trackers")}, sort_keys=True)


class MemoryStorage(Storage):
    """Storage that never touches the disk: presets from the bundled file, saves in a dict, the PIN as a plain string."""

    def __init__(self):
        bundled = json.loads((resource_dir() / "data" / "scenarios.json").read_text(encoding="utf-8"))
        self.scen = {sc["name"]: sc for sc in bundled["scenarios"]}
        self.games = {}
        self.pin = None
        self.saves = 0                                             # how many times save_game ran

    def list_scenarios(self):
        return [copy.deepcopy(s) for s in self.scen.values()]

    def get_scenario(self, name):
        if name not in self.scen:
            raise ValueError(f"No situation named {name}")
        return copy.deepcopy(self.scen[name])

    def save_scenario(self, sc, original_name=None):
        self.scen[sc["name"]] = copy.deepcopy(sc)

    def delete_scenario(self, name):
        self.scen.pop(name, None)

    def umpire_pin_set(self):
        return self.pin is not None

    def set_umpire_pin(self, pin):
        self.pin = pin                                             # no PBKDF2 here: 200,000 rounds would dominate the runtime

    def check_umpire_pin(self, pin):
        return pin == self.pin

    def list_games(self):
        return [{"id": k, "scenario": g["scenario"], "turn": g["turn"], "winner": g.get("winner"), "saved": g.get("saved", "")}
                for k, g in ((k, json.loads(v)) for k, v in self.games.items())]

    def save_game(self, game):
        self.games[game["id"]] = json.dumps(game)
        self.saves += 1

    def load_game(self, game_id):
        return json.loads(self.games[game_id])

    def delete_game(self, game_id):
        self.games.pop(game_id, None)


def raw(api, name, *args):
    """An Api endpoint without the _endpoint wrapper: a RuleError propagates as a refusal; any other exception is a bug."""
    return getattr(Api, name).__wrapped__(api, *args)


def view_as(api, viewer):
    """api._view() as `viewer` ("blue", "red", None) sees it, umpire off; the Api's own viewer and umpire flag are restored."""
    saved = api._viewer, api._umpire
    api._viewer, api._umpire = viewer, False
    try:
        return api._view()
    finally:
        api._viewer, api._umpire = saved


class CountingRng(random.Random):
    """A seeded rng that counts randint calls (every die the engine rolls goes through randint)."""

    def __init__(self, seed):
        super().__init__(seed)
        self.calls = 0
        self.rolls = []                                            # every value returned, for replay output

    def randint(self, a, b):
        self.calls += 1
        v = super().randint(a, b)
        self.rolls.append(v)
        return v


class NoSystemRng:
    """Installed as engine._system_rng by the pair sweep: any fallback to it means an rng was not passed through."""

    def randint(self, a, b):
        raise AssertionError("engine used the system rng: an rng was not passed through")


def seed_of(*parts) -> int:
    """A seed that is the same in every run (never hash(): string hashes change between runs)."""
    return zlib.crc32("|".join(map(str, parts)).encode())


# ---------------------------------------------------------------- state invariants (S1 to S15)

def check_state(g, cat, cc, text=None) -> list:
    """S1 to S15: the rules every game state must satisfy after every action. text = canon(g) when the caller already has it
    (saves one JSON dump in S15; the check is the same)."""
    bad = []
    units, cds = g["units"], g["cards"]
    # S1: hit points
    for uid, u in units.items():
        top = engine.max_hp(cat, u)
        if not isinstance(u["hp"], int) or isinstance(u["hp"], bool) or not 0 <= u["hp"] <= top:
            bad.append(f"S1 {uid} hp {u['hp']!r} outside 0..{top}")
    # S2: supply values and keys
    for uid, u in units.items():
        want = {s["key"] for s in cat.types[u["type"]]["supplies"]} | {s["key"] for s in u.get("card_slots", [])}
        if set(u["supply"]) != want:
            bad.append(f"S2 {uid} supply keys {sorted(u['supply'])} != {sorted(want)}")
        for k, v in u["supply"].items():
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                bad.append(f"S2 {uid} supply {k}={v!r}")
    # S3: tactical network
    for t in ("blue", "red"):
        n = g["network"][t]
        if not isinstance(n, int) or n < 0:
            bad.append(f"S3 network {t}={n!r}")
    # S4: influence and its win
    inf = g["influence"]
    if not isinstance(inf, int) or not engine.INFLUENCE_MIN <= inf <= engine.INFLUENCE_MAX:
        bad.append(f"S4 influence {inf!r}")
    elif inf >= engine.INFLUENCE_MAX and (g["winner"], g["win_reason"]) not in (("blue", "influence"), (g["winner"], "annihilation")):
        bad.append(f"S4 influence {inf} but winner {g['winner']}/{g['win_reason']}")  # stage 7: annihilation may override the influence win
    elif inf <= engine.INFLUENCE_MIN and (g["winner"], g["win_reason"]) not in (("red", "influence"), (g["winner"], "annihilation")):
        bad.append(f"S4 influence {inf} but winner {g['winner']}/{g['win_reason']}")
    # S5: action points
    mode = g["ap_rules"]["mode"]
    if mode == "per_tf":
        bad += [f"S5 {tf['name']} ap {tf['ap']!r}" for tf in g["task_forces"] if not isinstance(tf["ap"], int) or tf["ap"] < 0]
    elif mode == "team":
        bad += [f"S5 pool {t} {v!r}" for t, v in g["ap_pool"].items() if not isinstance(v, int) or v < 0]
    else:
        if any(tf["ap"] for tf in g["task_forces"]) or any(g["ap_pool"].values()):
            bad.append("S5 AP are off but a value is not 0")
    # S6: command points
    for t, v in g["command_points"].items():
        if not isinstance(v, int) or v < 0:
            bad.append(f"S6 command points {t}={v!r}")
    # S7: card fields
    for key, c in cds.items():
        d = cc.cards.get(c["card"])
        if c["status"] not in STATUSES:
            bad.append(f"S7 {key} status {c['status']!r}")
        if d is None:
            bad.append(f"S7 {key} unknown card id {c['card']!r}")
        if c["owner"] not in ("blue", "red"):
            bad.append(f"S7 {key} owner {c['owner']!r}")
        if not isinstance(c["hp"], int) or c["hp"] < 0:
            bad.append(f"S7 {key} hp {c['hp']!r}")
        if c["uid"] != key or not key.startswith("c") or int(key[1:]) >= g["next_card"]:
            bad.append(f"S7 {key} uid {c['uid']!r} / next_card {g['next_card']}")
        # Parity rule: Blue's uid numbers are odd, Red's even. The only exemption is a uid numbered below `uid_legacy`, the
        # next_card value engine.migrate stored when it upgraded a V0.91 save (whose uids came from one shared counter).
        legacy = g.get("uid_legacy", 0)
        if not isinstance(legacy, int) or isinstance(legacy, bool) or not 0 <= legacy <= g["next_card"]:
            bad.append(f"S7 uid_legacy {legacy!r} is not an int in 0..next_card")
            legacy = 0
        if "card_seq" not in g or c["owner"] not in g["card_seq"]:
            bad.append(f"S7 {key} no card_seq")
        elif key[1:].isdigit() and int(key[1:]) >= max(1, legacy) and int(key[1:]) % 2 != (1 if c["owner"] == "blue" else 0):
            bad.append(f"S7 {key} uid parity does not match owner {c['owner']}")
        nu = c["nullified_until"]
        if not (nu is None or nu == "permanent" or (isinstance(nu, int) and not isinstance(nu, bool))):
            bad.append(f"S7 {key} nullified_until {nu!r}")
    # S8: modifiers
    seen = set()
    for m in g["modifiers"]:
        src = cds.get(m["source"])
        if src is None:
            bad.append(f"S8 modifier {m['id']} source {m['source']} does not exist")
        elif src["status"] in DEAD:
            bad.append(f"S8 modifier {m['id']} source {m['source']} is {src['status']}")
        if m["id"] in seen or m["id"] >= g["next_modifier"]:
            bad.append(f"S8 modifier id {m['id']} duplicate or >= next_modifier {g['next_modifier']}")
        seen.add(m["id"])
        ul = m["uses_left"]
        if ul is not None and ul < 0:
            bad.append(f"S8 modifier {m['id']} uses_left {ul}")
        if "block" in m["kinds"] and ul == 0:
            bad.append(f"S8 block modifier {m['id']} has uses_left 0 and was not removed")
        if m["until_turn"] is not None and m["until_turn"] < g["turn"]:
            bad.append(f"S8 modifier {m['id']} expired (until {m['until_turn']}, turn {g['turn']})")
        for k in ("units", "against"):
            for uid in m[k] or []:
                if uid not in units:
                    bad.append(f"S8 modifier {m['id']} {k} names unknown unit {uid}")
        for cid in m.get("against_cards") or []:
            if cid not in cds:
                bad.append(f"S8 modifier {m['id']} against_cards names unknown card {cid}")
    # S9: armed card interceptors
    for key, c in cds.items():
        icp = c.get("interceptor")
        if icp is not None and (icp["left"] < 0 or icp["until_turn"] < g["turn"]):
            bad.append(f"S9 {key} interceptor {icp}")
    # S10: hosts
    for key, c in cds.items():
        if c["host"] is None:
            continue
        h = units.get(c["host"])
        if h is None:
            bad.append(f"S10 {key} host {c['host']} does not exist")
        elif h["team"] != c["owner"]:
            bad.append(f"S10 {key} host {c['host']} is on the other team")
        elif c["status"] not in DEAD and not engine.is_alive(h):
            bad.append(f"S10 {key} is {c['status']} on dead host {c['host']}")
    # S11: host bookkeeping
    for uid, u in units.items():
        live = [c for c in cds.values() if c["host"] == uid and c["status"] not in DEAD]
        want = sum(cards._hp_bonus(cc.cards[c["card"]]) for c in live)
        if u.get("hp_bonus", 0) != want:
            bad.append(f"S11 {uid} hp_bonus {u.get('hp_bonus', 0)} != {want}")
        ids = {c["uid"] for c in live}
        for s in u.get("card_slots", []):
            if s["card"] not in ids:
                bad.append(f"S11 {uid} slot {s['key']} names card {s['card']} that is not attached and alive")
        for w in u.get("card_weapons", []):
            if w["card"] not in ids:
                bad.append(f"S11 {uid} weapon {w['key']} names card {w['card']} that is not attached and alive")
    # S12: charges
    for key, c in cds.items():
        if c["charges"] is not None and c["charges"] < 0:
            bad.append(f"S12 {key} charges {c['charges']}")
        if cc.cards[c["card"]]["charges"] is not None and c["charges"] == 0 and c["status"] == "ready":
            bad.append(f"S12 {key} has 0 charges but is ready")
    # S13: the waiting engagement
    pend = g["pending"]
    if pend is not None:
        if pend["kind"] not in engine.PENDING_NAMES:
            bad.append(f"S13 pending kind {pend['kind']!r}")
        named = [a.get(k) for a in pend.get("attacks", []) for k in ("shooter", "target")]
        named += [a["unit"] for a in pend.get("attackers", [])] + ([pend["target"]] if "target" in pend else [])
        for a in pend.get("assaults", []):  # a combined attack: every assault names its target and attackers
            named += [a["target"]] + [x["unit"] for x in a["attackers"]]
        for p in (pend.get("payload") or {}).get("targets", []):
            named.append(p["unit"])
        bad += [f"S13 pending names unknown unit {u}" for u in named if u not in units]
        if "card" in pend and pend["card"] not in cds:
            bad.append(f"S13 pending names unknown card {pend['card']}")
        if pend["kind"] == "card_select":
            owner = cds[pend["card"]]["owner"] if pend.get("card") in cds else None
            if not pend["attacker"] == pend["defender"] == owner:
                bad.append(f"S13 card_select attacker/defender {pend['attacker']}/{pend['defender']} != owner {owner}")
        elif pend["attacker"] == pend["defender"]:
            bad.append("S13 pending attacker == defender")
    # S14: task forces and phase
    listed = {}
    for i, tf in enumerate(g["task_forces"]):
        for uid in tf["units"]:
            if uid not in units:
                bad.append(f"S14 {tf['name']} lists unknown unit {uid}")
            if uid in listed:
                bad.append(f"S14 unit {uid} is in task forces {listed[uid]} and {i}")
            listed[uid] = i
    for uid, u in units.items():
        if u.get("spawned_by") and uid not in listed:
            bad.append(f"S14 spawned unit {uid} is in no task force")
    if not 0 <= g["active_tf"] < len(g["task_forces"]):
        bad.append(f"S14 active_tf {g['active_tf']}")
    if g["phase"] not in PHASES:
        bad.append(f"S14 phase {g['phase']!r}")
    if g["phase"] == "buy" and (g["turn"] not in engine.BUY_TURNS or not g["buy_team"]):
        bad.append(f"S14 buy phase on turn {g['turn']} with buy_team {g['buy_team']!r}")
    # S16 (V0.93): the fired / defended marks and the CAP budget stamp are None or a turn that has come
    for uid, u in units.items():
        for key in ("fired_turn", "defended_turn"):
            v = u.get(key)
            if v is not None and not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= g["turn"]):
                bad.append(f"S16 {uid} {key} {v!r} with turn {g['turn']}")
    for uid, c in cds.items():
        for key in ("defended_turn", "cap_rolls_turn"):
            v = c.get(key)
            if v is not None and not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= g["turn"]):
                bad.append(f"S16 card {uid} {key} {v!r} with turn {g['turn']}")
    # S17 (V0.93): the trackers hold only valid squares and turns
    for team, items in g["trackers"].items():
        for item, hist in items.items():
            for h in hist:
                try:
                    ok = engine.parse_grid(h["pos"]) == h["pos"] and isinstance(h["turn"], int) and h["turn"] <= g["turn"]
                except engine.RuleError:
                    ok = False
                if not ok:
                    bad.append(f"S17 tracker {team} {item} entry {h!r}")
    # S15: plain JSON
    try:
        if text is None:
            same = json.loads(json.dumps(g)) == g
        else:
            same = json.loads(text) == {k: v for k, v in g.items() if k != "saved"}
        if not same:
            bad.append("S15 the state does not survive a JSON round trip")
    except (TypeError, ValueError) as e:
        bad.append(f"S15 the state is not plain JSON: {e}")
    return bad


def assert_state(g, cat, cc, where=""):
    """Fail with every state violation (and `where`) if any rule is broken."""
    bad = check_state(g, cat, cc)
    assert not bad, f"{where} | " + "; ".join(bad)


# ---------------------------------------------------------------- stage 7: progress rules (L1 to L5) and step rules (T1, T2)

ATTACK_KINDS = {"lrs", "close", "torpedo", "asw", "card_strike", "card_torpedo"}


def check_progress(g, cat, cc) -> list:
    """L1 to L5: rules that hold after engine.after_action (so only the sweep step, the rollover and the simulator call it:
    scripted engine tests skip the hook)."""
    bad = []
    units = g["units"]
    # L1: the death records are exactly the dead units, once each, with the right team
    ids = [d["unit"] for d in g["deaths"]]
    dead = {uid for uid, u in units.items() if u["hp"] < 1}
    if len(ids) != len(set(ids)) or set(ids) != dead:
        bad.append(f"L1 deaths {sorted(ids)} != dead units {sorted(dead)}")
    bad += [f"L1 death of {d['unit']} lists team {d['team']}" for d in g["deaths"] if d["unit"] in units and units[d["unit"]]["team"] != d["team"]]
    # L2: the loss milestones paid never exceed what the losses allow, and (while the game runs) keep up with them
    for t in ("blue", "red"):
        lost = len([d for d in g["deaths"] if d["team"] == t])
        total = len([u for u in units.values() if u["team"] == t])
        steps = g["loss_steps"][t]
        if not g["winner"] and steps < lost // 3:
            bad.append(f"L2 {t} loss_steps {steps} < {lost}//3 with no winner")
        if steps > total // 3:
            bad.append(f"L2 {t} loss_steps {steps} > {total}//3")
    # L3: a team with no living unit in a task force that can play means the game is over
    for t in ("blue", "red"):
        if not any(engine.is_alive(u) and u["team"] == t and engine.can_play(g, u) for u in units.values()) and not g["winner"]:
            bad.append(f"L3 {t} has no living unit that can play, but nobody has won")
    # L4: one copy: at most one held (bought, not gone) copy of a card per team
    held = {}
    for c in g["cards"].values():
        if c.get("bought_turn") is not None and not cards.card_gone(g, c):
            held[(c["owner"], c["card"])] = held.get((c["owner"], c["card"]), 0) + 1
    bad += [f"L4 {owner} holds {n} bought copies of {cid}" for (owner, cid), n in held.items() if n > 1]
    # S18 (V0.93): a bought attach card that is still unattached sits in its own buy step, nowhere else (old saves are legacy)
    for c in g["cards"].values():
        if (c.get("bought_turn") is not None and not c.get("legacy_attach") and c["host"] is None and c["status"] == "ready"
                and cc.cards[c["card"]]["attach"] is not None):
            if not (g.get("phase") == "buy" and g.get("buy_team") == c["owner"] and c["bought_turn"] == g["turn"]):
                bad.append(f"S18 unattached bought card {c['uid']} outside its buy step (phase {g.get('phase')}, turn {g['turn']})")
    # L5: the attack records
    for i, r in enumerate(g["attack_log"]):
        if not (isinstance(r["pk"], (int, float)) and 0 <= r["pk"] <= 1):
            bad.append(f"L5 record {i} pk {r['pk']!r}")
        if not (isinstance(r["turn"], int) and r["turn"] <= g["turn"]):
            bad.append(f"L5 record {i} turn {r['turn']!r} > {g['turn']}")
        if r["target"] not in units:
            bad.append(f"L5 record {i} target {r['target']!r} unknown")
        if r["kind"] not in ATTACK_KINDS:
            bad.append(f"L5 record {i} kind {r['kind']!r}")
    return bad


_MILESTONE = re.compile(r"(Blue|Red) losses reach ((?:\d+(?:, | and )?)+) units")
_INFLUENCE_MOVE = re.compile(r"influence -?\d+ → -?\d+")


def check_step(before, after, events) -> list:
    """T1 and T2 for one successful action. before / after = the game state (dicts, or canon strings) around it, events = its events.
    T1: the loss milestones named in the events add up to the change in loss_steps, and the meter moved by the net of the new
    Red and Blue milestones (unless another influence event, such as a card or the umpire, or the clamp is in the action).
    T2: a card bought in this action was not held in `before`."""
    before = json.loads(before) if isinstance(before, str) else before
    after = json.loads(after) if isinstance(after, str) else after
    bad = []
    named = {"Blue": 0, "Red": 0}
    for e in events:
        for who, counts in _MILESTONE.findall(e["text"]):
            named[who] += len(re.findall(r"\d+", counts))
    for t, who in (("blue", "Blue"), ("red", "Red")):
        moved = after["loss_steps"][t] - before["loss_steps"][t]
        if named[who] != moved:
            bad.append(f"T1 {t} loss_steps moved {moved} but the events name {named[who]} milestone(s)")
    moves = [e for e in events if _INFLUENCE_MOVE.search(e["text"])]
    if sum(named.values()) and len(moves) == 1:
        net = (after["loss_steps"]["red"] - before["loss_steps"]["red"]) - (after["loss_steps"]["blue"] - before["loss_steps"]["blue"])
        want = max(engine.INFLUENCE_MIN, min(engine.INFLUENCE_MAX, before["influence"] + net))
        if after["influence"] != want:
            bad.append(f"T1 influence {before['influence']} -> {after['influence']}, expected {want} for the milestones")
    # T3 (V0.93): no new lrs / close record names a unit that had already fired this turn
    for rec in after["attack_log"][len(before["attack_log"]):]:
        if rec["kind"] in ("lrs", "close"):
            for name in rec["by"]:
                u = before["units"].get(f"{rec['team']}:{name}")
                if u is not None and u.get("fired_turn") == before["turn"]:
                    bad.append(f"T3 {name} fired again in turn {before['turn']}")
    # T4 (V0.93): the end-of-turn supply rule. A rollover (turn + 1) happens only while neither team was out of supply when the
    # last task force ended its activation; a supply win or tie names exactly the teams that were out at that moment.
    unit_cat = cards.default_catalog().unit_cat
    if after["turn"] == before["turn"] + 1 and not after.get("winner"):
        for t in ("blue", "red"):
            if engine.team_out_of_supply(before, unit_cat, t):
                bad.append(f"T4 the turn rolled over although {t} was out of supply")
    if after.get("win_reason") == "supply" and not before.get("winner"):
        out = {t for t in ("blue", "red") if engine.team_out_of_supply(before, unit_cat, t)}
        want = "tie" if out == {"blue", "red"} else engine.other_team(next(iter(out))) if len(out) == 1 else None
        if after["winner"] != want:
            bad.append(f"T4 supply result {after['winner']!r} but the teams out of supply were {sorted(out)}")
    for uid, c in after["cards"].items():
        if uid not in before["cards"] and c.get("bought_turn") is not None:
            if cards.held_copy(before, c["owner"], c["card"]) is not None:
                bad.append(f"T2 {c['owner']} bought {c['card']} while holding a copy")
    return bad


# ---------------------------------------------------------------- privacy invariants (P1 to P8)

_FORBIDDEN_KEYS = ("card_slots", "card_weapons", "hp_bonus", "next_card", "card_seq", "uid_legacy", "next_modifier", "scheduled")


# The fixed log titles of Api.action (public, whatever the action reveals). One card, "Torpedo attack", shares its name with one of them.
# Only the exact `title` field of a log entry is exempt (see _scrub_titles): the name is NOT added to the baseline, so the same
# words anywhere else (card list, attached list, event text) still count as a leak of a hidden card.
API_TITLES = ("Long-range strike declared", "Close assault declared", "Attack declared", "Attack", "Close combat", "Long-range strike", "Buying done", "ASW attack",
              "Torpedo attack", "Resupply", "Move", "Umpire edit", "Turn order set", "Engagements done", "Initiative", "Engagement cancelled")


def baseline_names(api, cc) -> set:
    """Lowercase card names that already occur in the views of a game with no cards held (unit and weapon labels). The fixed Api
    log titles are deliberately not included: they are handled per field by _scrub_titles."""
    out = set()
    for viewer in ("red", "blue", None):
        low = json.dumps(view_as(api, viewer), ensure_ascii=False).lower()
        out |= {d["name"].lower() for d in cc.cards.values() if re.search(r"\b" + re.escape(d["name"].lower()) + r"\b", low)}
    return out


def _scrub_titles(view) -> dict:
    """A copy of the view with exactly two public fields blanked where they equal a fixed Api action name (API_TITLES): the log
    entry's `title`, and the leading "<name>: " of an "ap" event ("Torpedo attack: 1 AP spent, ..."), which Api/engine write for every
    torpedo action whatever cards are held. Nothing else is touched, so the same words in the card list, an attached list or any
    other event text still count as a leak of a hidden card."""
    out = dict(view)
    log = []
    for entry in view["log"]:
        title = entry.get("title")
        if title not in API_TITLES:
            log.append(entry)
            continue
        events = [{**e, "text": e["text"][len(title) + 2:]} if e.get("kind") == "ap" and e["text"].startswith(f"{title}: ") else e
                  for e in entry["events"]]
        log.append({**entry, "title": "", "events": events})
    out["log"] = log
    return out


def check_privacy(g, view, viewer, cc, baseline) -> list:
    """P1 to P8 for one viewer's view. viewer None = nobody at the screen: both teams count as 'other'."""
    bad = []
    others = {"blue", "red"} - {viewer}
    text = json.dumps(view, ensure_ascii=False)
    low = json.dumps(_scrub_titles(view), ensure_ascii=False).lower()   # P3 searches this one: exact fixed log titles blanked
    # P1: the other team's command points
    for t in others:
        if view["command_points"][t] is not None:
            bad.append(f"P1 command points of {t} are visible")
    # P2: uids of unrevealed cards of the other team
    for c in g["cards"].values():
        if c["owner"] in others and not c["revealed"]:
            if f'"{c["uid"]}"' in text or f'"{c["uid"]}.' in text:
                bad.append(f"P2 hidden card uid {c['uid']} appears in the view")
    # P3: names of cards held only unrevealed by the other team
    # V0.92: first delete every name the viewer may see (its own cards, and revealed ones of any id), longest first, so equal or
    # overlapping names ("Combat air patrols" on both teams, "HALO" inside "MARSOC HALO") are no false hits. Hidden names are searched after that.
    seen = {cc.cards[c["card"]]["name"].lower() for c in g["cards"].values() if c["owner"] == viewer or c["revealed"]}
    if viewer:  # V0.93: a card the viewer bought and then took out of the cart is gone from g["cards"], but its own private
        # buy/unbuy events still name it; a same-named hidden card of the other team (e.g. "Offensive cyber") is no leak there
        valid = {d["name"].lower() for d in cc.cards.values()}
        for m in re.finditer(rf"\b{viewer} (?:bought (.+?) for \d+ cp|removed (.+?) from the cart)", low):
            n = m.group(1) or m.group(2)
            if n in valid:
                seen.add(n)
    seen_names = sorted(seen, key=len, reverse=True)
    low_p3 = low
    for n in seen_names:
        low_p3 = low_p3.replace(n, " ")
    by_id = {}
    for c in g["cards"].values():
        by_id.setdefault(c["card"], []).append(c)
    for cid, held in by_id.items():
        if not all(c["owner"] in others and not c["revealed"] for c in held):
            continue                                             # a copy is visible to the viewer (its own, or revealed)
        name = cc.cards[cid]["name"].lower()
        if name in baseline:
            continue
        if name in low_p3 and re.search(r"\b" + re.escape(name) + r"\b", low_p3):       # the cheap substring test first, then the word-boundary rule
            bad.append(f"P3 hidden card name '{name}' appears in the view")
    # P9 (V0.92): no modifier row carries an "id" for a player: gaps in the ids would reveal hidden attach-bonus modifiers
    for m in view["modifiers"]:
        if "id" in m:
            bad.append(f"P9 modifier row has an id: {m}")
    # P4: private events of the other team
    public_texts = {e["text"] for entry in g["log"] for e in entry["events"] if "team" not in e}
    for entry in g["log"]:
        for e in entry["events"]:
            if e.get("team") in others and e["text"] != e.get("public") and e["text"] not in public_texts:
                if json.dumps(e["text"], ensure_ascii=False)[1:-1] in text:
                    bad.append(f"P4 private event text appears in the view: {e['text']!r}")
    # P5: bookkeeping keys never leave the engine
    for k in _FORBIDDEN_KEYS:
        if k in view:
            bad.append(f"P5 top-level key {k}")
        for uid, u in view["units"].items():
            if k in u:
                bad.append(f"P5 unit {uid} has key {k}")
    for entry in view["log"]:
        for e in entry["events"]:
            if "team" in e or "public" in e:
                bad.append(f"P5 raw event fields in the log: {e}")
    for c in view["cards"]:
        if "interceptor" in c and c["owner"] != viewer:
            bad.append(f"P5 interceptor shown on {c['uid']} to {viewer}")
    # P6: the other team's units
    for uid, u in view["units"].items():
        if u["team"] not in others:
            continue
        if u["supply"] is not None:
            bad.append(f"P6 {uid} supply is visible")
        if any("left" in w for w in u["weapons"]):
            bad.append(f"P6 {uid} weapon has a 'left' key")
        rev = [c for c in g["cards"].values() if c["host"] == uid and c["status"] not in DEAD and c["revealed"]]
        top = _type_hp(g, uid) + sum(cards._hp_bonus(cc.cards[c["card"]]) for c in rev)
        if u["max_hp"] != top:
            bad.append(f"P6 {uid} max_hp {u['max_hp']} != {top}")
        if {a["uid"] for a in u["attached"]} != {c["uid"] for c in rev}:
            bad.append(f"P6 {uid} attached lists {[a['uid'] for a in u['attached']]}")
        for item in list(u["weapons"]) + list(u["supplies"]):
            if "card" in item and not g["cards"][item["card"]]["revealed"]:
                bad.append(f"P6 {uid} {item.get('key')} names unrevealed card {item['card']}")
    # P7: modifiers
    for m in view["modifiers"]:
        src = g["cards"].get(m["source"])
        if src is None or not (src["owner"] == viewer or src["revealed"]):
            bad.append(f"P7 modifier {m['id']} of a hidden card is visible")
        elif m.get("against_cards") and src["owner"] != viewer:
            if any(not g["cards"][u]["revealed"] for u in m["against_cards"]):
                bad.append(f"P7 modifier {m['id']} against_cards lists a hidden card")
    # P10 (V0.93): a tracker view holds only the viewer's own team (nobody: nothing)
    if set(view["tracker"]) - ({viewer} if viewer else set()) or set(view["tracker_items"]) - ({viewer} if viewer else set()):
        bad.append(f"P10 tracker view of {viewer} has teams {sorted(view['tracker'])} / {sorted(view['tracker_items'])}")
    for team, items in view["tracker"].items():
        for item in items:
            if g["trackers"][team].get(item) is None or engine._tracker_owner(g, item) not in (team, None):
                bad.append(f"P10 tracker item {item} is not {team}'s")
    # P11 (V0.93): the shop lists no unaffordable unheld card, and shop_hidden counts exactly those
    if "shop" in view:
        team, cp = g["buy_team"], g["command_points"][g["buy_team"]]
        mine = [d for d in cc.cards.values() if d["team"] == team]
        for cid, where in view["shop"].items():
            if where is None and cc.cards[cid]["cost"] > cp:
                bad.append(f"P11 shop lists {cid} costing {cc.cards[cid]['cost']} with {cp} CP")
        want = sum(1 for d in mine if cards.held_copy(g, team, d["id"]) is None and d["cost"] > cp)
        if view.get("shop_hidden") != want:
            bad.append(f"P11 shop_hidden {view.get('shop_hidden')!r} != {want}")
    elif "shop_hidden" in view:
        bad.append("P11 shop_hidden without a shop")
    # P12 (V0.93): the owner-only card keys never appear on a card the viewer does not own
    for c in view["cards"]:
        if c["owner"] != viewer:
            for k in ("options_off", "defended_turn", "bought_turn", "legacy_attach", "intercept_rolls_left"):
                if k in c:
                    bad.append(f"P12 card {c['uid']} shows {k} to {viewer}")
    # P8: the waiting engagement
    p, raw_p = view["pending"], g["pending"]
    if raw_p is not None and p is not None:
        head = {"kind", "attacker", "defender"}
        if raw_p["kind"] == "card_select":
            if viewer != raw_p["defender"] and set(p) != head:
                bad.append(f"P8 card_select view for {viewer} has keys {sorted(p)}")
        else:
            if viewer is None and set(p) != head:
                bad.append(f"P8 pending view for nobody has keys {sorted(p)}")
            if viewer == raw_p["defender"] and any(k in p for k in ("attacks", "attackers", "assaults", "payload")):
                bad.append(f"P8 defender sees keys {sorted(p)}")
    return bad


def _type_hp(g, uid):
    """The base HP of a unit's type (the unit catalog is the same for every test)."""
    from tests.test_engine import CAT
    return CAT.types[g["units"][uid]["type"]]["hp"]


def assert_private(api, baseline, where=""):
    """P1 to P8 for Red, Blue and nobody at the screen; skipped once the game is over (the view is then "all")."""
    g = api._game
    if g.get("winner"):
        return
    bad = []
    for viewer in ("red", "blue", None):
        bad += [f"[{viewer}] {b}" for b in check_privacy(g, view_as(api, viewer), viewer, api._cc, baseline)]
    assert not bad, f"{where} | " + "; ".join(bad)


# ---------------------------------------------------------------- refusal helpers

def refused_cleanly(before_canon, g, where=""):
    """After a refused engine call the state must be exactly what it was."""
    assert canon(g) == before_canon, f"{where} | a refusal changed the state"


def api_refusal_clean(api, before, where=""):
    """before = (canon(game), len(undo), viewer, saves): all four must be unchanged after a refused Api action."""
    now = (canon(api._game), len(api._undo), api._viewer, api._store.saves)
    names = ("state", "undo stack", "viewer", "save count")
    changed = [n for n, a, b in zip(names, before, now) if a != b]
    assert not changed, f"{where} | a refusal changed: {', '.join(changed)}"


def api_before(api):
    """The tuple api_refusal_clean compares against."""
    return canon(api._game), len(api._undo), api._viewer, api._store.saves
