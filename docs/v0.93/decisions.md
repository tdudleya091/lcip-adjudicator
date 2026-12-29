# V0.93 decisions (from Thomas, 2026-12-17)

The source is `requirements.md`. Everything in `docs/v0.92/decisions.md` and `docs/v0.91/decisions.md` still applies unless it is changed here.

## Answers (2026-12-17)
1. **Out of supply / out of ammo:** checked at the **end of each turn**, after every task force has played.
   - A team is "out" when **none of its living units can fire** (every weapon at 0 supply; a weapon with unlimited supply counts as ammo) **and it has no logistics supply left to hand out**.
   - If both teams are out, the game ends in a **tie**. If one team is out, the **other team wins**.
   - AP refill every turn, so running out of AP never ends the game on its own.
2. **AP per shot: no change.** A strike still costs 1 AP per firing unit, and an assault 1 AP. "Each shot is an action point" is NOT applied.
3. **Combat limit: once per unit per turn.**
   - Each unit may fire (LRS or close assault) in only **one attack per turn**.
   - Each unit may intercept or return fire in only **one defence per turn**.
   - A task force can still make several attacks with different units.
   - LRS and close assault still resolve together (the V0.91 combined attack).
   - Logistics (resupply) still comes only after the engagements.
4. **Attachment cards are attached in the buy step only.**
   - An attachment card must be attached to a unit in the **same buy step it is bought in** (turn 1, 3 or 5), before "Done buying".
   - It can never be attached later or moved to another unit.

## Planning defaults (the user may override)
- **"Spy satellite" cards** = Space satellites (Blue and Red). They can be intercepted only by:
  - the air defense of a **type 2 ship**: Blue DDGX (ship2), Red T-55 (ship2);
  - **PATRIOT** and **ballistic missile defense** weapons (PATRIOT's BMD, Aegis BMD, T-55 BMD).
- **Submarine and ASW tracker:**
  - Each team keeps private, hand-entered map positions for its own submarines and for its ASW and UUV/USV card markers (Helo ASW cubes, UUV attack, UUV defense, unmanned underwater ISR, unmanned boats).
  - A position runs from A01 to ZZ32: one or two letters, then 01–32.
  - There is no map: the tracker only shows the entered positions and their history.
  - The other team never sees them.

## Rules
- No git or GitHub actions until Thomas says so.
- Nothing goes to the public repo without his approval.

## Answers after the spec (2026-12-17)
5. **CAP as interceptor:** "2 intercept rolls per turn". Each CAP card has a budget of 2 intercept rolls per turn, which can be split across strikes. The roll value is 12, the planning default.
6. **Out-of-supply check:** "all weapons". Every weapon counts as ammo, including ADA, intercept and BMD weapons.
7. **Tracker:** "only reveal histories at the end of the game to other team but reveal to friendly units". The owning team always sees its own tracker. The enemy sees it only on the game-over screen.

## Answers after review 1 (2026-12-17)
8. **Landing task forces:** do not count for the out-of-supply check. A team whose units in play are all empty is out, even if a task force still waiting to land has ammo.
9. **What the tracker shows:**
   - **Cards:** "that should only show when deployed". A Helo ASW card shows once its cubes are deployed (its one use). A card that attaches (UUV attack, UUV ISR, unmanned boats) shows once attached, which happens in the buy step. UUV defense shows once it has been used.
   - **Subs:** "subs should only be played as soon as bought". A submarine shows as soon as it is in play. No card spawns a sub, so for units this means a sub in a task force that can play.
   - **Refusal texts:** "{label} is not deployed yet" and "{name} is not in play yet".
10. **Red patrol boats:** not tracked.
