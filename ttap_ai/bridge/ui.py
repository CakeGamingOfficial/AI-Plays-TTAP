"""Reads the on-screen interface and presses its buttons, as a mouse would."""
from direct.gui import DirectGuiGlobals as DGG
from direct.gui.DirectButton import DirectButton
from direct.gui.DirectEntry import DirectEntry
from direct.gui.DirectGuiBase import DirectGuiWidget
from panda3d.core import Point3

from .core import GameError


class _Mouse:
    """Stands in for the PGMouseWatcherParameter that a real click carries."""

    def __init__(self, x=0.0, y=0.0):
        self.point = Point3(x, 0, y)

    def getMouse(self):
        return self.point

    def getModifierButtons(self):
        return base.mouseWatcherNode.getModifierButtons()  # noqa: F821


def _visible(np):
    if np.isEmpty() or np.isStashed() or not np.getHiddenAncestor().isEmpty():
        return False
    return np.getTop() in (render2d, render2dp)  # noqa: F821


def _on_screen(np):
    p = np.getPos(render2d)  # noqa: F821
    return abs(p[0]) <= 1.05 and abs(p[2]) <= 1.05


def _text(widget):
    try:
        text = widget["text"]
    except Exception:
        text = None
    if isinstance(text, (tuple, list)):
        text = next((t for t in text if t), "")
    found = [str(text)] if text else []
    nodes = widget.findAllMatches("**/+TextNode")
    for k in range(nodes.getNumPaths()):
        found.append(nodes.getPath(k).node().getText())
    seen = []
    for piece in found:
        piece = " ".join(piece.split())
        if piece and piece not in seen:
            seen.append(piece)
    return " | ".join(seen)


def deep_text(np):
    """All text of a composite panel, including its labels' own text."""
    parts = []
    for widget in list(DirectGuiWidget.guiDict.values()):
        try:
            if widget == np or not np.isAncestorOf(widget) or not widget.getHiddenAncestor().isEmpty():
                continue
        except Exception:
            continue
        if not isinstance(widget, DirectButton) and _text(widget) not in parts:
            parts.append(_text(widget))
    return " | ".join(p for p in parts if p)


def _picture(widget):
    """A name for buttons without text, taken from their artwork."""
    names = []
    for option in ("image", "geom"):
        try:
            art = widget[option]
        except Exception:
            continue
        if isinstance(art, (tuple, list)):
            art = art[0] if art else None
        if hasattr(art, "getName"):
            names.append(art.getName())
        elif isinstance(art, str):
            names.append(art.rsplit("/", 1)[-1])
    return ", ".join(n for n in names if n)


def _accepts_press(widget):
    return bool(messenger.whoAccepts(DGG.B1PRESS + widget.guiId)  # noqa: F821
                or messenger.whoAccepts(DGG.B1CLICK + widget.guiId))  # noqa: F821


def widgets():
    """All widgets a player could press or type in right now."""
    out = []
    for widget in list(DirectGuiWidget.guiDict.values()):
        try:
            if widget["state"] != DGG.NORMAL or not _visible(widget) or not _on_screen(widget):
                continue
            entry = isinstance(widget, DirectEntry)
            if not entry and not isinstance(widget, DirectButton) and not _accepts_press(widget):
                continue
        except Exception:
            continue
        out.append(widget)
    return out


def describe(widget):
    p = widget.getPos(aspect2d)  # noqa: F821
    info = {"id": widget.guiId, "text": _text(widget)[:160],
            "at": [round(p[0], 2), round(p[2], 2)]}
    if isinstance(widget, DirectEntry):
        info["entry"] = True
        info["text"] = widget.get()
    if not info["text"]:
        info["picture"] = _picture(widget) or type(widget).__name__
    return info


def listing():
    active = widgets()
    texts, pressable = [], list(active)
    nodes = aspect2d.findAllMatches("**/+TextNode")  # noqa: F821
    sources = [(nodes.getPath(k), nodes.getPath(k).node().getText())
               for k in range(nodes.getNumPaths())]
    for widget in list(DirectGuiWidget.guiDict.values()):
        if widget not in pressable:
            try:
                text = widget["text"]
            except Exception:
                continue
            if isinstance(text, (tuple, list)):
                text = next((t for t in text if t), "")
            if text:
                sources.append((widget, str(text)))
    for np, text in sources:
        text = " ".join(text.split())
        if text and len(text) > 1 and text not in texts and _visible(np) and _on_screen(np):
            texts.append(text[:400])
    return {"buttons": [describe(w) for w in active], "texts": texts[:80]}


def press(widget):
    p = widget.getPos(render2d)  # noqa: F821
    mouse = _Mouse(p[0], p[2])
    for event in (DGG.ENTER, DGG.B1PRESS, DGG.B1RELEASE, DGG.B1CLICK, DGG.EXIT):
        messenger.send(event + widget.guiId, [mouse])  # noqa: F821


def find(target):
    """By id, else by exact text/picture, else by substring."""
    active = widgets()
    for widget in active:
        if widget.guiId == target:
            return widget
    described = [(w, describe(w)) for w in active]
    wanted = str(target).lower()
    for test in (lambda s: s == wanted, lambda s: wanted in s):
        hits = [w for w, d in described
                if test(d["text"].lower()) or test(d.get("picture", "").lower())]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            options = [describe(w) for w in hits[:8]]
            raise GameError(f"{target!r} matches several buttons, use an id: {options}")
    raise GameError(f"no visible, enabled button matches {target!r}")


def click(target):
    widget = find(target)
    info = describe(widget)
    press(widget)
    return {"clicked": info}


def type_text(target, text, submit=True):
    widget = find(target)
    if not isinstance(widget, DirectEntry):
        raise GameError(f"{target!r} is not a text box")
    widget.enterText(text)
    if submit:
        messenger.send(DGG.ACCEPT + widget.guiId, [_Mouse()])  # noqa: F821
    return {"typed": text, "submitted": submit}
