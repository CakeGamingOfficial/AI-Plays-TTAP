"""Listens to other players and answers. Rules, not a language model: it knows a few requests."""
import re

RULES = [
    (r"\b(help|commands)\b", "help"),
    (r"\b(come|follow|with me|over here|join me|need (you|help))\b", "follow"),
    (r"\b(wait|stop|stay|hold on|pause)\b", "wait"),
    (r"\b(go on|continue|carry on|go ahead|resume|on your own|free)\b", "resume"),
    (r"\b(goal|win|how far|progress|checks?)\b", "progress"),
    (r"\b(what are you doing|what('s| is) up|status|where are you|plan|doing)\b", "doing"),
    (r"\b(laff|gags?|health)\b", "condition"),
    (r"\b(thanks|thank you|thx|nice|good job|great)\b", "thanks"),
    (r"\b(hi|hello|hey|yo)\b", "hello"),
]


def understand(line, my_name, team=None):
    """(speaker, request) of a chat line meant for this toon, or None.

    Everything a teammate says counts; others have to use the toon's name."""
    speaker, colon, text = line.partition(": ")
    if not colon or speaker.startswith("[") or speaker == my_name:
        return None
    text, known = text.lower(), team and speaker.lower() == team.lower()
    first = my_name.lower().split()
    called = my_name.lower() in text or any(len(w) > 3 and re.search(rf"\b{re.escape(w)}\b", text)
                                            for w in first)
    if not (known or called):
        return None
    for pattern, request in RULES:
        if re.search(pattern, text):
            return speaker, request
    return None


def answer(request, ai):
    """What to say back; also does what was asked."""
    state = ai.state
    if request == "help":
        return "You can say: follow me, wait, continue, what are you doing, progress, laff."
    if request == "follow":
        ai.follow_until = ai.clock() + 180
        ai.wait_until = 0
        return "On my way!"
    if request == "wait":
        ai.wait_until = ai.clock() + 120
        return "I'll wait here for two minutes. Say continue to go on."
    if request == "resume":
        ai.wait_until = ai.follow_until = 0
        return "Okay, going on."
    if request == "progress":
        left = ", ".join(f"{part['need']} {part['kind'].replace('_', ' ')}"
                         for part in ai.facts["goal"] if part["need"] > 0)
        return f"{ai.facts['checked']} checks done. " + (f"Goal still needs: {left}." if left else "Goal reached!")
    if request == "doing":
        return f"I'm in {state.get('place') or 'a hurry'}: {ai.plan or 'thinking'}."
    if request == "condition":
        return f"Laff {state['laff'][0]}/{state['laff'][1]}, {state['gags'][0]} gags." if "laff" in state else None
    return {"thanks": "You too!", "hello": "Hi! Say help to see what I understand."}[request]
