"""A plain battle strategy: used by `battle auto`, by the reflex that saves a turn
when the AI thinks too long, and by the autopilot. Panda-free."""


def choose(battle, gags, me_laff):
    """Best action for this turn as keyword arguments for `battle.act`."""
    cogs = [c for c in battle["cogs"] if c.get("hp", 1) > 0]
    usable = [g for g in gags if g["have"] > 0]
    if not cogs:
        return {"action": "pass"}
    friends = [t for t in battle["toons"] if not t["me"] and t["laff"] > 0]
    best = (0.0, {"action": "pass"})

    def offer(score, gag, target=None):
        nonlocal best
        score -= 0.4 * gag["level"] ** 1.5          # save the good gags
        if score > best[0]:
            best = (score, {"action": "attack", "track": gag["track"], "level": gag["level"],
                            "target": target})

    lures = [g for g in usable if g["track"] == "lure"]
    traps = [g for g in usable if g["track"] == "trap"]
    trap_power = max((g["power"] for g in gags if g["track"] == "trap"), default=0)
    for gag in usable:
        track, power, sure = gag["track"], gag["power"], gag["accuracy"] / 100
        if track in ("sound", "throw", "squirt", "drop"):
            if gag["hits_all"]:
                awake = [c for c in cogs if not (track == "drop" and c.get("lured"))]
                offer(sum(_worth(power, c) for c in awake if not c.get("immune")) * sure, gag)
            else:
                for cog in cogs:
                    if cog.get("immune") or (track == "drop" and cog.get("lured")):
                        continue
                    offer(_worth(power, cog) * sure, gag, cog["id"])
        elif track == "trap" and lures:
            # Worth it only as the first half of trap + lure.
            for cog in cogs:
                if not cog.get("lured") and not cog.get("trapped") and not cog.get("immune"):
                    offer(_worth(power, cog) * 0.45, gag, None if gag["hits_all"] else cog["id"])
        elif track == "lure":
            fresh = [c for c in cogs if not c.get("lured") and not c.get("immune")]
            for cog in fresh:
                gain = _worth(trap_power, cog) if cog.get("trapped") else 2.0 * cog.get("level", 1)
                if gag["hits_all"]:
                    gain = sum(_worth(trap_power, c) if c.get("trapped") else 2.0 * c.get("level", 1)
                               for c in fresh)
                if any(c.get("trapped") for c in (fresh if gag["hits_all"] else [cog])) or any(g["track"] in ("throw", "squirt") for g in usable) or friends:
                    offer(gain * sure, gag, None if gag["hits_all"] else cog["id"])
        elif track == "toonup":
            for toon in battle["toons"]:
                missing = toon["max_laff"] - toon["laff"]
                if not toon["me"] and toon["laff"] < toon["max_laff"] * 0.5:
                    offer(min(missing, power) * 0.8 * sure, gag, None if gag["hits_all"] else toon["id"])
    if best[1]["action"] == "pass" and not any(
            g["track"] in ("sound", "throw", "squirt", "drop") for g in usable) and not (lures and traps):
        # Nothing left that hurts a cog. Do not abandon a teammate unless about to go sad.
        if not friends or me_laff <= 6:
            return {"action": "run"}
    return best[1]


def _worth(power, cog):
    """Damage that counts: finishing a cog is worth extra, overkill is not."""
    hp = cog.get("hp") or 1
    return hp * 1.5 if power >= hp else power
