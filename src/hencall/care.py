"""A ready-made set of gentle self-care reminders (`hencall care`): lips, skin, bedtime and long sittings.

The hours are a sensible starting point, not medical advice; every one of them can be edited or switched off.
"""

from __future__ import annotations

BEDTIME = "23:00"
BEDTIME_LABEL = "Before sleep: lips, skin, a little oil."


def care_set(bedtime: str | None = BEDTIME) -> list[dict]:
    """The reminders as Alarm fields. `bedtime` None leaves the before-sleep one out."""
    def every(minutes: int, label: str, **more) -> dict:
        return {"label": label, "repeat": "every", "every_minutes": minutes, "gentle": True, "dim": False, **more}

    def sitting(minutes: int, label: str, then: int = 0) -> dict:
        return every(minutes, label, sitting=True, then_minutes=then, dim=True)

    items = [
        every(120, "Lips dry? A little Vaseline or balm."),
        every(180, "Moisturizer or oil for face and hands."),
        sitting(180, "Three hours without a break. Rest 10 minutes."),
        sitting(240, "Four hours now. Stretch and drink some water."),
        sitting(360, "Over six hours. Please stop and eat something.", then=60),
    ]
    if bedtime:
        items.append({"label": BEDTIME_LABEL, "repeat": "daily", "time": bedtime, "gentle": True, "dim": False})
    return items
