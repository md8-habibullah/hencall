"""Many ways to say the same thing, so a reminder does not turn into wallpaper. Pure, no I/O.

Only HenCall's own ready-made reminders are reworded (the care set and the three basics); text you wrote
yourself is always shown as you wrote it. Every sentence of a set is used once, in a shuffled order, before
any comes back. `{time}` is how long you have been sitting.
"""

from __future__ import annotations

import random

from .care import care_set

SENTENCES: dict[str, tuple[str, ...]] = {
    "lips": (
        "Lips dry? A little Vaseline or balm.",
        "A gentle dab of balm for your lips?",
        "Your lips would like some care now.",
        "Time for a little Vaseline on your lips.",
        "Soft lips start with one small dab.",
        "Lip balm check. It takes five seconds.",
        "Be kind to your lips. Add some balm.",
        "Quick one: balm on your lips, please.",
        "Feeling dry? Your balm is waiting.",
        "A little care for your lips, my friend.",
        "Protect your lips with a thin layer.",
        "Don't lick dry lips. Use balm instead.",
    ),
    "lotion": (
        "Moisturizer or oil for face and hands.",
        "Skin feeling tight? Add some moisture.",
        "A little cream on your hands, please.",
        "Your face would love some moisturizer.",
        "One minute of skin care. You earned it.",
        "Rub a little oil into your dry spots.",
        "Hands and face: time for some cream.",
        "Be gentle with your skin. Moisturize.",
        "A few drops of oil keep skin soft.",
        "Moisturize now, thank yourself later.",
        "Elbows and knuckles want cream too.",
        "Washed your hands? Add cream after.",
    ),
    "sleep": (
        "Before sleep: lips, skin, a little oil.",
        "Night care: balm, cream, then rest.",
        "Almost bedtime. Be kind to your skin.",
        "A calm minute for your skin, then bed.",
        "Vaseline on your lips before you sleep.",
        "Cream your hands and feet for the night.",
        "The day is done. Care first, then sleep.",
        "Let your skin rest well. Moisturize.",
        "Screen off soon. Skin care comes first.",
        "Good night routine: wash, cream, balm.",
    ),
    "water": (
        "Drink some water.",
        "A few sips of water now, please.",
        "Your body is asking for water.",
        "Fill your glass and enjoy a drink.",
        "Water break. Small sips are enough.",
        "Thirsty or not, have a little water.",
        "One glass now keeps you fresh.",
        "Refresh yourself with some water.",
        "Is your bottle empty? Fill it up.",
        "Sip, breathe, and carry on.",
        "Water helps you keep a clear head.",
        "A quick drink, then back to work.",
    ),
    "eyes": (
        "Look away from the screen.",
        "Look far away for 20 seconds.",
        "Blink slowly a few times.",
        "Find something far away and watch it.",
        "Your eyes need a tiny holiday.",
        "Close your eyes and take one breath.",
        "Look out of the window for a moment.",
        "Soften your eyes. Look into the distance.",
        "20 seconds off the screen, please.",
        "Blink, look far, and relax your face.",
    ),
    "walk": (
        "Stand up and walk around.",
        "Time to move. A short walk will do.",
        "Up you get! Stretch those legs.",
        "Walk to the window and back.",
        "Your back would love to stand now.",
        "Shake out your arms and legs.",
        "A few steps will wake you up.",
        "Stand tall and roll your shoulders.",
        "Take a little stroll. I will wait.",
        "Sitting long? Move for two minutes.",
    ),
    "rest": (
        "{time} without a break. Rest a little.",
        "You have worked {time}. Take 10 minutes.",
        "{time} at the screen. Please pause.",
        "Good work for {time}. Now rest.",
        "{time} straight. Step away for a while.",
        "Your body kept going {time}. Rest it.",
        "A 10 minute break after {time}?",
        "{time} is long. Breathe and relax.",
    ),
    "stretch": (
        "{time} now. Stretch and drink water.",
        "{time}! Loosen your neck and back.",
        "{time} sitting. Stand and reach up.",
        "Long session: {time}. Please stretch.",
        "{time} in. Walk, stretch, sip water.",
        "Your back has done {time}. Free it.",
        "{time} is a lot. Move your whole body.",
        "Please stand up. It has been {time}.",
    ),
    "food": (
        "Over {time}. Please stop and eat.",
        "{time} now. Have you eaten?",
        "{time} is too long. Go get some food.",
        "Please pause. {time} without a break.",
        "{time}! Save your work and rest.",
        "Health first. {time} is enough.",
        "Time to stop for a while: {time} now.",
        "Eat something good. You did {time}.",
    ),
}

_CARE = dict(zip((item["label"] for item in care_set()), ("lips", "lotion", "rest", "stretch", "food", "sleep")))
SET_OF = {**_CARE, "Look away from the screen": "eyes", "Drink some water": "water",
          "Stand up and walk around": "walk"}


def set_of(label: str) -> str | None:
    """Which sentences stand in for this label; None for text of your own."""
    return SET_OF.get(label)


def _order(name: str, round_: int) -> list[int]:
    order = list(range(len(SENTENCES[name])))
    random.Random(f"{name}:{round_}").shuffle(order)
    return order


def sitting_time(minutes: float) -> str:
    if minutes >= 120:
        return f"{int(minutes // 60)} hours"
    return "1 hour" if minutes >= 60 else f"{int(minutes)} minutes"


def say(name: str, turn: int, minutes: float = 0) -> str:
    """The sentence for the `turn`-th time (0, 1, 2 ...) a reminder of this set is shown."""
    round_, place = divmod(turn, len(SENTENCES[name]))
    order = _order(name, round_)
    if round_ and order[0] == _order(name, round_ - 1)[-1]:  # never the same one twice in a row
        order[0], order[1] = order[1], order[0]
    text = SENTENCES[name][order[place]].replace("{time}", sitting_time(minutes))
    return text[0].upper() + text[1:]
