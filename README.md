# PIXEL — GC9A01 Display Driver for Raspberry Pi 5

Animated RoboEyes face renderer for the **GC9A01 240×240 round TFT display**, built on Raspberry Pi 5 using `spidev` and `lgpio`. Two clean, decoupled modules — one for the display hardware, one for face emotions.

---

## Table of Contents

- [Hardware Requirements](#hardware-requirements)
- [Wiring](#wiring)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Project Structure](#project-structure)
- [Code Design](#code-design)
  - [gc9a01.py — Display Driver](#gc9a01py--display-driver)
  - [emotions.py — Emotion Controller](#emotionspy--emotion-controller)
- [API Reference](#api-reference)
- [Emotions](#emotions)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)

---

## Hardware Requirements

| Component | Detail |
|-----------|--------|
| Raspberry Pi 5 | Any model — 1GB RAM or more |
| GC9A01 display | 240×240 round TFT, SPI interface, 3.3V |
| Jumper wires | Female-to-female, 8 wires |
| Power | Pi powered via USB-C |

---

## Wiring

### GPIO Header Overview

The Raspberry Pi 5 has a standard 40-pin GPIO header. Use **3.3V only** — never connect the GC9A01 to 5V pins.

```
RPi 5 Physical Pin Layout (top view, pins 1–40)

 [3.3V] [5V  ]   1  2
 [    ] [5V  ]   3  4
 [    ] [GND ]   5  6   ← GND
 [    ] [    ]   7  8
 [    ] [    ]   9  10
 [    ] [    ]  11  12  ← GPIO 18 (BL)
 [    ] [    ]  13  14
 [    ] [    ]  15  16
 [3.3V] [    ]  17  18  ← GPIO 24 (DC)
 [MOSI] [    ]  19  20
 [    ] [RST ] ← GPIO 25
 [    ] [    ]  21  22  ← GPIO 25 (RST)
 [SCLK] [CE0 ]  23  24  ← SPI0 SCLK / CE0
 [    ] [    ]  25  26
```

### Connection Table

| GC9A01 Pin | Wire Colour | RPi 5 GPIO | Physical Pin | Function |
|------------|-------------|------------|--------------|----------|
| `VCC`      | 🔴 Red      | 3.3V Power | **Pin 1**    | Power — 3.3V only |
| `GND`      | ⚫ Black    | Ground     | **Pin 6**    | Ground |
| `DIN`      | 🔵 Cyan     | GPIO 10    | **Pin 19**   | SPI0 MOSI (data) |
| `CLK`      | 🔵 Cyan     | GPIO 11    | **Pin 23**   | SPI0 SCLK (clock) |
| `CS`       | 🔵 Cyan     | GPIO 8     | **Pin 24**   | SPI0 CE0 (chip select) |
| `DC`       | 🟣 Purple   | GPIO 24    | **Pin 18**   | Data / Command select |
| `RST`      | 🟠 Orange   | GPIO 25    | **Pin 22**   | Hardware reset |
| `BL`       | 🟡 Yellow   | GPIO 18    | **Pin 12**   | Backlight enable |

### Wiring Diagram (ASCII)

```
GC9A01                      Raspberry Pi 5
────────                    ──────────────────────────
 VCC  ──────────────────── Pin 1  (3.3V)
 GND  ──────────────────── Pin 6  (GND)
 DIN  ──────────────────── Pin 19 (GPIO 10 / SPI MOSI)
 CLK  ──────────────────── Pin 23 (GPIO 11 / SPI SCLK)
 CS   ──────────────────── Pin 24 (GPIO 8  / SPI CE0)
 DC   ──────────────────── Pin 18 (GPIO 24)
 RST  ──────────────────── Pin 22 (GPIO 25)
 BL   ──────────────────── Pin 12 (GPIO 18)
```

> ⚠️ **Warning:** The GC9A01 is a **3.3V device**. Connecting any pin to 5V will permanently damage the display. RPi 5 GPIO is natively 3.3V so it is safe without level shifters.

---

## Installation

### 1. Enable SPI

```bash
sudo raspi-config
# Navigate: Interface Options → SPI → Yes → OK → Finish
sudo reboot
```

### 2. Install Python dependencies

```bash
pip install spidev lgpio
```

### 3. Copy files to your Pi

```
pixel/
├── gc9a01.py
├── emotions.py
└── your_script.py
```

Both files must be in the **same directory**.

---

## Quick Start

### Test the display alone

```bash
python3 gc9a01.py
```

Cycles through 8 colours then draws shapes. If the display shows colours — everything is working.

### Run the face demo

```bash
python3 emotions.py
```

Starts the animated face at 30fps. Use keyboard to switch emotions.

### Use in your own script

```python
from emotions import EmotionController

face = EmotionController()
face.start()          # initialise hardware, begin animation loop

face.happy()          # show happy face
time.sleep(3)

face.thinking()       # switch to thinking
time.sleep(3)

face.stop()           # shutdown cleanly
```

### Context manager (auto cleanup)

```python
import time
from emotions import EmotionController

with EmotionController() as face:
    face.excited()
    time.sleep(2)
    face.love()
    time.sleep(2)
    # face.stop() called automatically on exit
```

---

## Project Structure

```
pixel/
├── gc9a01.py        Hardware driver — SPI, GPIO, framebuffer, drawing
├── emotions.py      Face controller — emotion logic, animation loop
└── README.md        This file
```

The two files are **intentionally decoupled**:

- `gc9a01.py` knows nothing about emotions or faces
- `emotions.py` knows nothing about SPI registers or GPIO pins — it only calls the public drawing API of `GC9A01`
- You can swap out the display driver (e.g. for a different screen) without touching `emotions.py`
- You can add new emotions without touching `gc9a01.py`

---

## Code Design

### gc9a01.py — Display Driver

```
┌──────────────────────────────────────────────┐
│                  GC9A01                       │
│                                              │
│  begin()   ──► _open_spi()                  │
│                _open_gpio()                  │
│                _hard_reset()                 │
│                _init_sequence()   (50+ cmds) │
│                                              │
│  Drawing API (all write to Framebuffer):     │
│    fill()          fill_rect()               │
│    fill_round_rect() fill_circle()           │
│    draw_circle()   pixel()                   │
│    hline()         vline()                   │
│                                              │
│  flush()   ──► SPI writebytes2(115,200 B)    │
│                                              │
└──────────────────────┬───────────────────────┘
                       │ owns
              ┌────────▼────────┐
              │   Framebuffer   │
              │  bytearray      │
              │  240×240×2 B    │
              │  RGB565         │
              └─────────────────┘
```

**Key design decisions:**

**Framebuffer pattern** — All drawing writes into a `bytearray` in RAM. The screen is only updated when `flush()` is called. This means you can draw many shapes without flickering, then push the complete frame in one SPI call.

**RGB565 format** — Each pixel is 2 bytes. The full framebuffer is `240 × 240 × 2 = 115,200 bytes`. At 40MHz SPI, one flush takes approximately 23ms.

**Single `writebytes2()` call** — The entire framebuffer is sent to the display in one call, not pixel by pixel. This is the key performance difference from naive implementations.

**GPIO chip auto-detection** — RPi 5 uses `gpiochip4` (RP1 chip), earlier Pi models use `gpiochip0`. The driver reads `/proc/device-tree/model` to detect automatically.

```python
# Correct gpio_claim_output signature on RPi 5 lgpio build:
# gpio_claim_output(handle, gpio, level, lFlags)
lgpio.gpio_claim_output(chip, pin, initial_level, 0)
```

**Init sequence** — The GC9A01A requires ~50 register writes in a specific order before it will display anything. The sequence sets gamma correction, frame rate (60Hz), colour format (RGB565), and display inversion.

---

### emotions.py — Emotion Controller

```
┌─────────────────────────────────────────────────────┐
│               EmotionController                      │
│                                                     │
│  Public emotion methods:                            │
│    neutral()  happy()   excited()  curious()        │
│    thinking() bored()   sad()      scared()         │
│    sleeping() love()    angry()    confused()       │
│    laughing() blink()   set_emotion(Emotion)        │
│                                                     │
│  Background thread (_loop):                         │
│    ┌──────────────────────────────────┐             │
│    │  every frame (1/30s):            │             │
│    │    _update(dt)   ─── blink timer │             │
│    │                  ─── pupil wander│             │
│    │    _render_frame()               │             │
│    │    display.flush()               │             │
│    └──────────────────────────────────┘             │
│                                                     │
└──────────────────────┬──────────────────────────────┘
                       │ calls
              ┌────────▼────────┐
              │     GC9A01      │
              │  fill()         │
              │  fill_rect()    │
              │  fill_round_rect│
              │  flush()        │
              └─────────────────┘
```

**Key design decisions:**

**Background thread** — The animation loop runs in a daemon thread started by `start()`. Your main code can change emotions at any time from any thread — the face updates on the next frame automatically.

**Thread safety** — All shared state (`_emotion`, `_do_blink`) is protected by a `threading.Lock`. Emotion changes from your code and reads from the animation thread never conflict.

**Emotion as parameters** — Each emotion is not a separate class or subclass. Instead, a single `_render_frame()` method reads the current emotion and sets eye parameters (`width`, `height`, `lid fraction`, `arch flag`, `offset`, `colour`). This makes adding new emotions trivial — just add an `elif` block.

**Eye anatomy** — Each eye is described by:

```
Parameter      Effect
─────────────────────────────────────────────
top_lid        0.0 = open   1.0 = fully closed from top
happy_arch     True = mask bottom half → creates smile arch
bot_lid        Extra squeeze from below (used for laughing)
angle          Tilt the lid (positive = right side lower → angry)
lw / lh        Eye width / height (scale for excited, scared etc.)
lox / loy      Per-eye X/Y offset (for curious, thinking etc.)
color          RGB565 colour tuple
```

**Blink animation** — A timer fires randomly every 2.5–6 seconds. The blink plays a 3-phase animation (close 100ms → hold 80ms → open 100ms) by driving `top_lid` from 0 → 1 → 0. The `blink()` method can force a blink at any time.

**Pupil wander** — Every 1.5–4 seconds, a new random target offset `(wtx, wty)` is chosen. The actual offset `(wx, wy)` smoothly interpolates toward the target each frame using `alpha = 0.07`. This gives the eyes a natural, organic feel.

**Callback system** — Register listeners with `on_emotion_change(callback)` to get notified when the emotion changes. Useful for logging, audio cues, or driving other hardware.

---

## API Reference

### GC9A01

```python
from gc9a01 import GC9A01, rgb, BLACK, WHITE, CYAN, RED, GREEN, DARK_BG

display = GC9A01(
    pin_dc  = 24,          # DC pin (default 24)
    pin_rst = 25,          # RST pin (default 25)
    pin_bl  = 18,          # Backlight pin (default 18)
    spi_bus = 0,           # SPI bus (default 0)
    spi_dev = 0,           # SPI device (default 0)
    spi_hz  = 40_000_000   # SPI clock speed (default 40MHz)
)

display.begin()            # init hardware — call once at startup
display.cleanup()          # release hardware — call on shutdown

# Colour helper
color = rgb(r, g, b)       # returns (high_byte, low_byte) RGB565 tuple

# Drawing (all operate on internal framebuffer)
display.fill(color)
display.fill_rect(x, y, w, h, color)
display.fill_round_rect(x, y, w, h, radius, color)
display.draw_rect(x, y, w, h, color)
display.fill_circle(cx, cy, r, color)
display.draw_circle(cx, cy, r, color)
display.pixel(x, y, color)
display.hline(x, y, w, color)
display.vline(x, y, h, color)

# Push framebuffer to screen
display.flush()

# Display control
display.backlight(True)    # turn backlight on
display.display_on()
display.display_off()

display.fb                 # direct Framebuffer access
display.width              # 240
display.height             # 240
```

### EmotionController

```python
from emotions import EmotionController, Emotion

face = EmotionController(fps=30)

# Lifecycle
face.start()               # init hardware, start animation thread
face.stop()                # stop animation, clean up hardware

# Emotion methods
face.neutral()
face.happy()
face.excited()
face.curious()
face.thinking()
face.bored()
face.sad()
face.scared()
face.sleeping()
face.love()
face.angry()
face.confused()
face.laughing()

# Utilities
face.blink()                          # one-shot blink
face.set_emotion(Emotion.HAPPY)       # set via enum
face.current                          # property → current Emotion
face.on_emotion_change(callback)      # callback(emotion: Emotion)
face.list_emotions()                  # print all emotions
```

---

## Emotions

| Method | Eyes | Colour |
|--------|------|--------|
| `neutral()` | Normal open | Cyan |
| `happy()` | Arched — bottom half masked | Green-cyan |
| `excited()` | Taller + wider + gentle bounce | Yellow |
| `curious()` | Right eye larger, both shift right | Cyan |
| `thinking()` | Shift up-right, left eye slight squint | Purple |
| `bored()` | Heavy drooping top lids, slow sway | Dim blue |
| `sad()` | 30% top lid, eyes offset down | Deep blue |
| `scared()` | Tall narrow eyes, fast tremble | Red |
| `sleeping()` | Two thin closed bars | Dark blue |
| `love()` | Arched, 10% larger | Pink |
| `angry()` | V-shaped angled lids, inner corners lower | Orange-red |
| `confused()` | Right eye 135% height, left eye 65% | Cyan |
| `laughing()` | Happy arch + squeezed from below | Green-cyan |

---

## Configuration

### SPI Speed

Default is 40MHz. If you see garbled pixels, reduce speed in `gc9a01.py`:

```python
DEFAULT_SPI_HZ = 20_000_000   # try 20MHz for long wires
```

### Eye Gap

Adjust space between eyes in `emotions.py`:

```python
_EYE_GAP = 24    # pixels between eyes (default 24)
```

| Value | Look |
|-------|------|
| `8` | Eyes close together |
| `24` | Standard (default) |
| `40` | Wide-set eyes |

### Frame Rate

```python
face = EmotionController(fps=30)   # default 30fps
face = EmotionController(fps=60)   # smoother, more CPU
face = EmotionController(fps=15)   # lighter on resources
```

### Custom Pins

```python
display = GC9A01(pin_dc=20, pin_rst=21, pin_bl=16)
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `ModuleNotFoundError: spidev` | Not installed | `pip install spidev lgpio` |
| `[Errno 13] Permission denied` on SPI | User not in spi group | `sudo usermod -aG spi $USER` then re-login, or run with `sudo` |
| `Invalid argument` on GPIO | Wrong `gpio_claim_output` arguments | Ensure `lgpio` is up to date: `pip install --upgrade lgpio` |
| Display stays blank | RST or DC pin wrong | Double-check Pin 18 → DC (GPIO 24) and Pin 22 → RST (GPIO 25) |
| Garbled / noise on screen | SPI clock too fast for wires | Reduce `DEFAULT_SPI_HZ` to `20_000_000` |
| Wrong colours (red/blue swapped) | MADCTL colour order | In `gc9a01.py` change `_cd(self._MADCTL, 0x08)` to `0x00` |
| Inverted colours | Display inversion setting | In `gc9a01.py` swap `_INVON` for `_INVOFF` |
| Backlight off | BL pin not connected | Connect BL directly to 3.3V to test |
| `gpiochip4` not found | Not a Pi 5 / old kernel | The driver falls back automatically to `gpiochip0` |
| Face animation stutters | Frame time too long | Reduce `fps` or reduce eye size constants |

### Verify SPI is enabled

```bash
ls /dev/spi*
# Should show: /dev/spidev0.0  /dev/spidev0.1
```

### Check GPIO chip

```bash
gpiodetect
# RPi 5 should show: gpiochip4 [pinctrl-rp1] (54 lines)
```

### Test display only (no face)

```bash
python3 gc9a01.py
```

---

## Data Flow

```
Your code                 emotions.py              gc9a01.py
──────────                ───────────              ─────────
face.happy()  ──────────► _emotion = HAPPY
                                │
              Background thread (30fps):
                          _update(dt)
                           ├─ blink timer
                           └─ pupil wander
                          _render_frame()
                           ├─ display.fill()  ──► Framebuffer (RAM)
                           ├─ display.fill_round_rect()
                           └─ display.fill_rect()
                          display.flush()    ──► SPI writebytes2()
                                                      │
                                                 GC9A01 display
                                                 240×240 pixels
```

One `flush()` pushes **115,200 bytes** over SPI at 40MHz — approximately **23ms per frame**. CPU is fully occupied during drawing, and the SPI transfer ties up the SPI bus but not the CPU in a meaningful way at this scale.

---

## License

MIT — free to use, modify, and distribute.
