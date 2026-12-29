# V0.91 decisions (from Thomas, 2026-11-19)

Source requirements: the "Changes to make: V0.91" section of the user's notes (copied to `requirements.md`).

## Scope decisions
- Hidden information uses a **pass-the-screen handoff** on one computer.
- **Cards are Blue only** for now. Red still has command points, action points and a tactical network, and can be targeted by cards.
- **Map effects** (reveal, conceal, mines, immobilize, hex areas) = the app rolls dice, applies anything it tracks
  (HP, supply, cubes, influence, nullify, AP) and shows a clear instruction for the table. There is no digital map.
- **Testing** = every card on every dice branch, every interacting pair of cards, and thousands of random simulated games
  checking invariants. (Testing every subset of cards is impossible.)
- **No Git or GitHub actions** until Thomas says so at the end of the session. Nothing goes to the public repo before his approval.

## Answers to open questions
1. **V-BAT:** no effect, except that it can be intercepted (a fighter or air-defense detect/intercept may target it).
2. **Glide Phase Interceptor:** cancels the −8 BMD intercept penalty imposed by the hypersonic LRS cards
   (Long-Range Hypersonic Weapon and Hypersonic Glide Vehicle) for the naval unit with Aegis that carries it.
3. **F-22 escorts:** succeed on a roll **≤ 12** (a typo in the notes said ≥).
4. **Influence meter:** runs from −10 to +10 and starts at 0. **Blue wins at +10, Red wins at −10**
   (it is the "US influence meter").
5. **Action point costs:** 1 AP for each whole unit attack (each unit firing in a strike counts once, however many
   shots it fires), 1 for each close assault, 1 for each supply action, 1 for each card use. The defender's
   intercepts and return fire cost nothing. Movement also costs 1 AP (notes: "each firing or movement or activation").
6. **Situation 5:** action points are an **on/off choice at game start**. When on, each team has a pool of 11 AP per turn.
7. **Natural 1 always succeeds**, even when penalties push a rating below 1.
8. **Cards can be destroyed.** Cards have HP (1 unless stated) and can be targeted. Attached cards are removed
   with their host unit.

## Terminology
- **Turn** = one full pass in which every playing task force acts once (V0.9 called this a "round").
  The turn-order screen opens at the start of every turn.

## Later decisions
- **Situation 5 command points (2026-11-23):** Blue starts with 12 and Red with 16. Blue gains 10 and Red gains 8 at the start of turns 3 and 5.
- **When cards can be bought (2026-11-23):** only at the start of the game, and at the start of turns 3 and 5
  (the user wrote "rounds"; in V0.91 a full pass is called a turn). There is no buying at any other time.
- **Tactical cyber attack targets (2026-11-24):** ships count as well as air defense units. The selected Red air defense
  units and ships can't intercept this turn. Ground units and subs can't be picked.
- **Combat air patrols (2026-11-24):** its check succeeds on a roll **less than 13** (≤12), as the user decided; this replaces the notes' "roll>=13".
- **JSTARS (2026-11-24):** an enemy fighter detects it on **≤10** ("under 10" includes 10).
## Updates before going live (2026-11-25)
Source: the "updates before going live" list in the user's notes. The user answered these questions:
- **Combined attack:** the attacker declares long-range strikes and close assaults together in one step. One handoff follows, the defender commits intercepts and return fire for all of them, and everything resolves on one result screen.
- **One copy per card:** a team can't hold two copies of the same card. It can buy the card again at a later buy step only after its copy is gone (used up, destroyed, or discarded).
- **Losses move influence:** every time a team's total losses reach a multiple of 3 (3, 6, 9 …), the influence meter moves 1. It moves +1 for Red losses and −1 for Blue losses. Units from any cause count, including units spawned by cards.
- **Game over when one team has no units left:** a big banner reads "Blue team has won, GG" or "Red team has won, GG". Below it:
  - all cards used by both sides, and the combinations used together;
  - both sides' losses in a side-by-side table;
  - the **theoretical probability of kill for each attack** (from its roll value and intercepts), averaged per turn.
- **Stage 7 follow-up answers (2026-11-25):**
  - **Nullified cards:** a card counts as gone, and can be bought again, only if it is nullified **permanently**. A card nullified for a limited time is still held.
  - **Umpire kills count as losses:** a unit that reaches 0 HP through an umpire HP edit counts toward the every-3-losses rule. Reviving it does not undo an influence move already made.
  - **"Combinations" on the game-over screen:** this is the **whole game**. Each side's list shows every card it used over the game, together. There is no grouping by activation or attack.
  - **"All units dead":** only units in task forces that can currently play count (landed, or with no landing flag). In Situation 6, if every landed Red unit is dead while TF Shanghai hasn't landed, **Blue wins**.
- **Stage 7 review answers (2026-11-25):**
  - Red's defend screen **keeps showing** the names of the Blue units in an assault (the answer was "no" to hiding them).
  - A situation whose Blue or Red task forces are **all waiting to land** can't be started. The start is refused with "Every {Team} task force is waiting to land…", because the game would otherwise end at once.
- **Spec defaults the user did not override (stage 7):**
  - In a combined attack, the long-range strike resolves first, then the assaults in the order they were declared.
  - Umpire card edits are not limited to one copy.
  - If both teams are wiped out in the same action, the acting team wins.
  - The game-over screen also shows for initiative and influence wins.
  - Losses before this version don't move the meter.
- **Card visibility (2026-11-23):** Red sees Blue's cards **only after they are played**. Bought cards and cards attached to
  units stay hidden from Red until they are used.
