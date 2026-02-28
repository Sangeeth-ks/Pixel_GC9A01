#!/usr/bin/env python3
"""
emotions.py — PIXEL Face Emotion Controller
============================================
Depends on: gc9a01.py (must be in the same folder)

Usage:
  from emotions import EmotionController

  face = EmotionController()
  face.start()

  face.happy()
  face.excited()
  face.sad()
  face.blink()

  face.stop()

Or as a context manager:
  with EmotionController() as face:
      face.happy()
      time.sleep(3)
      face.excited()
      time.sleep(3)
"""

import time
import math
import sys
import random
import threading
from enum import Enum, auto

# Import the display driver from gc9a01.py
from gc9a01 import GC9A01, rgb, DARK_BG


# ─────────────────────────────────────────────────────────────────────
# Emotion enum — every face state PIXEL can show
# ─────────────────────────────────────────────────────────────────────
class Emotion(Enum):
    """All supported PIXEL face emotions."""
    NEUTRAL  = auto()
    HAPPY    = auto()
    EXCITED  = auto()
    CURIOUS  = auto()
    THINKING = auto()
    BORED    = auto()
    SAD      = auto()
    SCARED   = auto()
    SLEEPING = auto()
    LOVE     = auto()
    ANGRY    = auto()
    CONFUSED = auto()
    LAUGHING = auto()


# ─────────────────────────────────────────────────────────────────────
# Eye colours per emotion
# ─────────────────────────────────────────────────────────────────────
_EYE_COLORS = {
    Emotion.NEUTRAL:  rgb(56,  216, 255),
    Emotion.HAPPY:    rgb(80,  255, 200),
    Emotion.EXCITED:  rgb(255, 220, 50),
    Emotion.CURIOUS:  rgb(56,  216, 255),
    Emotion.THINKING: rgb(200, 140, 255),
    Emotion.BORED:    rgb(80,  140, 180),
    Emotion.SAD:      rgb(80,  120, 220),
    Emotion.SCARED:   rgb(255, 60,  60),
    Emotion.SLEEPING: rgb(60,  100, 140),
    Emotion.LOVE:     rgb(255, 100, 160),
    Emotion.ANGRY:    rgb(255, 80,  20),
    Emotion.CONFUSED: rgb(56,  216, 255),
    Emotion.LAUGHING: rgb(80,  255, 200),
}

_SHINE = rgb(210, 248, 255)


# ─────────────────────────────────────────────────────────────────────
# EmotionController
# ─────────────────────────────────────────────────────────────────────
class EmotionController:
    """
    Controls PIXEL's animated RoboEyes face on the GC9A01 display.
    Runs a 30fps animation loop in a background thread.

    Public methods
    --------------
    Lifecycle:
        start()                      — init hardware, begin animation
        stop()                       — stop loop, clean up hardware
        __enter__ / __exit__         — context manager support

    Emotions:
        neutral()    — calm resting state
        happy()      — arched smile eyes
        excited()    — bouncing tall eyes, yellow
        curious()    — asymmetric, one eye bigger
        thinking()   — eyes shift up-right, purple
        bored()      — heavy drooping lids, dim blue
        sad()        — half-closed, downward, deep blue
        scared()     — narrow trembling eyes, red
        sleeping()   — fully closed bars
        love()       — arched, larger, pink
        angry()      — V-shaped lids, orange-red
        confused()   — one huge eye, one tiny
        laughing()   — squished happy arch

    Utilities:
        blink()                      — trigger one blink immediately
        set_emotion(Emotion)         — set by enum value
        current                      — property: active Emotion
        on_emotion_change(callback)  — fires when emotion changes
        list_emotions()              — print all emotions + descriptions
    """

    # ── Eye geometry ──────────────────────────────────────────────
    _EYE_W   = 68
    _EYE_H   = 56
    _EYE_R   = 16
    _EYE_GAP = 24
    _EYE_Y   = 96

    _L_X = 120 - _EYE_GAP // 2 - _EYE_W   # = 40
    _R_X = 120 + _EYE_GAP // 2              # = 132

    def __init__(self, fps: int = 30):
        self._fps        = fps
        self._emotion    = Emotion.NEUTRAL
        self._lock       = threading.Lock()
        self._running    = False
        self._thread     = None
        self._callbacks  = []

        self._t          = 0.0
        self._blink_val  = 0.0
        self._blink_t    = 0.0
        self._next_blink = random.uniform(2.5, 5.5)
        self._do_blink   = False
        self._wx = self._wy   = 0.0
        self._wtx = self._wty = 0.0
        self._wt  = 0.0

        self._display: GC9A01 | None = None

    # ══════════════════════════════════════════════════════════════
    # PUBLIC — Lifecycle
    # ══════════════════════════════════════════════════════════════

    def start(self):
        """Init display hardware and start background animation thread."""
        print("[EmotionController] Starting...")
        self._display = GC9A01()
        self._display.begin()
        self._running = True
        self._thread  = threading.Thread(
            target=self._loop, daemon=True, name="PixelFaceLoop"
        )
        self._thread.start()
        print(f"[EmotionController] Running at {self._fps}fps ✓")

    def stop(self):
        """Stop animation, show sleeping face, release hardware."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
        if self._display:
            with self._lock:
                self._emotion = Emotion.SLEEPING
            self._render_frame()
            self._display.flush()
            time.sleep(0.4)
            self._display.cleanup()
            self._display = None
        print("[EmotionController] Stopped. PIXEL sleeps 🌙")

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.stop()

    # ══════════════════════════════════════════════════════════════
    # PUBLIC — Emotion methods
    # ══════════════════════════════════════════════════════════════

    def neutral(self):
        """Calm, resting state. Eyes: normal size, cyan, fully open."""
        self._transition(Emotion.NEUTRAL)

    def happy(self):
        """Joyful expression. Eyes: arched smile shape, green-cyan."""
        self._transition(Emotion.HAPPY)

    def excited(self):
        """Energetic expression. Eyes: taller, wider, yellow, bouncing."""
        self._transition(Emotion.EXCITED)

    def curious(self):
        """Inquisitive look. Eyes: right eye larger, both shifted right."""
        self._transition(Emotion.CURIOUS)

    def thinking(self):
        """Contemplative. Eyes: shifted up-right, purple, slight squint."""
        self._transition(Emotion.THINKING)

    def bored(self):
        """Disinterested. Eyes: heavy drooping lids, dim blue."""
        self._transition(Emotion.BORED)

    def sad(self):
        """Unhappy. Eyes: 30% closed lids, shifted down, deep blue."""
        self._transition(Emotion.SAD)

    def scared(self):
        """Frightened. Eyes: tall narrow, fast trembling, red."""
        self._transition(Emotion.SCARED)

    def sleeping(self):
        """Asleep. Eyes: fully closed — two thin horizontal bars."""
        self._transition(Emotion.SLEEPING)

    def love(self):
        """Affectionate. Eyes: arched, slightly larger, soft pink."""
        self._transition(Emotion.LOVE)

    def angry(self):
        """Angry. Eyes: V-shaped top lids angled inward, orange-red."""
        self._transition(Emotion.ANGRY)

    def confused(self):
        """Confused. Eyes: right huge, left small — asymmetric."""
        self._transition(Emotion.CONFUSED)

    def laughing(self):
        """Laughing. Eyes: squished happy arch, green-cyan."""
        self._transition(Emotion.LAUGHING)

    # ══════════════════════════════════════════════════════════════
    # PUBLIC — Utilities
    # ══════════════════════════════════════════════════════════════

    def blink(self):
        """Trigger a single blink immediately. Thread-safe."""
        with self._lock:
            self._do_blink = True

    def set_emotion(self, emotion: Emotion):
        """Set emotion using the Emotion enum directly."""
        if not isinstance(emotion, Emotion):
            raise TypeError(f"Expected Emotion, got {type(emotion)}")
        self._transition(emotion)

    def on_emotion_change(self, callback):
        """Register callback(emotion: Emotion) fired on every change."""
        self._callbacks.append(callback)

    @property
    def current(self) -> Emotion:
        """Return the currently displayed emotion."""
        with self._lock:
            return self._emotion

    def list_emotions(self):
        """Print all available emotions with descriptions."""
        rows = [
            (Emotion.NEUTRAL,  "Calm resting state"),
            (Emotion.HAPPY,    "Joyful arched eyes"),
            (Emotion.EXCITED,  "Energetic bounce animation"),
            (Emotion.CURIOUS,  "Asymmetric inquisitive gaze"),
            (Emotion.THINKING, "Contemplative upward squint"),
            (Emotion.BORED,    "Heavy drooping lids"),
            (Emotion.SAD,      "Half-closed downward eyes"),
            (Emotion.SCARED,   "Trembling narrow red eyes"),
            (Emotion.SLEEPING, "Fully closed bars"),
            (Emotion.LOVE,     "Soft pink arched eyes"),
            (Emotion.ANGRY,    "V-shaped orange-red lids"),
            (Emotion.CONFUSED, "One huge eye, one tiny"),
            (Emotion.LAUGHING, "Squished happy arch"),
        ]
        print("\n  Available emotions:")
        print("  " + "─" * 42)
        for e, desc in rows:
            print(f"  face.{e.name.lower():12s}()  {desc}")
        print()

    # ══════════════════════════════════════════════════════════════
    # PRIVATE — Animation engine
    # ══════════════════════════════════════════════════════════════

    def _transition(self, emotion: Emotion):
        changed = False
        with self._lock:
            if self._emotion != emotion:
                self._emotion = emotion
                changed = True
        if changed:
            for cb in self._callbacks:
                try:    cb(emotion)
                except Exception as ex: print(f"[WARN] Callback: {ex}")

    def _loop(self):
        frame_time = 1.0 / self._fps
        while self._running:
            t0 = time.monotonic()
            self._update(frame_time)
            self._render_frame()
            self._display.flush()
            wait = frame_time - (time.monotonic() - t0)
            if wait > 0:
                time.sleep(wait)

    def _update(self, dt: float):
        self._t += dt

        # Blink
        with self._lock:
            force = self._do_blink
            self._do_blink = False
        if force:
            self._blink_t = self._next_blink

        self._blink_t += dt
        if self._blink_t >= self._next_blink:
            ph = self._blink_t - self._next_blink
            if   ph < 0.10: self._blink_val = ph / 0.10
            elif ph < 0.18: self._blink_val = 1.0
            elif ph < 0.28: self._blink_val = 1.0 - (ph - 0.18) / 0.10
            else:
                self._blink_val  = 0.0
                self._blink_t    = 0.0
                self._next_blink = random.uniform(2.5, 6.0)
        else:
            self._blink_val = 0.0

        # Pupil wander
        self._wt -= dt
        if self._wt <= 0:
            self._wtx = random.uniform(-10, 10)
            self._wty = random.uniform(-6,  6)
            self._wt  = random.uniform(1.5, 4.0)
        a = 0.07
        self._wx += (self._wtx - self._wx) * a
        self._wy += (self._wty - self._wy) * a

    def _render_frame(self):
        t   = self._t
        blk = self._blink_val
        d   = self._display

        with self._lock:
            e = self._emotion

        d.fill(DARK_BG)

        if e == Emotion.SLEEPING:
            self._draw_sleeping()
            return

        lw = rw   = self._EYE_W
        lh = rh   = self._EYE_H
        l_lid     = r_lid     = 0.0
        l_arch    = r_arch    = False
        l_bot_lid = r_bot_lid = 0.0
        lox = loy = rox = roy = 0
        l_angle   = r_angle   = 0
        color = _EYE_COLORS.get(e, rgb(56, 216, 255))

        if e == Emotion.HAPPY:
            l_arch = r_arch = True

        elif e == Emotion.EXCITED:
            lh = rh = int(self._EYE_H * 1.22)
            lw = rw = int(self._EYE_W * 1.12)
            loy = roy = int(-5 + math.sin(t * 8) * 2)

        elif e == Emotion.CURIOUS:
            rh = int(self._EYE_H * 1.22); rw = int(self._EYE_W * 1.12); roy = -5
            lh = int(self._EYE_H * 0.88)
            lox = rox = 4

        elif e == Emotion.THINKING:
            lox = rox = 7; loy = roy = -7; l_lid = 0.18

        elif e == Emotion.BORED:
            l_lid = r_lid = 0.42 + math.sin(t * 0.7) * 0.05
            loy = roy = 3

        elif e == Emotion.SAD:
            l_lid = r_lid = 0.30; loy = roy = 5

        elif e == Emotion.SCARED:
            tr    = math.sin(t * 22) * 2
            lh    = rh  = int(self._EYE_H * 1.38)
            lw    = rw  = int(self._EYE_W * 0.82)
            loy   = roy = -6; lox = int(tr); rox = -int(tr)

        elif e == Emotion.LOVE:
            l_arch = r_arch = True
            lh = rh = int(self._EYE_H * 1.1); lw = rw = int(self._EYE_W * 1.1)

        elif e == Emotion.ANGRY:
            l_lid = r_lid = 0.45
            l_angle =  8; r_angle = -8; loy = roy = 2

        elif e == Emotion.CONFUSED:
            rh = int(self._EYE_H * 1.35); rw = int(self._EYE_W * 1.15); roy = -6
            lh = int(self._EYE_H * 0.65); lw = int(self._EYE_W * 0.80); loy =  6
            l_lid = 0.15

        elif e == Emotion.LAUGHING:
            l_arch = r_arch = True
            lh = rh = int(self._EYE_H * 0.75)
            l_bot_lid = r_bot_lid = 0.35

        # Apply blink
        if blk > 0.01:
            l_lid = max(l_lid, blk); r_lid = max(r_lid, blk)
            if blk > 0.85:
                l_arch = r_arch = False; l_lid = r_lid = 1.0

        wx, wy = int(self._wx), int(self._wy)

        self._draw_eye(
            self._L_X + lox + wx, self._EYE_Y + loy + wy,
            lw, lh, l_lid, l_bot_lid, l_arch, l_angle, color
        )
        self._draw_eye(
            self._R_X + rox + wx, self._EYE_Y + roy + wy,
            rw, rh, r_lid, r_bot_lid, r_arch, r_angle, color
        )

    def _draw_eye(self, x, y, w, h, top_lid, bot_lid, happy_arch, angle, color):
        d = self._display
        r = self._EYE_R

        if happy_arch:
            d.fill_round_rect(x, y, w, h, r, color)
            d.fill_rect(x - 2, y + h // 2, w + 4, h // 2 + 4, DARK_BG)
            if bot_lid > 0.01:
                bh = int(h * 0.5 * bot_lid)
                d.fill_rect(x - 2, y + h // 2 - bh, w + 4, bh + 2, DARK_BG)
        else:
            d.fill_round_rect(x, y, w, h, r, color)
            if top_lid > 0.01:
                lid_h = int(h * top_lid) + 2
                if angle == 0:
                    d.fill_rect(x - 2, y - 2, w + 4, lid_h, DARK_BG)
                else:
                    extra = abs(angle)
                    if angle > 0:
                        d.fill_rect(x - 2,          y - 2, w // 2 + 2, lid_h,         DARK_BG)
                        d.fill_rect(x + w // 2 - 2, y - 2, w // 2 + 4, lid_h + extra, DARK_BG)
                    else:
                        d.fill_rect(x - 2,          y - 2, w // 2 + 2, lid_h + extra, DARK_BG)
                        d.fill_rect(x + w // 2 - 2, y - 2, w // 2 + 4, lid_h,         DARK_BG)

        # Shine highlight
        d.fill_round_rect(
            x + w // 5, y + h // 8,
            max(4, w // 4), max(3, h // 5),
            3, _SHINE
        )

    def _draw_sleeping(self):
        d   = self._display
        cy  = self._EYE_Y + self._EYE_H // 2
        bw  = self._EYE_W - 8
        lcx = self._L_X + self._EYE_W // 2
        rcx = self._R_X + self._EYE_W // 2
        c   = _EYE_COLORS[Emotion.SLEEPING]
        d.fill_round_rect(lcx - bw // 2, cy - 3, bw, 6, 3, c)
        d.fill_round_rect(rcx - bw // 2, cy - 3, bw, 6, 3, c)


# ─────────────────────────────────────────────────────────────────────
# Demo — run directly: python3 emotions.py
# ─────────────────────────────────────────────────────────────────────
def main():
    print("=" * 52)
    print("  PIXEL — EmotionController Demo")
    print("=" * 52)

    face = EmotionController(fps=30)
    face.list_emotions()
    face.on_emotion_change(
        lambda e: print(f"\r  → {e.name:12s}             ", end='', flush=True)
    )

    try:
        face.start()
    except Exception as e:
        print(f"[ERROR] {e}")
        print("Check: SPI enabled? Wiring correct? Run with sudo?")
        return

    face.happy()

    print("Keys:  1-9 0 - = \\  select emotion")
    print("       b blink    a auto-cycle    q quit\n")

    import tty, termios, select

    fd  = sys.stdin.fileno()
    old = termios.tcgetattr(fd)

    key_map = {
        '1': face.neutral,  '2': face.happy,
        '3': face.excited,  '4': face.curious,
        '5': face.thinking, '6': face.bored,
        '7': face.sad,      '8': face.scared,
        '9': face.sleeping, '0': face.love,
        '-': face.angry,    '=': face.confused,
        '\\':face.laughing, 'b': face.blink,
    }
    auto_list = [
        face.happy, face.excited, face.curious, face.thinking,
        face.bored, face.sad, face.scared, face.love,
        face.angry, face.confused, face.laughing, face.neutral,
    ]
    auto_cycle = False; auto_idx = 0; auto_timer = 0.0

    try:
        tty.setraw(fd)
        while True:
            if select.select([sys.stdin], [], [], 0)[0]:
                key = sys.stdin.read(1)
                if key in key_map:
                    key_map[key](); auto_cycle = False
                elif key == 'a':
                    auto_cycle = not auto_cycle
                    print(f"\r  auto: {'ON ' if auto_cycle else 'OFF'}          ", end='', flush=True)
                elif key in ('q', 'Q', '\x03'):
                    break
            if auto_cycle:
                auto_timer += 1 / 30
                if auto_timer >= 3.0:
                    auto_timer = 0.0; auto_list[auto_idx]()
                    auto_idx = (auto_idx + 1) % len(auto_list)
            time.sleep(1 / 30)
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        print(); face.stop()


if __name__ == '__main__':
    main()
