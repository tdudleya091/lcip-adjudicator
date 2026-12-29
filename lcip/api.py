"""The methods JavaScript can call. Same object serves pywebview's bridge and the browser fallback.

Every public method returns {"ok": True, "data": ...} or {"ok": False, "error": message},
so rule violations show up as messages in the UI instead of crashing it.
"""
import copy
import functools
import traceback
from datetime import datetime

from . import cards, engine
from .cards import CardCatalog
from .catalog import Catalog
from .engine import RuleError
from .storage import Storage

UNDO_DEPTH = 30
LOG_LIMIT = 500
# Player actions that belong to the acting team and so need that team at the screen
TEAM_ACTIONS = ("asw", "torpedo", "resupply", "move", "end_engagements", "end_turn", "initiative")
# While buying, only these are open to the team that is buying; everything else is refused by the engine
BUY_KINDS = ("buy_card", "end_buy", "attach_card", "unbuy_card")
# Raw game-state keys that never go to the page as they are: each has a redacted counterpart or is bookkeeping
PRIVATE_KEYS = ("log", "pending", "cards", "modifiers", "next_card", "card_seq", "uid_legacy", "next_modifier", "scheduled",
                "command_points", "deaths", "attack_log", "card_uses", "trackers")  # uid_legacy: set by migrate, it would show a game began before V0.92 and how many cards it held


def _endpoint(fn):
    @functools.wraps(fn)
    def wrapper(self, *args):
        try:
            return {"ok": True, "data": fn(self, *args)}
        except (RuleError, ValueError, KeyError) as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:  # unexpected: keep the app alive, print for debugging
            traceback.print_exc()
            return {"ok": False, "error": f"Internal error: {e}"}
    return wrapper


class Api:
    def __init__(self, catalog: Catalog | None = None, storage: Storage | None = None, card_catalog: CardCatalog | None = None):
        self._cat = catalog or Catalog()
        self._cc = card_catalog or CardCatalog(unit_cat=self._cat)  # the cards, validated against the unit catalog
        self._store = storage or Storage()
        self._game = None
        self._undo = []
        self._umpire = False  # umpire mode unlocks direct edits of any game value; resets on restart
        self._viewer = None   # "blue" / "red" once that team confirmed a handoff; None = nobody (hides all supply)

    # ------------------------------------------------------------ umpire mode

    @_endpoint
    def umpire_status(self):
        return {"unlocked": self._umpire, "pin_set": self._store.umpire_pin_set()}

    @_endpoint
    def umpire_unlock(self, pin):
        """The first unlock sets the PIN; later unlocks must match it."""
        pin = str(pin or "")
        if not self._store.umpire_pin_set():
            if len(pin) < 4:
                raise RuleError("Choose an umpire PIN of at least 4 characters")
            self._store.set_umpire_pin(pin)
        elif not self._store.check_umpire_pin(pin):
            raise RuleError("Wrong umpire PIN")
        self._umpire = True
        return {"unlocked": True, "pin_set": True}

    @_endpoint
    def umpire_lock(self):
        self._umpire = False
        return {"unlocked": False, "pin_set": self._store.umpire_pin_set()}

    # ------------------------------------------------------------ catalog & scenarios

    @_endpoint
    def catalog(self):
        return self._cat.to_json()

    @_endpoint
    def card_catalog(self):
        """Every card definition with the form description the UI draws (rules data only, no game state)."""
        return self._cc.to_json()

    @_endpoint
    def list_scenarios(self):
        return self._store.list_scenarios()

    @_endpoint
    def save_scenario(self, sc, original_name=None):
        self._store.save_scenario(self._validate_scenario(sc), original_name)
        return self._store.list_scenarios()

    @_endpoint
    def delete_scenario(self, name):
        self._store.delete_scenario(name)
        return self._store.list_scenarios()

    def _validate_scenario(self, sc):
        name = str(sc.get("name", "")).strip()
        if not name:
            raise ValueError("Give the situation a name")
        ini = sc.get("initiative", {})
        try:
            ini = {k: int(ini.get(k, d)) for k, d in (("start", 0), ("blue_wins_at", 10), ("red_wins_at", -10))}
        except (TypeError, ValueError):
            raise ValueError("Initiative values must be whole numbers") from None
        if not ini["red_wins_at"] < ini["start"] < ini["blue_wins_at"]:
            raise ValueError("Initiative start must sit between the Red and Blue win values")
        tfs, seen = [], {}
        for tf in sc.get("task_forces", []):
            tf_name = str(tf.get("name", "")).strip()
            if not tf_name:
                raise ValueError("Every task force needs a name")
            if tf.get("team") not in ("blue", "red"):
                raise ValueError(f"{tf_name}: team must be blue or red")
            for uid in tf.get("units", []):
                info = self._cat.units.get(uid)
                if info is None:
                    raise ValueError(f"Unknown unit {uid}")
                if info["team"] != tf["team"]:
                    raise ValueError(f"{info['name']} is not a {tf['team']} unit")
                if uid in seen:
                    raise ValueError(f"{info['name']} is in both {seen[uid]} and {tf_name}")
                seen[uid] = tf_name
            entry = {"name": tf_name, "team": tf["team"], "units": list(tf.get("units", []))}
            if tf.get("requires_landing"):
                entry["requires_landing"] = True
            tfs.append(entry)
        if len(tfs) < 2:
            raise ValueError("A situation needs at least two task forces")
        if len({tf["name"] for tf in tfs}) != len(tfs):
            raise ValueError("Task force names must be unique")
        cp, ap = self._validate_cp_ap(sc)
        return {"name": name, "map": str(sc.get("map", "")).strip(), "preset": bool(sc.get("preset")),
                "initiative": ini, "command_points": cp, "action_points": ap, "task_forces": tfs}

    @staticmethod
    def _validate_cp_ap(sc):
        """Check and normalise the command point and action point settings; missing keys get defaults."""
        def whole(value, what, minimum=0):  # a whole number at or above the minimum, else a clear error
            try:
                n = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"{what} must be a whole number") from None
            if n < minimum:
                raise ValueError(f"{what} must be at least {minimum}")
            return n

        cp = sc.get("command_points") or {}
        start = cp.get("start") or {}
        cp_out = {"start": {t: whole(start.get(t, 0), f"{t.title()} starting command points") for t in ("blue", "red")}}
        grants, turns = [], set()
        for g in cp.get("grants") or []:
            turn = whole(g.get("turn"), "Command point grant turn", 2)  # turn 1 can't have a grant
            if turn in turns:
                raise ValueError(f"Two command point grants on turn {turn}")
            turns.add(turn)
            grants.append({"turn": turn, **{t: whole(g.get(t, 0), f"Turn {turn} {t.title()} command point grant") for t in ("blue", "red")}})
        cp_out["grants"] = sorted(grants, key=lambda g: g["turn"])

        ap = sc.get("action_points") or {}
        mode = ap.get("mode", "off")
        if mode not in ("off", "per_tf", "team"):
            raise ValueError("Action point mode must be off, per_tf or team")
        per_turn = whole(ap.get("per_turn", 0), "Action points per turn", 0 if mode == "off" else 1)
        optional = ap.get("optional", False)
        if not isinstance(optional, bool):
            raise ValueError("Action points 'optional' must be true or false")
        return cp_out, {"mode": mode, "per_turn": per_turn, "optional": optional}

    # ------------------------------------------------------------ games

    @_endpoint
    def list_games(self):
        return self._store.list_games()

    @_endpoint
    def new_game(self, scenario_name, options=None):
        """options = {"action_points": bool}: only matters when the situation's AP are optional."""
        sc = self._store.get_scenario(scenario_name)
        optional = bool((sc.get("action_points") or {}).get("optional"))
        use_ap = bool((options or {}).get("action_points")) if optional else True  # optional AP are opt-in
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self._game = engine.new_game(self._cat, sc, f"{stamp}-{sc['name']}", use_ap=use_ap, cc=self._cc)
        self._undo = []
        self._viewer = None
        mode = self._game["ap_rules"]["mode"]
        ap_text = "Action points are off" if mode == "off" else f"Action points are on ({mode}, {self._game['ap_rules']['per_turn']} per turn)"
        first = (engine.ev("info", f"Turn 1: {self._game['buy_team'].title()} is buying cards") if self._game["phase"] == "buy"
                 else engine.ev("info", "Players choose the turn order for turn 1"))
        self._log("Game started", [first, engine.ev("info", ap_text)])
        self._save()
        return self._view()

    @_endpoint
    def load_game(self, game_id):
        self._game = engine.migrate(self._store.load_game(game_id))  # older saves get the new fields
        self._undo = []
        self._viewer = None  # a reload always starts behind the handoff screen
        return self._view()

    @_endpoint
    def delete_game(self, game_id):
        self._store.delete_game(game_id)
        if self._game and self._game["id"] == game_id:
            self._game = None
        return self._store.list_games()

    @_endpoint
    def game(self):
        return self._view()

    @_endpoint
    def undo(self):
        if not self._undo:
            raise RuleError("Nothing to undo")
        pend = self._game.get("pending")
        if pend and pend["kind"] == "card_select" and not self._umpire:
            raise RuleError("Select the units (or none) to finish the card first")
        if pend and not self._umpire:  # a player undoing here could peek at, or dodge, the defender's choice
            raise RuleError(f"An engagement is waiting for {pend['defender'].title()}. Use Cancel instead")
        self._check_undo_viewer()  # only the team that acted last (or the umpire) may take it back
        trackers = self._game.get("trackers")  # positions typed in are not game actions: an undo keeps them
        self._game = self._undo.pop()[0]
        if trackers is not None:
            for team, items in trackers.items():  # drop history of items the restored state no longer has: card uids are reused after an undo
                for item in [k for k in items if engine._tracker_label(self._game, self._cc, k) is None]:
                    del items[item]
            self._game["trackers"] = trackers
        self._viewer = None  # the restored state may belong to the other team
        self._save()
        return self._view()

    @_endpoint
    def handoff(self, team=None):
        """The screen changes hands (not a game action: no undo, log or save). Also locks umpire mode,
        so the umpire's view of hidden values can't stay open for a player."""
        if team not in ("blue", "red", None):
            raise RuleError("Team must be blue or red")
        self._viewer = team
        self._umpire = False
        return self._view()

    @_endpoint
    def action(self, kind, p):
        """Run one game action. Snapshot first so Undo can restore it; nothing changes on a rule error."""
        g = self._require_game()
        if g.get("winner") and kind not in ("umpire", "cancel_pending"):
            raise RuleError("The game is over: it is a tie" if g["winner"] == "tie" else f"The game is over: {g['winner'].title()} won")
        if kind in ("track", "track_undo"):  # not a game action: no snapshot, no undo entry, no log; the state is saved
            return self._track(g, kind, p)
        self._check_viewer(g, kind, p)  # before the snapshot, so a refusal leaves no trace
        screen_before = self._screen_team(g)
        pend_kind = (g.get("pending") or {}).get("kind")  # what commit_defense is about to resolve
        view = self._perspective()
        cc = self._cc
        snapshot = copy.deepcopy(g)
        when = (snapshot["turn"], snapshot["task_forces"][snapshot["active_tf"]]["name"])  # log under who acted
        cat = self._cat
        try:
            if kind == "declare_attack":
                title, events = "Attack declared", engine.declare_attack(g, cat, p.get("attacks", []), p.get("assaults", []))
            elif kind == "declare_lrs":
                title, events = "Long-range strike declared", engine.declare_lrs(g, cat, p.get("attacks", []))
            elif kind == "declare_close":
                title, events = "Close assault declared", engine.declare_close(g, cat, p.get("attackers", []), p.get("target"))
            elif kind == "commit_defense" and pend_kind == "card":  # a card's own defender step
                title, events = f"Card: {cards.pending_card_incoming(g, cc)['card_name']}", cards.commit_card(g, cat, cc, p)
            elif kind == "commit_defense":  # logged as the strike / assault it resolves
                title = {"close": "Close combat", "attack": "Attack"}.get(pend_kind, "Long-range strike")
                events = engine.commit_defense(g, cat, p)
            elif kind == "buy_card":  # the umpire names the team; a player buys for the team at the screen
                title, events = "Card bought", cards.buy_card(g, cc, p.get("team") if view == "all" else view, p.get("card"))
            elif kind == "unbuy_card":  # the same team rule as buy_card
                title, events = "Card removed from cart", cards.unbuy_card(g, cat, cc, p.get("team") if view == "all" else view, p.get("card"))
            elif kind == "end_buy":
                title, events = "Buying done", engine.end_buy(g, cc)
            elif kind == "attach_card":
                title, events = "Card attached", cards.attach_card(g, cat, cc, p.get("card"), p.get("unit"))
            elif kind == "use_card":  # the card is revealed by the use, so its name may head the log entry
                title, events = f"Card: {cards.card_view(g, cc, cards.get_card(g, p.get('card')))['name']}", cards.use_card(g, cat, cc, p.get("card"), p)
            elif kind == "card_select":  # the owner picks the units after the roll (zero is fine)
                name = cards.pending_select_view(g, cc)["card_name"] if pend_kind == "card_select" else "card"
                title, events = f"Card: {name}", cards.commit_select(g, cat, cc, p.get("units") or [])
            elif kind == "cancel_pending":
                title, events = "Engagement cancelled", engine.cancel_pending(g, cc)
            elif kind == "asw":
                title, events = "ASW attack", engine.asw_attack(g, cat, p.get("hunter"), p.get("sub"))
            elif kind == "torpedo":
                title, events = "Torpedo attack", engine.torpedo_attack(g, cat, p.get("sub"), p.get("target"), p.get("distance"))
            elif kind == "resupply":
                title, events = "Resupply", engine.resupply(g, cat, p.get("from"), p.get("to"), p.get("slot"), p.get("amount"))
            elif kind == "move":
                title, events = "Move", engine.move_unit(g, cat, p.get("unit"))
            elif kind == "umpire":
                if not self._umpire:
                    raise RuleError("Only the umpire can do that. Unlock umpire mode first.")
                title, events = "Umpire edit", engine.umpire_edit(g, cat, p, cc)
            elif kind == "round_order":
                title, events = "Turn order set", engine.set_round_order(g, p.get("order"))
            elif kind == "end_engagements":
                title, events = "Engagements done", engine.end_engagements(g)
            elif kind == "initiative":
                title, events = "Initiative", engine.adjust_initiative(g, p.get("delta", 0))
            elif kind == "end_turn":
                tf = g["task_forces"][g["active_tf"]]["name"]
                title, events = f"{tf} ends its activation", engine.end_turn(g, cc)
            else:
                raise RuleError(f"Unknown action {kind}")
            # the card sweep, the death records, loss milestones and annihilation (after_action); over_before = the game was already won
            events = events + engine.after_action(g, cc, events, over_before=bool(snapshot.get("winner")), cause=title)
        except Exception:
            self._game = snapshot  # roll back any partial change
            raise
        if kind not in ("commit_defense", "card_select"):  # no snapshot here: one Undo goes back to before the declaration
            self._undo.append((snapshot, view))  # remember who took it: a reaction card is played out of turn
            del self._undo[:-UNDO_DEPTH]
        self._log(title, events, when)
        if self._screen_team(self._game) != screen_before:  # the screen changes hands: hide everything again
            self._viewer = None
        self._save()
        return {"events": self._redact_events(events, self._perspective()), "game": self._view()}

    def _track(self, g, kind, p):
        """Enter or take back a tracker position for the viewer's team (the umpire names the team). Allowed in any phase."""
        p = p or {}
        view = self._perspective()
        if view == "all":
            team = p.get("team")
            if team not in ("blue", "red"):
                raise RuleError("Choose a team for the tracker")
        elif view is None:
            raise RuleError("Hand the screen to a team first")
        else:
            team = view
        if kind == "track":
            engine.track_position(g, self._cat, self._cc, team, p.get("item"), p.get("pos"))
        else:
            engine.track_undo(g, team, p.get("item"))
        self._save()
        return {"events": [], "game": self._view()}

    # ------------------------------------------------------------ hidden information

    @staticmethod
    def _screen_team(g):
        """Whose turn it is to hold the screen: the defender of a waiting engagement, else the acting team."""
        pend = g.get("pending")
        if pend:
            return pend["defender"]
        if g.get("winner") or g.get("phase") == "order":  # nobody holds it while ordering or after a win
            return None
        if g.get("phase") == "buy":  # the team that is buying cards holds the screen
            return g.get("buy_team")
        return g["task_forces"][g["active_tf"]]["team"]

    def _perspective(self):
        """Whose eyes the view is for: "all" (umpire or game over), "blue", "red", or None (nobody)."""
        g = self._require_game()
        return "all" if self._umpire or g.get("winner") else self._viewer

    def _check_viewer(self, g, kind, p=None):
        """Refuse an action when the wrong team holds the screen (the umpire, perspective "all", may always act).
        Declarations and every other action of the acting team need that team at the screen, the defense needs
        the defender, and the defender can't cancel. Raises RuleError; changes nothing."""
        view = self._perspective()
        pend = g.get("pending")
        acting = g["task_forces"][g["active_tf"]]["team"]
        uid = (p or {}).get("card") if kind in ("attach_card", "use_card", "unbuy_card") else None
        card = g["cards"].get(uid) if uid else None
        # A card that is missing, or is another team's unrevealed one (or any card when nobody holds the screen), gets one and the same
        # refusal: otherwise "Hand the screen to X first" (made-up uid) versus "Unknown card" (real uid) would let a probe find hidden uids.
        if uid and view != "all" and (card is None or (card["owner"] != view and not card["revealed"])):
            raise RuleError(f"Unknown card: {uid}")
        if g.get("phase") == "buy":  # the buy step: only the buying team (or the umpire) may buy and attach
            if kind in ("buy_card", "end_buy", "unbuy_card") and view not in (g["buy_team"], "all"):
                raise RuleError(f"Hand the screen to {g['buy_team'].title()} first")
            if card and view not in (card["owner"], "all"):
                raise RuleError(f"Hand the screen to {card['owner'].title()} first")
            return  # anything else is refused by the engine: "Finish buying cards first"
        if card and not pend:  # a card is attached or used by its owner (the engine refuses a use that is out of turn)
            if view not in (card["owner"], "all"):
                raise RuleError(f"Hand the screen to {card['owner'].title()} first")
        elif kind in ("declare_attack", "declare_lrs", "declare_close"):
            if view not in (acting, "all"):
                raise RuleError(f"Hand the screen to {acting.title()} first")
        elif kind in ("commit_defense", "card_select") and pend:
            if view not in (pend["defender"], "all"):
                raise RuleError(f"Hand the screen to {pend['defender'].title()} first")
        elif kind == "cancel_pending" and pend and view == pend["defender"] and pend["kind"] != "card_select":  # a card selection is the owner's own: the engine refuses it
            raise RuleError("Only the attacking team or the umpire can cancel")
        elif kind in TEAM_ACTIONS and not pend and g.get("phase") != "order":
            # While an engagement waits the engine gives the clearer "is waiting for Red" refusal instead.
            # During the order phase nobody is acting yet (screen team None), so these are open to anyone.
            if view not in (acting, "all"):
                raise RuleError(f"Hand the screen to {acting.title()} first")
        # round_order is deliberately unguarded: the order phase has no screen team, so any perspective may set it.

    def _check_undo_viewer(self):
        """Undo reverts the previous action, so only the team that took it (or the umpire) may press it.
        Also refuses a player a snapshot that still holds a waiting engagement: after a result that would let
        the defender redo a choice (the engagement is only reachable that way when the umpire edited mid-pending)."""
        if self._umpire or self._game.get("winner"):
            return
        snap, taken_by = self._undo[-1]
        if snap.get("pending"):
            raise RuleError("That step is from before the engagement resolved. Ask the umpire to undo it")
        if snap.get("phase") == "order":  # nobody held the screen when the order was set
            return
        if taken_by in ("blue", "red"):  # the team at the screen when it was taken (e.g. Blue's reaction on Red's turn)
            actor = taken_by
        else:
            actor = snap["buy_team"] if snap.get("phase") == "buy" else snap["task_forces"][snap["active_tf"]]["team"]
        if self._perspective() != actor:
            raise RuleError(f"Hand the screen to {actor.title()} first")

    @staticmethod
    def _redact_events(events, view):
        """Events with a team are private to it: others get the public text, or nothing if there is none."""
        out = []
        for e in events:
            if "team" not in e:
                out.append(e)
            elif view in ("all", e["team"]):
                out.append({"kind": e["kind"], "text": e["text"]})
            elif e.get("public"):
                out.append({"kind": e["kind"], "text": e["public"]})
        return out

    @staticmethod
    def _redact_unit(vu, view):
        """Hide a unit's supply from anyone but its own team (or the umpire). HP and ratings stay public."""
        vu["hidden"] = view != "all" and view != vu["team"]
        if vu["hidden"]:
            vu["supply"] = None
            vu["supplies"] = [{k: v for k, v in s.items() if k != "value"} for s in vu["supplies"]]
            vu["weapons"] = [{k: v for k, v in w.items() if k != "left"} for w in vu["weapons"]]  # no key: null would mean ∞
            vu["messages"] = ["UNIT DEAD"] if not vu["alive"] else ["Supply hidden"]
        return vu

    def _redact_pending(self, g, view):
        """The waiting engagement as this viewer may see it. The raw state["pending"] never goes to the page."""
        pend = g.get("pending")
        if not pend:
            return None
        head = {"kind": pend["kind"], "attacker": pend["attacker"], "defender": pend["defender"]}
        if pend["kind"] == "card_select":  # the owner and the umpire see the card and the rule; anyone else only the head
            if view in ("all", pend["defender"]):
                return {**head, **engine.pending_incoming(g, self._cc)}
            return head
        incoming = engine.pending_incoming(g, self._cc)
        extra = {}
        if pend["kind"] == "card":  # the defender is told the card's name, its detection profile and any BMD penalty
            extra = {k: incoming[k] for k in ("card_name", "detection", "bmd_penalty", "ballistic", "tags")}
            incoming = incoming["targets"]
        if view in ("all", pend["attacker"]):  # the full declaration
            return {**copy.deepcopy(pend), **extra, "incoming": incoming}
        if view == pend["defender"]:  # only the totals: no shooters, weapons, per-unit shots or chosen units
            return {**head, **extra, "incoming": incoming}
        return head  # nobody at the screen

    # ------------------------------------------------------------ helpers

    def _require_game(self):
        if self._game is None:
            raise RuleError("No game loaded")
        return self._game

    def _log(self, title, events, when=None):
        g = self._game
        turn, tf = when or (g["turn"], g["task_forces"][g["active_tf"]]["name"])
        g["log"].append({"turn": turn, "tf": tf, "title": title, "events": events})
        del g["log"][:-LOG_LIMIT]

    def _save(self):
        self._game["saved"] = datetime.now().isoformat(timespec="seconds")
        self._store.save_game(self._game)

    def _unit_view(self, g, u, view):
        """One unit as the page gets it. The owner (and the umpire) see every attached card, slot and weapon. The
        other team sees only revealed cards: HP is capped at the maximum the revealed cards allow, and ratings
        leave out the modifiers of unrevealed cards. The raw card_slots / card_weapons / hp_bonus never pass through."""
        cat, cc = self._cat, self._cc
        t = cat.types[u["type"]]
        tf = engine.task_force_of(g, u["id"])
        own = view in ("all", u["team"])
        shown = [c for c in cards.attached_cards(g, u["id"]) if own or c["revealed"]]
        top = engine.max_hp(cat, u) if own else t["hp"] + sum(cards._hp_bonus(cc.cards[c["card"]]) for c in shown)
        card_ok = lambda uid: own or g["cards"][uid]["revealed"]  # may this viewer see the card behind a slot or weapon?
        supplies = [{"key": s["key"], "label": s["label"], "value": u["supply"][s["key"]], "cap": s["start"]} for s in t["supplies"]]
        supplies += [{"key": s["key"], "label": s["label"], "value": u["supply"][s["key"]], "cap": s["start"], "card": s["card"]}
                     for s in u.get("card_slots", []) if card_ok(s["card"])]
        weapons = [{**w, "roll": engine.roll_parts(g, u, w, public=not own)[0], "base_roll": w["roll"], "left": engine.supply_left(u, w)}
                   for w in engine.unit_weapons(cat, u) if not w.get("card") or card_ok(w["card"])]
        raw = {k: v for k, v in u.items() if k not in ("card_slots", "card_weapons", "hp_bonus")}
        return self._redact_unit({
            **raw,
            "hp": u["hp"] if own else min(u["hp"], top),
            "type_label": t["label"], "category": t["category"], "asw": t["asw"], "detect": t["detect"],
            "fired_this_turn": u.get("fired_turn") == g["turn"], "defended_this_turn": u.get("defended_turn") == g["turn"],
            "max_hp": top, "alive": engine.is_alive(u), "in_play": tf is None or engine.tf_in_play(tf),
            "supplies": supplies, "weapons": weapons, "messages": engine.supply_report(cat, u, g),
            "attached": [{"uid": c["uid"], "card": c["card"], "name": cc.cards[c["card"]]["name"], "status": c["status"],
                          "revealed": c["revealed"], "nullified_until": c["nullified_until"]} for c in shown],
        }, view)

    def _view(self):
        """Game state plus everything the UI needs to draw each unit without knowing the rules."""
        g = self._require_game()
        view = self._perspective()
        units = {uid: self._unit_view(g, u, view) for uid, u in g["units"].items()}
        cp = g["command_points"]
        if view != "all":  # a drop in the other team's CP would give its card purchases away
            cp = {t: cp[t] if view == t else None for t in ("blue", "red")}
        log = []
        for entry in g["log"]:
            events = self._redact_events(entry["events"], view)
            if entry["events"] and not events:  # nothing public: even the title (e.g. "Card bought") would give it away
                continue
            log.append({**entry, "events": events})
        payer = engine.ap_payer(g)
        extra = {}
        if g.get("phase") == "buy" and g.get("buy_team") and view in (g["buy_team"], "all"):  # the shop: why a card can't be bought
            team = g["buy_team"]
            have = g["command_points"][team]
            shop, hidden = {}, 0
            for d in self._cc.cards.values():  # held cards (with where) and the cards the team can afford; the rest are only counted
                if d["team"] != team:
                    continue
                c = cards.held_copy(g, team, d["id"])
                if c is not None:
                    shop[d["id"]] = cards.held_where(g, c)
                elif d["cost"] <= have:
                    shop[d["id"]] = None
                else:
                    hidden += 1
            extra["shop"], extra["shop_hidden"] = shop, hidden
        if g.get("winner"):  # the perspective is "all" now: the end screen may show everything
            extra["summary"] = engine.game_summary(g, self._cc)
        teams_seen = ("blue", "red") if view == "all" else (view,) if view in ("blue", "red") else ()  # a tracker belongs to its team
        extra["tracker"] = {t: copy.deepcopy(g["trackers"][t]) for t in teams_seen}
        extra["tracker_items"] = {t: engine.tracker_items(g, self._cat, self._cc, t) for t in teams_seen}
        extra["losses"] = {t: sum(1 for u in g["units"].values() if u["team"] == t and not engine.is_alive(u)) for t in ("blue", "red")}
        return {**extra, **{k: v for k, v in g.items() if k not in PRIVATE_KEYS}, "units": units, "command_points": cp,
                "cards": cards.public_cards(g, self._cc, view), "modifiers": cards.public_modifiers(g, view),
                "viewer": view, "screen_team": self._screen_team(g), "pending": self._redact_pending(g, view),
                "ap_left": engine.ap_left(g), "ap_payer": payer[2] if payer else None,
                "network_penalty": {t: engine.network_penalty(g["network"][t]) for t in ("blue", "red")},
                "task_forces": [{**tf, "in_play": engine.tf_in_play(tf), "playable": engine.playable(g, tf)}
                                for tf in g["task_forces"]],
                "log": log[-100:], "can_undo": bool(self._undo), "umpire": self._umpire}
