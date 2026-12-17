"""Shared pose clock. Also imported from Blender's Python (no pip packages)."""
RATE, POSE_RATE = 60, 12
HOLD = RATE // POSE_RATE
INTRO, GATE, RUNOUT = 5 * POSE_RATE, 3 * POSE_RATE, 2 * RATE
START = (INTRO + GATE) * HOLD


def sources(goal):
    """At 2x preserve opening, the first unobstructed stride and the precise finish."""
    if type(goal) is not int or goal < 30:
        raise ValueError("Missing first crossing in the saved forecast")
    step = 2 * HOLD
    stop = (goal + HOLD) // step * step
    samples = [*range(-step * GATE, stop, step), *range(goal, goal + 2 * RUNOUT, step)]
    samples[GATE + 1] = 14
    return samples
