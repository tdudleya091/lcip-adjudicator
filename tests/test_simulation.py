"""Stage 5, part C: seeded random games through Api (the path the UI uses) on all 6 preset situations.

After every action the state invariants S1-S15 and the privacy invariants P1-P8 (for Red, Blue and nobody) hold, every undo
restores the exact previous state, and every refusal leaves no trace (state, undo stack, viewer, save count).
Replay a failure with:  LCIP_SIM_SEED=<seed> .venv/bin/python -m pytest tests/test_simulation.py -k replay -s
"""
import json
import os
import random
import traceback
from collections import Counter

import pytest

from lcip import cards, engine
from lcip.api import UNDO_DEPTH, Api
from lcip.engine import RuleError
from tests.invariants import (MemoryStorage, api_before, api_refusal_clean, assert_private, baseline_names, canon, canon_no_trackers,
                              check_progress, check_state, check_step, raw, view_as)
from tests.test_card_pairs import Run, eligible
from tests.test_cards import CAT, CC

BASE = int(os.environ.get("LCIP_SEED", "20261124"))
FULL = bool(os.environ.get("LCIP_FULL"))
GAMES = int(os.environ.get("LCIP_SIM_GAMES", 5000 if FULL else 300))
MAX_ACTIONS = 400 if FULL else 40
MAX_TURN = 6 if FULL else 3
SITUATIONS = [f"Situation {i}" for i in range(1, 7)]
DEAD = ("destroyed", "discarded")
_BASELINES = {}                                     # situation name -> card names that already occur in a cards-free view


class Chooser(Run):
    """The payload builders of the pair sweep, on a game that has several task forces: the acting one plays."""

    def __init__(self, api, gen):
        self.api, self.gen = api, gen

    @property
    def g(self):
        """The Api swaps its state object on a refusal or an undo, so always read the live one."""
        return self.api._game

    def acting_tf(self, team):
        tf = self.g["task_forces"][self.g["active_tf"]]
        return tf if tf["team"] == team else next(t for t in self.g["task_forces"] if t["team"] == team)


class GameFailure(AssertionError):
    """An invariant broke in a simulated game."""


class Game:
    """One seeded game: a setup, then random legal-looking actions through the Api until a stop condition."""

    def __init__(self, seed, verbose=False):
        self.seed = seed
        self.i = seed - BASE
        self.name = SITUATIONS[self.i % 6]
        self.gen = random.Random(seed)
        self.dice = random.Random(seed ^ 0x5EED)
        self.verbose = verbose
        self.api = Api(CAT, MemoryStorage(), CC)
        self.trace = []
        self.shadow = []                            # canon() of the state before each undoable action, like the Api's undo stack
        self.cover = Counter()                      # what this game did (kinds, pending kinds, cards used ...)
        self.used = set()                           # card ids used or attached successfully
        self.step_no = 0
        self.retry = None                           # ("commit_defense" | "card_select", ...) after a refused random answer
        self.acts = 0                               # actions of the current activation
        self.chooser = None

    # ------------------------------------------------------------ failures and the trace

    def lines(self, n=40):
        return "\n".join(self.trace[-n:])

    def fail(self, text):
        raise GameFailure(f"seed={self.seed} situation={self.name} step={self.step_no}: {text}\n--- last 40 trace lines ---\n{self.lines()}\n"
                          f"--- replay: LCIP_SIM_SEED={self.seed} .venv/bin/python -m pytest tests/test_simulation.py -k replay -s")

    def note(self, kind, payload, result):
        g = self.api._game
        line = (f"{self.step_no} t{g['turn']} {g['phase']} view={self.api._viewer} {kind} "
                f"{json.dumps(payload, default=str, sort_keys=True)} -> {result}")
        self.trace.append(line)
        if self.verbose:
            print(line)

    # ------------------------------------------------------------ one Api call, fully checked

    def call(self, kind, payload=None, undoable=None):
        """One Api.action (or undo) with every check. Returns (ok, result or error text)."""
        api, g = self.api, self.api._game
        before = api_before(api)
        before_nt = canon_no_trackers(g)               # the undo comparison leaves the trackers out: a game undo keeps them
        undo_before = len(api._undo)
        # who buys / plays, for the coverage keys: the buyer, the OWNER of a card that is used (a Blue reaction card on Red's activation
        # must not count as Red playing a card), else the acting team
        used = g["cards"].get((payload or {}).get("card")) if kind == "use_card" and isinstance(payload, dict) else None
        pre_team = g["buy_team"] if kind == "buy_card" else used["owner"] if used else g["task_forces"][g["active_tf"]]["team"]
        pre_turn = g["turn"]
        if undoable is None:
            undoable = kind not in ("commit_defense", "card_select", "undo", "track", "track_undo")   # trackers: no undo entry
        try:
            r = raw(api, "undo") if kind == "undo" else raw(api, "action", kind, payload)
        except RuleError as e:
            self.note(kind, payload, f"REFUSED {e}")
            try:
                api_refusal_clean(api, before, f"seed={self.seed} {kind}")
            except AssertionError as a:
                self.fail(str(a))
            return False, str(e)
        except Exception as e:                       # anything but a RuleError is a bug, not a refusal
            self.note(kind, payload, f"EXCEPTION {type(e).__name__}: {e}")
            self.fail(f"{kind}: unexpected {type(e).__name__}: {e}")
        g = api._game
        if kind == "undo":
            if not self.shadow:
                self.fail("undo succeeded but nothing was on the shadow stack")
            want = self.shadow.pop()
            if canon_no_trackers(g) != want:
                self.fail("undo did not restore the exact previous state")
        elif undoable:
            self.shadow.append(before_nt)
            del self.shadow[:-UNDO_DEPTH]
        if len(api._undo) != len(self.shadow):
            self.fail(f"undo stack has {len(api._undo)} entries, the shadow stack {len(self.shadow)}")
        bad = check_state(g, CAT, CC, canon(g)) + check_progress(g, CAT, CC)  # stage 7: the rules that hold after the hook (L1 to L5)
        if kind != "undo":
            bad += check_step(before[0], g, r["events"])                       # T1 (loss milestones) and T2 (one copy)
        if bad:
            self.fail(f"{kind}: " + "; ".join(bad))
        try:
            assert_private(api, _BASELINES[self.name], f"seed={self.seed} after {kind}")
        except AssertionError as a:
            self.fail(str(a))
        if kind != "undo":
            self.cover["loss_step"] += sum(1 for e in r["events"] if "losses reach" in e["text"])
            if g["winner"]:
                self.check_summary(r["game"])
        self.note(kind, payload, "ok")
        if self.verbose and kind != "undo":
            for e in r["events"]:
                print("      " + e["text"])
        self.cover[kind] += 1
        if kind in ("buy_card", "use_card"):
            self.cover[f"{kind}:{pre_team}"] += 1
            if kind == "buy_card" and pre_turn >= 3:
                self.cover[f"buy_card:{pre_team}:turn3+"] += 1               # each team also buys in the later buy steps (turns 3 and 5)
        return True, r

    def check_summary(self, view):
        """At a win the page gets the end-screen summary: complete, plain JSON, every probability in [0, 1]."""
        sm = view.get("summary")
        if sm is None:
            self.fail("the game is over but the view has no summary")
        sm = json.loads(json.dumps(sm))
        for key in ("banner", "reason_text", "cards", "combos", "losses", "loss_totals", "pk_by_turn", "pk_all", "attacks"):
            if key not in sm:
                self.fail(f"summary has no {key}")
        rows = [r["pk"] for r in sm["attacks"]]
        for row in [sm["pk_all"][t] for t in ("blue", "red")] + [r[t] for r in sm["pk_by_turn"] for t in ("blue", "red")]:
            rows += [row["mean_pk"]] if row["mean_pk"] is not None else []
        if any(not 0 <= pk <= 1 for pk in rows):
            self.fail(f"a probability of kill is outside [0, 1]: {rows}")
        if set(sm.get("trackers", {})) != {"blue", "red"}:
            self.fail("the summary does not reveal both teams' trackers")
        self.cover[f"win:{sm['win_reason']}"] += 1

    def handoff(self, team):
        """The UI's handoff gate: the screen goes to this team (None = nobody)."""
        raw(self.api, "handoff", team)

    # ------------------------------------------------------------ setup

    def setup(self):
        """New game, then (not Api actions) Red cards in half of the games and a rich Blue hand in a quarter."""
        api, gen = self.api, self.gen
        options = {"action_points": gen.random() < 0.5} if self.name == "Situation 5" else None
        raw(api, "new_game", self.name, options)
        g = api._game
        g["id"] = f"sim-{self.seed}"                # the generated id holds the clock: keep replays identical
        if self.name not in _BASELINES:
            _BASELINES[self.name] = baseline_names(api, CC)
        self.chooser = Chooser(api, gen)
        pools = {t: [cid for cid, d in CC.cards.items() if d["team"] == t] for t in ("blue", "red")}  # V0.92: each team draws from its own cards
        if gen.random() < 0.5:
            for _ in range(gen.randint(0, 5)):
                self.give("red", gen.choice(pools["red"]))
        if gen.random() < 0.25:
            for _ in range(gen.randint(3, 8)):
                self.give("blue", gen.choice(pools["blue"]))
        self.shadow = []

    def give(self, team, cid):
        """Umpire card_add (no CP): attached to a random legal host when the card attaches."""
        g, defn = self.api._game, CC.cards[cid]
        host = None
        if defn["attach"]:
            hosts = []
            for u in g["units"].values():
                if u["team"] == team:
                    try:
                        cards._check_attachable(g, CAT, CC, {"owner": team}, defn, u)
                    except RuleError:
                        continue
                    hosts.append(u["id"])
            if not hosts:
                return
            host = self.gen.choice(hosts)
        cards.umpire_card_edit(g, CAT, CC, {"what": "card_add", "team": team, "card": cid, "host": host})

    # ------------------------------------------------------------ choosing an action

    def acting(self):
        g = self.api._game
        tf = g["task_forces"][g["active_tf"]]
        return tf, tf["team"]

    def my_cards(self, team, pred=lambda c: True):
        return [c for c in self.api._game["cards"].values() if c["owner"] == team and c["status"] not in DEAD and pred(c)]

    def action_use_card(self, team):
        g = self.api._game
        usable = self.my_cards(team, lambda c: CC.cards[c["card"]]["uses"] is not None)
        if not usable:
            return None
        ok = [c for c in usable if c["status"] == "ready" and not engine.card_nullified(g, c)
              and (c["host"] is not None or not CC.cards[c["card"]]["attach"])]
        c = self.gen.choice(ok if ok and self.gen.random() < 0.8 else usable)
        defn = CC.cards[c["card"]]
        ch = self.chooser
        option = self.gen.choice(ch.options_for(defn, False, c["uid"]))
        payload = ch.build_payload(c["uid"], defn, team, option, None)
        payload["card"] = c["uid"]
        if self.gen.random() < 0.05 and len(payload) > 1:
            payload.pop(self.gen.choice(sorted(k for k in payload if k != "card")))
        return "use_card", payload

    def action_attach(self, team, anywhere=False):
        g = self.api._game
        hand = self.my_cards(team, lambda c: c["host"] is None and c["status"] == "ready" and CC.cards[c["card"]]["attach"])
        if not hand:
            return None
        c = self.gen.choice(hand)
        defn = CC.cards[c["card"]]
        units = [u for u in g["units"].values() if u["team"] == team and engine.is_alive(u)
                 and (anywhere or u["id"] in self.acting()[0]["units"])]
        hosts = []
        for u in units:
            try:
                cards._check_attachable(g, CAT, CC, c, defn, u)
            except RuleError:
                continue
            hosts.append(u["id"])
        return ("attach_card", {"card": c["uid"], "unit": self.gen.choice(hosts)}) if hosts else None

    def weapon_units(self, team, kind):
        """(unit, weapon) pairs of the acting task force with a weapon of this kind and supply."""
        tf = self.acting()[0]
        out = []
        for uid in tf["units"]:
            u = self.api._game["units"][uid]
            if u["team"] != team or not engine.is_alive(u):
                continue
            for w in engine.unit_weapons(CAT, u):
                if w["kind"] == kind and (w["supply"] is None or u["supply"][w["supply"]] >= 1):
                    out.append((u, w))
        return out

    def action_lrs(self, team):
        g, gen = self.api._game, self.gen
        shooters = self.weapon_units(team, "lrs")
        targets = [u["id"] for u in eligible(g, engine.other_team(team))]
        if not shooters or not targets:
            return None
        rows = []
        for u, w in gen.sample(shooters, min(len(shooters), gen.choice((1, 2)))):
            left = 3 if w["supply"] is None else u["supply"][w["supply"]]
            rows.append({"shooter": u["id"], "weapon": w["key"], "target": gen.choice(targets), "shots": gen.randint(1, min(left, 3))})
        return "declare_lrs", {"attacks": rows}

    def action_close(self, team):
        g, gen = self.api._game, self.gen
        attackers = self.weapon_units(team, "close")
        targets = [u["id"] for u in eligible(g, engine.other_team(team))]
        if not attackers or not targets:
            return None
        rows = [{"unit": u["id"], "shots": gen.randint(1, 2)} for u, _ in gen.sample(attackers, min(len(attackers), gen.choice((1, 2))))]
        return "declare_close", {"attackers": rows, "target": gen.choice(targets)}

    def action_attack(self, team):
        """A combined attack: a strike part, an assault part, or both (at random; a part may also be empty)."""
        g, gen = self.api._game, self.gen
        foe = [u["id"] for u in eligible(g, engine.other_team(team))]
        if not foe:
            return None
        rows, assaults = [], []
        if gen.random() < 0.7:
            shooters = self.weapon_units(team, "lrs")
            for u, w in gen.sample(shooters, min(len(shooters), gen.choice((1, 2)))):
                left = 3 if w["supply"] is None else u["supply"][w["supply"]]
                rows.append({"shooter": u["id"], "weapon": w["key"], "target": gen.choice(foe), "shots": gen.randint(0, min(left, 3))})
        if gen.random() < 0.7 or not rows:
            closers = self.weapon_units(team, "close")
            targets = gen.sample(foe, min(len(foe), gen.choice((1, 2))))
            for t in targets:
                if closers:
                    who = gen.sample(closers, min(len(closers), gen.choice((1, 2))))
                    assaults.append({"target": t, "attackers": [{"unit": u["id"], "shots": gen.randint(0, 2)} for u, _ in who]})
        if not rows and not assaults:
            return None
        return "declare_attack", {"attacks": rows, "assaults": assaults}

    def action_move(self, team):
        units = [uid for uid in self.acting()[0]["units"] if engine.is_alive(self.api._game["units"][uid])]
        return ("move", {"unit": self.gen.choice(units)}) if units else None

    def action_asw(self, team):
        g, gen = self.api._game, self.gen
        hunters = [uid for uid in self.acting()[0]["units"] if engine.is_alive(g["units"][uid]) and CAT.types[g["units"][uid]["type"]]["asw"]]
        subs = [u["id"] for u in eligible(g, engine.other_team(team), ["sub"])]
        return ("asw", {"hunter": gen.choice(hunters), "sub": gen.choice(subs)}) if hunters and subs else None

    def action_torpedo(self, team):
        g, gen = self.api._game, self.gen
        subs = [uid for uid in self.acting()[0]["units"] if engine.is_alive(g["units"][uid])
                and CAT.types[g["units"][uid]["type"]]["category"] == "sub"]
        ships = [u["id"] for u in eligible(g, engine.other_team(team), ["ship"])]
        return ("torpedo", {"sub": gen.choice(subs), "target": gen.choice(ships), "distance": gen.choice((1, 2))}) if subs and ships else None

    def action_resupply(self, team):
        g, gen = self.api._game, self.gen
        tf = self.acting()[0]
        srcs = [uid for uid in tf["units"] if engine.is_alive(g["units"][uid]) and CAT.types[g["units"][uid]["type"]]["category"] == "logistics"]
        if not srcs:
            return None
        src = gen.choice(srcs)
        dsts = [u for u in eligible(g, team) if u["id"] != src and u["supply"]]   # a spawned special-forces unit has no supply slot
        if not dsts:
            return None
        dst = gen.choice(dsts)
        slot = gen.choice(sorted(dst["supply"]))
        room = engine.slot_def(CAT, dst, slot)["start"] - dst["supply"][slot]
        amount = gen.randint(1, max(1, min(room, g["units"][src]["supply"]["s1"], 5)))
        return "resupply", {"from": src, "to": dst["id"], "slot": slot, "amount": amount}

    def action_reaction(self, team):
        """Hand the screen to the team that is not acting and play one of its ready reaction cards, then hand back."""
        g = self.api._game
        other = engine.other_team(team)
        hand = self.my_cards(other, lambda c: CC.cards[c["card"]]["timing"] == "reaction" and c["status"] == "ready" and c["host"] is None)
        if not hand:
            return None
        c = self.gen.choice(hand)
        defn = CC.cards[c["card"]]
        option = self.gen.choice(self.chooser.options_for(defn, False, c["uid"]))
        payload = self.chooser.build_payload(c["uid"], defn, other, option, None)
        payload["card"] = c["uid"]
        self.handoff(other)
        ok, r = self.call("use_card", payload)
        if ok:
            self.cover["reaction"] += 1
            self.used.add(c["card"])
            self.note("reaction", {"card": c["card"]}, "handing the screen back")
        return ok

    def action_wrong_viewer(self, team):
        """The wrong team holds the screen and tries a team action: it must be refused, and leave no trace."""
        move = self.action_move(team)
        if not move:
            return None
        self.handoff(engine.other_team(team))
        ok, r = self.call(*move)
        if ok:
            self.fail("an action by the wrong team at the screen was accepted")
        if not r.startswith("Hand the screen to"):    # the refusal must be the screen rule, not some unrelated reason that hides a missing check
            self.fail(f"the wrong team at the screen was refused for another reason: {r!r}")
        self.cover["wrong_viewer"] += 1
        return True

    def action_umpire_landing(self):
        g = self.api._game
        idx = [i for i, tf in enumerate(g["task_forces"]) if tf.get("requires_landing") and not tf.get("landed")]
        if self.name != "Situation 6" or g["turn"] < 2 or not idx:
            return None
        raw(self.api, "umpire_unlock", "1234")
        ok, _ = self.call("umpire", {"what": "landed", "tf": self.gen.choice(idx), "value": True})
        if ok:
            self.cover["umpire_landing"] += 1
        return ok

    # ------------------------------------------------------------ one step per state

    def maybe_track(self):
        """V0.93 trackers: now and then the team at the screen types a position (sometimes a bad one) or takes one back."""
        g, gen = self.api._game, self.gen
        if gen.random() >= 0.08:
            return
        team = g["buy_team"] if g["phase"] == "buy" else gen.choice(("blue", "red"))
        if not team:
            return
        self.handoff(team)
        items = engine.tracker_items(g, CAT, CC, team)
        if not items:
            return
        item = gen.choice(sorted(items))
        if gen.random() < 0.2 and g["trackers"][team].get(item):
            self.call("track_undo", {"item": item})
            return
        bad = gen.random() < 0.15
        pos = gen.choice(("A33", "AAA1", "", "7")) if bad else f"{gen.choice('abcdefgxyz')}{gen.randint(1, 32)}"
        ok, err = self.call("track", {"item": item, "pos": pos})
        if bad and ok:
            self.fail(f"a bad position {pos!r} was accepted")
        if bad and err != "Position must be a map square from A01 to ZZ32, like C07":
            self.fail(f"a bad position was refused with {err!r}")
        if not bad and not ok:
            self.fail(f"a good position {pos!r} was refused: {err}")

    def step(self):
        g = self.api._game
        self.step_no += 1
        self.maybe_track()
        pend = g["pending"]
        if g["phase"] == "order":
            self.handoff(None)
            return self.step_order()
        if pend:
            self.handoff(pend["defender"])
            return self.step_pending(pend)
        if g["phase"] == "buy":
            self.handoff(g["buy_team"])
            return self.step_buy()
        tf, team = self.acting()
        self.handoff(team)
        if g["phase"] == "resupply":
            return self.step_resupply(team)
        return self.step_engage(team)

    def step_buy(self):
        g, gen = self.api._game, self.gen
        team = g["buy_team"]
        kind = gen.choices(("buy", "attach", "unbuy", "end"), (40, 20, 8, 32))[0]
        if kind == "buy":
            held = [c["card"] for c in g["cards"].values() if c["owner"] == team and not cards.card_gone(g, c)]
            if held and gen.random() < 0.25:  # a card the team already holds: the one-copy rule must refuse it
                ok, err = self.call("buy_card", {"card": gen.choice(held)})
                if ok:
                    self.fail("a held card was bought a second time")
                if "already holds" not in err:
                    self.fail(f"a held card was refused for another reason: {err!r}")
                self.cover["refused:one_copy"] += 1
                return
            shop = raw(self.api, "game")["shop"]                       # V0.93: buy from the shop the buyer sees (affordable ids), now and then any id
            afford = sorted(cid for cid, where in shop.items() if where is None)
            if afford and gen.random() < 0.8:
                ok, err = self.call("buy_card", {"card": gen.choice(afford)})
                if not ok and "can't be bought: no" not in err:        # an affordable shop card may only fail for want of a host
                    self.fail(f"a shop card was refused: {err!r}")
                if not ok:
                    self.cover["refused:cant_carry"] += 1
                return
            self.call("buy_card", {"card": gen.choice([c for c, d in CC.cards.items() if d["team"] == team])})
        elif kind == "attach":
            act = self.action_attach(team, anywhere=True)
            if act:
                ok, _ = self.call(*act)
                if ok:
                    self.used.add(g["cards"][act[1]["card"]]["card"])
                return
            self.end_buy(team)
        elif kind == "unbuy":
            mine = [c for c in g["cards"].values() if c["owner"] == team and c["bought_turn"] == g["turn"]]
            old = [c for c in g["cards"].values() if c["owner"] == team and c["bought_turn"] != g["turn"]]
            if old and gen.random() < 0.3:                              # a card from an earlier buy step (or the umpire's) can't be removed
                ok, err = self.call("unbuy_card", {"card": gen.choice(old)["uid"]})
                if ok or "was not bought in this buy step" not in err:
                    self.fail(f"an old card was removed or refused for another reason: {ok} {err!r}")
                self.cover["refused:unbuy_old"] += 1
            elif mine:
                self.call("unbuy_card", {"card": gen.choice(mine)["uid"]})
            else:
                self.end_buy(team)
        else:
            self.end_buy(team)

    def end_buy(self, team):
        """end_buy must be refused exactly while attach cards bought in this step are unattached; then unbuy or attach them."""
        g, gen = self.api._game, self.gen
        loose = cards.unattached_bought(g, CC, team)
        ok, err = self.call("end_buy", {})
        if loose:
            if ok:
                self.fail("end_buy was accepted with an unattached card bought in this step")
            if err != f"Attach {', '.join(loose)} to a unit before you finish buying":
                self.fail(f"end_buy was refused with {err!r} for {loose}")
            self.cover["refused:end_buy_unattached"] += 1
            for c in sorted((c for c in g["cards"].values() if c["owner"] == team and c["host"] is None and c["bought_turn"] == g["turn"]
                             and CC.cards[c["card"]]["attach"]), key=lambda c: int(c["uid"][1:])):
                act = self.action_attach(team, anywhere=True) if gen.random() < 0.5 else None
                if act and g["cards"][act[1]["card"]]["bought_turn"] == g["turn"]:
                    ok, _ = self.call(*act)
                    if ok:
                        self.used.add(g["cards"][act[1]["card"]]["card"])
                        continue
                self.call("unbuy_card", {"card": c["uid"]})              # the way out: take it out of the cart (an attached one is detached)
        elif not ok:
            self.fail(f"end_buy was refused with nothing to attach: {err!r}")

    def step_order(self):
        g, gen = self.api._game, self.gen
        n = len(g["task_forces"])
        for _ in range(20):
            order = list(range(n))
            gen.shuffle(order)
            ok, _ = self.call("round_order", {"order": order})
            if ok:
                return
        tfs = g["task_forces"]                         # a legal order by construction: the playing task forces alternate, the bigger side first
        side = {t: [i for i, tf in enumerate(tfs) if tf["team"] == t and engine.playable(g, tf)] for t in ("blue", "red")}
        rest = [i for i, tf in enumerate(tfs) if not engine.playable(g, tf)]
        first = "blue" if len(side["blue"]) >= len(side["red"]) else "red"
        a_, b_ = side[first], side[engine.other_team(first)]
        order = [x for pair in zip(a_, b_) for x in pair] + a_[len(b_):] + b_[len(a_):] + rest
        ok, err = self.call("round_order", {"order": order})
        if not ok:
            self.fail(f"no turn order was accepted: {err}")

    def step_resupply(self, team):
        gen = self.gen
        kind = gen.choices(("resupply", "undo", "end"), (50, 5, 45))[0]
        if kind == "resupply":
            act = self.action_resupply(team)
            if act:
                self.call(*act)
                self.acts += 1
                return
        elif kind == "undo":
            self.call("undo")
            return
        self.end_activation()

    def end_activation(self):
        self.acts = 0
        self.call("end_turn", {})

    def step_engage(self, team):
        gen = self.gen
        g = self.api._game
        menu = [("use_card", 25), ("declare_attack", 15), ("declare_lrs", 5), ("declare_close", 5), ("attach", 4), ("move", 5), ("asw", 3), ("torpedo", 3),
                ("initiative", 1), ("undo", 5), ("reaction", 5), ("wrong_viewer", 3), ("umpire_landing", 2), ("end", 5 + 10 * self.acts)]
        menu.append(("probe_fired", 4))
        kind = gen.choices([k for k, _ in menu], [w for _, w in menu])[0]
        done = None
        if kind == "probe_fired":
            done = self.probe_fired(team)
        elif kind == "use_card":
            act = self.action_use_card(team)
            if act:
                ok, _ = self.call(*act)
                if ok:
                    self.used.add(g["cards"][act[1]["card"]]["card"])
                done = True
        elif kind == "attach":
            act = self.action_attach(team)
            if act:
                ok, _ = self.call(*act)
                if ok:
                    self.used.add(g["cards"][act[1]["card"]]["card"])
                done = True
        elif kind in ("declare_attack", "declare_lrs", "declare_close", "move", "asw", "torpedo"):
            act = {"declare_attack": self.action_attack, "declare_lrs": self.action_lrs, "declare_close": self.action_close, "move": self.action_move,
                   "asw": self.action_asw, "torpedo": self.action_torpedo}[kind](team)
            if act:
                self.call(*act)
                done = True
        elif kind == "initiative":
            self.call("initiative", {"delta": gen.choice((-1, 1))})
            done = True
        elif kind == "undo":
            self.call("undo")
            done = True
        elif kind == "reaction":
            done = self.action_reaction(team) is not None
        elif kind == "wrong_viewer":
            done = self.action_wrong_viewer(team)
        elif kind == "umpire_landing":
            done = self.action_umpire_landing()
        if kind == "end" or not done:
            if g["phase"] == "engage" and gen.random() < 0.6:
                self.call("end_engagements", {})
            else:
                self.end_activation()
            return
        self.acts += 1

    def probe_fired(self, team):
        """A unit that has already fired this turn tries to fire again: every declaration must refuse it ("has already fired this turn")."""
        g = self.api._game
        foes = [u["id"] for u in eligible(g, engine.other_team(team))]
        marked = [u for uid in self.acting()[0]["units"] for u in [g["units"][uid]]
                  if engine.is_alive(u) and u["team"] == team and u.get("fired_turn") == g["turn"]]
        if not foes or not marked:
            return None
        u = self.gen.choice(marked)
        lrs = [w for w in engine.unit_weapons(CAT, u) if w["kind"] == "lrs"]
        close = [w for w in engine.unit_weapons(CAT, u) if w["kind"] == "close"]
        if lrs:
            act = ("declare_lrs", {"attacks": [{"shooter": u["id"], "weapon": lrs[0]["key"], "target": self.gen.choice(foes), "shots": 1}]})
        elif close:
            act = ("declare_close", {"attackers": [{"unit": u["id"], "shots": 1}], "target": self.gen.choice(foes)})
        else:
            return None
        ok, err = self.call(*act)
        if ok:
            self.fail(f"{u['name']} fired twice in turn {g['turn']}")
        if err == f"{u['name']} has already fired this turn":
            self.cover["refused:fired"] += 1
        elif "can't act this turn" not in err and "not landed" not in err and "has not landed" not in err:
            self.fail(f"a second shot was refused for another reason: {err!r}")
        return True

    def probe_defended(self, pend):
        """At an incoming strike the defender offers an intercept from a unit that has already defended this turn: it must be refused."""
        g, gen = self.api._game, self.gen
        defender = pend["defender"]
        cands = [(u, w) for u in eligible(g, defender) if u.get("defended_turn") == g["turn"] and not engine.blocked(g, u, "intercept")
                 for w in engine.unit_weapons(CAT, u) if w["kind"] == "intercept"]
        if not cands:
            return False
        u, w = gen.choice(cands)
        ok, err = self.call("commit_defense", {"intercepts": [{"unit": u["id"], "weapon": w["key"], "attempts": 1}]})
        if ok:
            self.fail(f"{u['name']} defended twice in turn {g['turn']}")
        if err == f"{u['name']} has already defended this turn":
            self.cover["refused:defended"] += 1
        return True

    def step_pending(self, pend):
        g, gen = self.api._game, self.gen
        kind = pend["kind"]
        if self.retry:                               # a refused random answer is retried with an empty one: it must work
            what, payload = self.retry
            self.retry = None
            ok, err = self.call(what, payload)
            if not ok:
                self.fail(f"the empty answer was refused ({err}): the game is stuck")
            self.cover[f"commit:{kind}"] += 1
            return
        ch = self.chooser
        if kind == "card_select":
            card = g["cards"][pend["card"]]
            defn = CC.cards[card["card"]]
            if gen.random() < 0.9:
                picks = ch.select_units(defn)
            else:
                picks = [u["id"] for u in g["units"].values() if u["team"] == pend["attacker"]][:1]   # an illegal pick: own units
            ok, _ = self.call("card_select", {"units": picks})
            if ok:
                self.cover["commit:card_select"] += 1
            else:
                self.retry = ("card_select", {"units": []})
            return
        if gen.random() < 0.15:                      # the attacker withdraws
            self.handoff(pend["attacker"])
            ok, _ = self.call("cancel_pending", {})
            if ok:
                self.cover[f"cancel:{kind}"] += 1
            return
        if kind in ("lrs", "attack") and pend["attacks"] and gen.random() < 0.3 and self.probe_defended(pend):
            return
        if kind == "lrs":
            defense = {"intercepts": ch.intercept_rows(pend["defender"])}
        elif kind == "attack":  # intercept rows only when shots are incoming, and a return-fire row for each assault
            defense = {"intercepts": ch.intercept_rows(pend["defender"]) if pend["attacks"] else [],
                       "returns": [{"target": a["target"], "shots": gen.randint(0, 3)} for a in pend["assaults"]]}
        elif kind == "close":
            defense = {"shots": gen.randint(0, 3)}
        else:
            card = g["cards"][pend["card"]]
            defense = ch.auto_defense(card["uid"], CC.cards[card["card"]])
        ok, _ = self.call("commit_defense", defense)
        if ok:
            self.cover[f"commit:{kind}"] += 1
            if kind == "card":
                self.cover[f"commit:card:{pend['defender']}"] += 1  # V0.92: Blue as the defender of a Red card, and the reverse
                if any(i.get("card") and CC.cards[g["cards"][i["card"]]["card"]]["cap_intercept"] for i in defense.get("intercepts", [])):
                    self.cover["cap_intercept"] += 1                 # V0.93: a CAP card's intercept rows were accepted against an aviation strike
        else:
            self.retry = ("commit_defense", {})

    # ------------------------------------------------------------ the whole game

    def play(self):
        """Play until a win, the turn limit or the action limit. Returns the final canon string."""
        saved = engine._system_rng
        engine._system_rng = self.dice
        try:
            self.setup()
            g = self.api._game
            seen_turn = g["turn"]
            for _ in range(MAX_ACTIONS):
                g = self.api._game
                if g["winner"] or g["turn"] > MAX_TURN:
                    break
                self.step()
                g = self.api._game
                if g["turn"] > seen_turn:
                    self.cover["turn_rollover"] += 1
                    seen_turn = g["turn"]
                if g["phase"] == "buy" and g["turn"] == 3:
                    self.cover["buy_turn_3"] += 1
            g = self.api._game
            self.cover[f"reached_turn_{min(g['turn'], 9)}"] += 1
            if g["winner"]:                          # one more action must be refused, and leave nothing behind
                self.cover["win"] += 1
                self.handoff(None)
                before = api_before(self.api)
                try:
                    raw(self.api, "action", "end_turn", {})
                    self.fail("an action was accepted after the game was won")
                except RuleError as e:
                    if not str(e).startswith("The game is over"):
                        self.fail(f"after a win the refusal was {e!r}")
                api_refusal_clean(self.api, before, "after the win")
            return canon(self.api._game)
        finally:
            engine._system_rng = saved


# ---------------------------------------------------------------- the runs

_RESULTS = {}                                         # situation index -> (failures, cover, used, actions)


def games_for(k):
    """Every game of situation k (games k, k+6, ...), cached. Returns (failures, cover, used cards, actions played)."""
    if k in _RESULTS:
        return _RESULTS[k]
    failures, cover, used, actions = [], Counter(), set(), 0
    for i in range(k, GAMES, 6):
        game = Game(BASE + i)
        try:
            game.play()
        except GameFailure as e:
            failures.append(str(e))
        except Exception as e:                        # an unexpected error outside the checked calls is a bug too
            failures.append(f"seed={game.seed} situation={game.name}: {type(e).__name__}: {e}\n{traceback.format_exc(limit=-4)}\n{game.lines()}\n"
                            f"replay: LCIP_SIM_SEED={game.seed} .venv/bin/python -m pytest tests/test_simulation.py -k replay -s")
        cover.update(game.cover)
        used |= game.used
        actions += game.step_no
        if len(failures) >= 3:
            break
    _RESULTS[k] = (failures, cover, used, actions)
    return _RESULTS[k]


@pytest.mark.parametrize("k", range(6), ids=SITUATIONS)
def test_simulated_games(k):
    failures, _, _, _ = games_for(k)
    assert not failures, f"{len(failures)} failing game(s) on {SITUATIONS[k]}:\n\n" + "\n\n".join(failures)


EVERY_KIND = ("use_card", "declare_attack", "declare_lrs", "declare_close", "attach_card", "move", "asw", "torpedo", "initiative", "undo", "reaction",
              "wrong_viewer", "umpire_landing", "end_engagements", "end_turn", "resupply", "round_order", "buy_card", "end_buy",
              "commit:lrs", "commit:close", "commit:attack", "commit:card", "commit:card_select", "turn_rollover", "buy_turn_3",
              "refused:one_copy", "win:annihilation", "buy_card:red", "use_card:red", "commit:card:blue",
              "buy_card:blue:turn3+", "buy_card:red:turn3+",
              "unbuy_card", "track", "refused:fired", "refused:defended", "refused:end_buy_unattached")  # V0.93  # the default seeds do reach an annihilation win (4 of 300 games), so it is pinned


def test_simulation_coverage():
    """Every action kind of the menu succeeded at least once, with a reaction card, a card_select, a commit of each pending
    kind, an undo, a turn rollover and a buy step on turn 3. The full run also uses all 174 cards and reaches turn 3 on every preset."""
    cover, used, actions = Counter(), set(), 0
    for k in range(6):
        _, c, u, a = games_for(k)
        cover += c
        used |= u
        actions += a
    print(f"\nsimulation: {GAMES} games, {actions} steps; max actions {MAX_ACTIONS}, max turn {MAX_TURN}")
    print("coverage:", dict(sorted(cover.items())))
    print("cards used or attached:", len(used), "of", len(CC.cards))
    missing = [k for k in EVERY_KIND if not cover[k]]
    assert not missing, f"never succeeded in any game: {missing}"
    if FULL:
        assert cover["loss_step"], "no game moved the influence meter through a loss milestone"
        assert set(CC.cards) - used <= _unplayable_on_presets(), f"cards never used: {sorted(set(CC.cards) - used - _unplayable_on_presets())}"
        for k in range(6):
            assert sum(v for key, v in games_for(k)[1].items() if key.startswith("reached_turn_") and int(key[-1]) >= 3), \
                f"{SITUATIONS[k]} never reached turn 3"


def _unplayable_on_presets():
    """Cards no preset game can play: a torpedo card fired by one of the owner's own submarines, when no preset gives that team
    a sub (Blue has none in Situations 1-6, so Blue's Torpedo attack can never be used there; it is covered by tests/test_cards.py)."""
    sub_teams = set()
    for n in SITUATIONS:
        api = Api(CAT, MemoryStorage(), CC)
        raw(api, "new_game", n)
        g = api._game
        sub_teams |= {u["team"] for u in g["units"].values() if CAT.types[u["type"]]["category"] == "sub"}
    return {cid for cid, d in CC.cards.items() if d["team"] not in sub_teams
            and any(e.get("type") == "torpedo" and e.get("shooter") == "own_sub" for e in d["effects"])}


# ---------------------------------------------------------------- determinism and replay

def test_sim_replay_is_deterministic():
    """The same seed gives the same trace and the same final state (twice each for 3 seeds)."""
    for seed in (BASE, BASE + 1, BASE + 2):
        runs = []
        for _ in range(2):
            game = Game(seed)
            final = game.play()
            runs.append((game.trace, final))
        assert runs[0] == runs[1], f"seed {seed} played differently the second time"


def test_sim_replay():
    """Play one game and print its whole trace with every event: LCIP_SIM_SEED=<seed> pytest tests/test_simulation.py -k replay -s"""
    seed = os.environ.get("LCIP_SIM_SEED")
    if not seed:
        pytest.skip("set LCIP_SIM_SEED=<seed> to replay one game")
    game = Game(int(seed), verbose=True)
    game.play()
    print("coverage:", dict(game.cover))
