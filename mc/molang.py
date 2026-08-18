#!/usr/bin/env python3
"""A molang evaluator that is deliberately almost empty.

The survey settled what it has to do. Across 848 animation sets there are 108 682
function calls, and three functions account for 108 354 of them:

    math.sin  68188      math.cos  33192      math.clamp  6974

and exactly one value is ever read - `q.anim_time`. Everything else in the
library (abs, mod, round, pow, sqrt, min, max, random) totals a few hundred uses
and none of it appears in an idle or a walk cycle.

So this is fifty lines rather than a language implementation, and it buys
something large: **animations can be played and looked at before the mod exists.**
Authoring motion you cannot see is how you end up with a creature that vibrates.

Two details that are easy to get wrong and are not guessable:

  DEGREES. Molang trigonometry takes degrees, not radians. That is the whole
  reason every expression in the library reads `q.anim_time * 90 * N`: ninety
  turns seconds into a quarter turn, so `90*4` is exactly one cycle per second
  and `90*8` is two. Feed radians in and every animation runs about fifty-seven
  times too fast, which reads as a graphical glitch rather than a units bug.

  CASE. Both `math.sin` and `Math.sin` appear, and both `q.` and `query.`.
  Different authors, same language.
"""

import math
import re

_SUBS = [
    (re.compile(r'\b(?:query|q)\.anim_time\b'), 't'),
    (re.compile(r'\b(?:query|q)\.life_time\b'), 't'),
    (re.compile(r'\b(?:query|q)\.r\b'), '0.0'),
    (re.compile(r'\b[Mm]ath\.'), 'M_'),
    (re.compile(r'\b(?:variable|v)\.(\w+)'), r'0.0'),
    (re.compile(r'\b(?:query|q)\.(\w+)'), r'0.0'),
]


def _clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


ENV = {
    'M_sin': lambda d: math.sin(math.radians(d)),
    'M_cos': lambda d: math.cos(math.radians(d)),
    'M_clamp': _clamp,
    'M_abs': abs,
    'M_mod': lambda a, b: math.fmod(a, b) if b else 0.0,
    'M_round': round,
    'M_pow': lambda a, b: a ** b,
    'M_sqrt': lambda a: math.sqrt(max(0.0, a)),
    'M_min': min,
    'M_max': max,
    'M_ceil': math.ceil,
    'M_floor': math.floor,
    'M_exp': math.exp,
    'M_lerp': lambda a, b, f: a + (b - a) * _clamp(f, 0.0, 1.0),
    'M_random': lambda a=0.0, b=1.0: (a + b) / 2.0,   # deterministic on purpose
    'M_random_integer': lambda a=0, b=1: (a + b) // 2,
    '__builtins__': {},
}


_COMPLAINED = set()


class Molang:
    """Compiled once, evaluated per frame."""

    def __init__(self, source):
        self.source = source
        if isinstance(source, (int, float)):
            self.constant = float(source)
            self.code = None
            return
        text = str(source)
        for pattern, repl in _SUBS:
            text = pattern.sub(repl, text)
        text = text.rstrip(';').strip()
        try:
            # `float("NaN")` and `float("inf")` both succeed in Python, so a
            # channel written as the bare word NaN would sail through here and
            # poison every coordinate downstream. Only finite numbers count as
            # constants.
            value = float(text)
            if value == value and value not in (float('inf'), float('-inf')):
                self.constant = value
                self.code = None
                return
        except ValueError:
            pass
        self.constant = None
        try:
            self.code = compile(text, '<molang>', 'eval')
        except SyntaxError:
            # A malformed expression costs its own channel and nothing else.
            #
            # This is not a hypothetical: Charizard's own animation file carries
            #
            #   30-12.5*q.r.pitch_change(0)30*(-1*q.r.yaw_change(0))
            #
            # with no operator between `(0)` and `30` - two expressions run
            # together. It is a typo in the library, not in the reader, and
            # refusing to load the file over it would cost a creature to save a
            # channel. The channel reads zero and says so once.
            if source not in _COMPLAINED:
                _COMPLAINED.add(str(source))
                print(f'  ! molang unreadable, that channel will read 0: '
                      f'{source!r}')
            self.constant = 0.0
            self.code = None

    def __call__(self, t):
        if self.code is None:
            return self.constant
        env = dict(ENV)
        env['t'] = t
        try:
            value = float(eval(self.code, env))  # noqa: S307 - our own files
        except Exception:
            value = float('nan')
        # A channel that is not a number is a channel that cannot be drawn, and
        # letting it through turns one bad keyframe into a whole creature made
        # of NaN coordinates. The library really does contain these: 92 literal
        # `NaN` values across its animation files, in Venusaur, Poliwhirl, Abra,
        # Tauros, Totodile and others - written by whatever exported them, not
        # by us. Zero is not the authored value, but it is a number, and the
        # part stays where it was instead of disappearing.
        if value != value or value in (float('inf'), float('-inf')):
            if self.source not in _COMPLAINED:
                _COMPLAINED.add(str(self.source))
                print(f'  ! molang gave no number, that channel reads 0: '
                      f'{self.source!r}')
            return 0.0
        return value


def compile_triple(value):
    """A [x, y, z] channel where any component may be an expression."""
    if value is None:
        return None
    return [Molang(v) for v in value]


def evaluate(triple, t):
    return None if triple is None else [m(t) for m in triple]
