# V0.92 decisions (from Thomas, 2026-12-14)

The source is the "v 0.92" section of the user's notes, copied to `requirements.md`. Everything in `docs/v0.91/decisions.md` still applies unless it is changed below.

## Scope
- **Red gets its own cards**, the list under "red cards" in `requirements.md`. Several share a name with a Blue card but have their own numbers (for example UGV +6, Logistics resiliency +2, Expeditionary logistics +8, Combat engineers ≤8). They are separate Red cards; the Blue cards keep their numbers.
- **V-BAT (Blue)** is now an instruction card: "Can reveal any enemy unit in a hex that this ISR marker passes over."
- **Shop UI:** clicking a colour (category) shows only that category's cards. The menu can be collapsed.
- **AP for cards:** using a card costs an action point. The only exceptions are bonus cards attached to units, which act on their own, and reaction cards (below).

## Answers (2026-12-14)
1. **Buying:** at the start of turns 1, 3 and 5, **Blue buys first, then the screen passes to Red**, who buys in private.
   - Each side never sees the other's unplayed cards. This is the same rule as V0.91, now applied both ways.
   - CP stay private to each team.
2. **Reaction cards stay free** (0 AP), as in V0.91. Only cards played on your own activation cost AP.
3. **Red Combat air patrols, option c** (cut off in the notes): "reveal all units in 1 naval hex", as a table instruction, the same as Blue's CAP.

## Answers after the review (2026-12-15)
4. **"Once per turn" means exactly that, and nothing else adds it.** A card is limited to once per turn only when its notes say "once per turn" or "while used" (answer 6).
   - Other persistent cards can be reused whenever their owner pays the AP.
   - One-shot cards stay one-shot.
   - **V-BAT:** its notes give no limit, so it is a single use (place the ISR marker), with no "once per turn" text.
5. **Cards that mention a host unit** (for example Red Tactical UAS) give the player the option to attach the card to a unit.
6. **No automatic tactical-network change for High altitude balloons (both teams) or GJ-2.** Their network options become table instructions: "Remove 1 cube from a tactical network" and "Add 1 cube to a tactical network". The players apply them on the table.
7. **"While used"** (Behind enemy lines, Blue and Red, and the other "while used" cards) means the card stays in play and can be used **once per turn**.

## Rules
- No git or GitHub actions until Thomas says so.
- Nothing goes to the public repo without his approval.
