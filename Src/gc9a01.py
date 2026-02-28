#!/usr/bin/env python3
"""
gc9a01.py — GC9A01 240x240 Round TFT Display Driver
=====================================================
Raspberry Pi 5 · spidev + lgpio

Wiring:
  GC9A01 VCC  → 3.3V     (Pin 1)
  GC9A01 GND  → GND      (Pin 6)
  GC9A01 DIN  → GPIO 10  (Pin 19) SPI0 MOSI
  GC9A01 CLK  → GPIO 11  (Pin 23) SPI0 SCLK
  GC9A01 CS   → GPIO 8   (Pin 24) SPI0 CE0
  GC9A01 DC   → GPIO 24  (Pin 18)
  GC9A01 RST  → GPIO 25  (Pin 22)
  GC9A01 BL   → GPIO 18  (Pin 12)

Install:
  pip install spidev lgpio
  sudo raspi-config → Interface Options → SPI → Enable

Usage:
  from gc9a01 import GC9A01, rgb

  display = GC9A01()
  display.begin()

  display.fill(rgb(0, 0, 0))          # clear to black
  display.fill_rect(10, 10, 50, 50, rgb(255, 0, 0))
  display.fill_round_rect(80, 80, 60, 40, 10, rgb(0, 255, 0))
  display.flush()                     # push to screen

  display.cleanup()
"""

import time
import spidev
import lgpio


# ─────────────────────────────────────────────────────────────────────
# Display geometry
# ─────────────────────────────────────────────────────────────────────
WIDTH  = 240
HEIGHT = 240


# ─────────────────────────────────────────────────────────────────────
# Default pin config (change here or pass to GC9A01 constructor)
# ─────────────────────────────────────────────────────────────────────
DEFAULT_PIN_DC  = 24
DEFAULT_PIN_RST = 25
DEFAULT_PIN_BL  = 18
DEFAULT_SPI_BUS = 0
DEFAULT_SPI_DEV = 0
DEFAULT_SPI_HZ  = 40_000_000   # 40 MHz — safe for most modules


# ─────────────────────────────────────────────────────────────────────
# Colour helpers
# ─────────────────────────────────────────────────────────────────────
def rgb(r: int, g: int, b: int) -> tuple:
    """
    Pack 8-bit R, G, B into a RGB565 (high_byte, low_byte) tuple.
    This is the format expected by all drawing methods.

    Example:
        RED   = rgb(255, 0,   0)
        GREEN = rgb(0,   255, 0)
        CYAN  = rgb(56,  216, 255)
    """
    c = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    return (c >> 8) & 0xFF, c & 0xFF


# Predefined colours for convenience
BLACK   = rgb(0,   0,   0)
WHITE   = rgb(255, 255, 255)
RED     = rgb(255, 0,   0)
GREEN   = rgb(0,   255, 0)
BLUE    = rgb(0,   0,   255)
CYAN    = rgb(0,   255, 255)
YELLOW  = rgb(255, 255, 0)
MAGENTA = rgb(255, 0,   255)
ORANGE  = rgb(255, 165, 0)
DARK_BG = rgb(4,   4,   14)   # PIXEL's screen background


# ─────────────────────────────────────────────────────────────────────
# Framebuffer
# ─────────────────────────────────────────────────────────────────────
class Framebuffer:
    """
    240x240 RGB565 back buffer.
    Draw into this then call GC9A01.flush() to push to screen.
    All drawing is CPU-side; flush() sends the whole buffer via SPI.
    """

    def __init__(self):
        self._buf = bytearray(WIDTH * HEIGHT * 2)

    # ── Bulk fill ─────────────────────────────────────────────────
    def fill(self, color: tuple = DARK_BG):
        """Fill the entire framebuffer with one colour."""
        h, lo = color
        self._buf[:] = bytes([h, lo]) * (WIDTH * HEIGHT)

    # ── Primitives ────────────────────────────────────────────────
    def fill_rect(self, x: int, y: int, w: int, h: int, color: tuple):
        """Fill a solid rectangle."""
        hi, lo = color
        x1 = max(x, 0);    y1 = max(y, 0)
        x2 = min(x + w, WIDTH); y2 = min(y + h, HEIGHT)
        if x1 >= x2 or y1 >= y2:
            return
        for row in range(y1, y2):
            base = (row * WIDTH + x1) * 2
            for col in range(x2 - x1):
                self._buf[base + col * 2]     = hi
                self._buf[base + col * 2 + 1] = lo

    def hline(self, x: int, y: int, w: int, color: tuple):
        """Draw a horizontal line."""
        self.fill_rect(x, y, w, 1, color)

    def vline(self, x: int, y: int, h: int, color: tuple):
        """Draw a vertical line."""
        self.fill_rect(x, y, 1, h, color)

    def pixel(self, x: int, y: int, color: tuple):
        """Set a single pixel."""
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:
            hi, lo = color
            idx = (y * WIDTH + x) * 2
            self._buf[idx] = hi;  self._buf[idx + 1] = lo

    def fill_round_rect(self, x: int, y: int, w: int, h: int,
                        r: int, color: tuple):
        """Fill a rounded rectangle with corner radius r."""
        # Body
        self.fill_rect(x + r, y,     w - 2 * r, h,       color)
        self.fill_rect(x,     y + r, w,         h - 2*r, color)
        # Four quarter-circle corners
        self._fill_corner(x + r,         y + r,         r, color, tl=True)
        self._fill_corner(x + w - r - 1, y + r,         r, color, tr=True)
        self._fill_corner(x + r,         y + h - r - 1, r, color, bl=True)
        self._fill_corner(x + w - r - 1, y + h - r - 1, r, color, br=True)

    def draw_rect(self, x: int, y: int, w: int, h: int, color: tuple):
        """Draw a hollow rectangle outline."""
        self.hline(x,       y,         w, color)
        self.hline(x,       y + h - 1, w, color)
        self.vline(x,       y,         h, color)
        self.vline(x + w - 1, y,       h, color)

    def draw_circle(self, cx: int, cy: int, r: int, color: tuple):
        """Draw a hollow circle outline."""
        x, y, d = 0, r, 1 - r
        while x <= y:
            for dx, dy in [(x,y),(y,x),(-x,y),(-y,x),(x,-y),(y,-x),(-x,-y),(-y,-x)]:
                self.pixel(cx + dx, cy + dy, color)
            d += 2*x + 3 if d < 0 else 2*(x - y) + 5
            if d >= 0:
                y -= 1
            x += 1

    def fill_circle(self, cx: int, cy: int, r: int, color: tuple):
        """Fill a solid circle."""
        for dy in range(-r, r + 1):
            dx = int((r * r - dy * dy) ** 0.5)
            self.hline(cx - dx, cy + dy, 2 * dx + 1, color)

    # ── Raw buffer access ─────────────────────────────────────────
    def data(self) -> bytearray:
        """Return the raw bytearray for SPI transfer."""
        return self._buf

    # ── Private corner helper ─────────────────────────────────────
    def _fill_corner(self, cx, cy, r, color,
                     tl=False, tr=False, bl=False, br=False):
        x, yc, d = 0, r, 1 - r
        while x <= yc:
            if tl:
                self.hline(cx - yc, cy - x,  yc + 1, color)
                self.hline(cx - x,  cy - yc,  x + 1, color)
            if tr:
                self.hline(cx,      cy - x,  yc + 1, color)
                self.hline(cx,      cy - yc,  x + 1, color)
            if bl:
                self.hline(cx - yc, cy + x,  yc + 1, color)
                self.hline(cx - x,  cy + yc,  x + 1, color)
            if br:
                self.hline(cx,      cy + x,  yc + 1, color)
                self.hline(cx,      cy + yc,  x + 1, color)
            if d < 0:
                d += 2 * x + 3
            else:
                d += 2 * (x - yc) + 5
                yc -= 1
            x += 1


# ─────────────────────────────────────────────────────────────────────
# GC9A01 Driver
# ─────────────────────────────────────────────────────────────────────
class GC9A01:
    """
    GC9A01 240x240 round TFT display driver.

    Public API
    ----------
    Lifecycle:
        begin()           — init SPI, GPIO, display. Call once at startup.
        cleanup()         — release all hardware resources.

    Drawing (all operate on the internal framebuffer):
        fill(color)                       — fill entire screen
        fill_rect(x, y, w, h, color)      — filled rectangle
        fill_round_rect(x, y, w, h, r, c) — filled rounded rectangle
        draw_rect(x, y, w, h, color)      — hollow rectangle
        fill_circle(cx, cy, r, color)     — filled circle
        draw_circle(cx, cy, r, color)     — hollow circle
        pixel(x, y, color)                — single pixel
        hline(x, y, w, color)             — horizontal line
        vline(x, y, h, color)             — vertical line

    Output:
        flush()           — push framebuffer to display via SPI

    Display control:
        backlight(on)     — turn backlight on/off
        display_on()      — wake display
        display_off()     — blank display (keeps framebuffer)

    Direct framebuffer access:
        fb                — property: returns the Framebuffer object
    """

    # ── GC9A01 command bytes ──────────────────────────────────────
    _SWRESET = 0x01
    _SLPOUT  = 0x11
    _INVON   = 0x21
    _DISPOFF = 0x28
    _DISPON  = 0x29
    _CASET   = 0x2A
    _RASET   = 0x2B
    _RAMWR   = 0x2C
    _MADCTL  = 0x36
    _COLMOD  = 0x3A
    _TEOFF   = 0x34
    _INTREN1 = 0xFE
    _INTREN2 = 0xEF

    def __init__(self,
                 pin_dc:  int = DEFAULT_PIN_DC,
                 pin_rst: int = DEFAULT_PIN_RST,
                 pin_bl:  int = DEFAULT_PIN_BL,
                 spi_bus: int = DEFAULT_SPI_BUS,
                 spi_dev: int = DEFAULT_SPI_DEV,
                 spi_hz:  int = DEFAULT_SPI_HZ):
        """
        Create a GC9A01 driver instance.

        All parameters are optional — defaults match the standard PIXEL wiring.

        Args:
            pin_dc:  GPIO pin for Data/Command select     (default 24)
            pin_rst: GPIO pin for hardware reset          (default 25)
            pin_bl:  GPIO pin for backlight               (default 18)
            spi_bus: SPI bus number                       (default 0)
            spi_dev: SPI device / chip-select number      (default 0)
            spi_hz:  SPI clock speed in Hz                (default 40MHz)
        """
        self._pin_dc  = pin_dc
        self._pin_rst = pin_rst
        self._pin_bl  = pin_bl
        self._spi_bus = spi_bus
        self._spi_dev = spi_dev
        self._spi_hz  = spi_hz

        self._spi  = None
        self._chip = None       # lgpio chip handle
        self._fb   = Framebuffer()

    # ══════════════════════════════════════════════════════════════
    # PUBLIC API — Lifecycle
    # ══════════════════════════════════════════════════════════════

    def begin(self):
        """
        Initialise SPI bus, GPIO pins, and the GC9A01 display.
        Must be called once before any drawing or flush().
        """
        self._open_spi()
        self._open_gpio()
        self._hard_reset()
        self._init_sequence()
        self._fb.fill(DARK_BG)
        self.flush()
        print("[GC9A01] Ready ✓")

    def cleanup(self):
        """Release SPI and GPIO resources. Call on shutdown."""
        try:
            self.display_off()
            self.backlight(False)
        except Exception:
            pass
        if self._spi:
            self._spi.close()
            self._spi = None
        if self._chip is not None:
            lgpio.gpiochip_close(self._chip)
            self._chip = None
        print("[GC9A01] Cleaned up")

    # ══════════════════════════════════════════════════════════════
    # PUBLIC API — Drawing (framebuffer operations)
    # ══════════════════════════════════════════════════════════════

    def fill(self, color: tuple = DARK_BG):
        """Fill the entire screen with a colour."""
        self._fb.fill(color)

    def fill_rect(self, x: int, y: int, w: int, h: int, color: tuple):
        """Draw a filled rectangle."""
        self._fb.fill_rect(x, y, w, h, color)

    def fill_round_rect(self, x: int, y: int, w: int, h: int,
                        r: int, color: tuple):
        """Draw a filled rounded rectangle with corner radius r."""
        self._fb.fill_round_rect(x, y, w, h, r, color)

    def draw_rect(self, x: int, y: int, w: int, h: int, color: tuple):
        """Draw a hollow rectangle outline."""
        self._fb.draw_rect(x, y, w, h, color)

    def fill_circle(self, cx: int, cy: int, r: int, color: tuple):
        """Draw a filled circle."""
        self._fb.fill_circle(cx, cy, r, color)

    def draw_circle(self, cx: int, cy: int, r: int, color: tuple):
        """Draw a hollow circle outline."""
        self._fb.draw_circle(cx, cy, r, color)

    def pixel(self, x: int, y: int, color: tuple):
        """Set a single pixel."""
        self._fb.pixel(x, y, color)

    def hline(self, x: int, y: int, w: int, color: tuple):
        """Draw a horizontal line."""
        self._fb.hline(x, y, w, color)

    def vline(self, x: int, y: int, h: int, color: tuple):
        """Draw a vertical line."""
        self._fb.vline(x, y, h, color)

    # ══════════════════════════════════════════════════════════════
    # PUBLIC API — Output & display control
    # ══════════════════════════════════════════════════════════════

    def flush(self):
        """
        Push the entire framebuffer to the display via SPI.
        Call this after all drawing is done for a frame.
        """
        self._cmd(self._CASET)
        self._dat([0x00, 0x00, 0x00, 0xEF])   # column 0–239
        self._cmd(self._RASET)
        self._dat([0x00, 0x00, 0x00, 0xEF])   # row 0–239
        self._cmd(self._RAMWR)
        self._spi.writebytes2(self._fb.data())

    def backlight(self, on: bool):
        """Turn the backlight on (True) or off (False)."""
        lgpio.gpio_write(self._chip, self._pin_bl, 1 if on else 0)

    def display_on(self):
        """Wake the display from sleep / blank state."""
        self._cmd(self._DISPON)

    def display_off(self):
        """Blank the display (framebuffer is preserved)."""
        self._cmd(self._DISPOFF)

    @property
    def fb(self) -> Framebuffer:
        """Direct access to the Framebuffer object."""
        return self._fb

    @property
    def width(self) -> int:
        return WIDTH

    @property
    def height(self) -> int:
        return HEIGHT

    # ══════════════════════════════════════════════════════════════
    # PRIVATE — Hardware setup
    # ══════════════════════════════════════════════════════════════

    def _open_spi(self):
        self._spi = spidev.SpiDev()
        self._spi.open(self._spi_bus, self._spi_dev)
        self._spi.max_speed_hz  = self._spi_hz
        self._spi.mode          = 0      # CPOL=0, CPHA=0
        self._spi.bits_per_word = 8
        self._spi.no_cs         = False
        self._spi.lsbfirst      = False
        print(f"[GC9A01] SPI bus={self._spi_bus} dev={self._spi_dev} "
              f"speed={self._spi_hz // 1_000_000}MHz")

    def _open_gpio(self):
        chip = self._detect_gpio_chip()
        print(f"[GC9A01] GPIO chip={chip}  DC={self._pin_dc}  "
              f"RST={self._pin_rst}  BL={self._pin_bl}")
        self._chip = lgpio.gpiochip_open(chip)
        # gpio_claim_output(handle, gpio, level, lFlags)
        for pin, level in [(self._pin_dc,  1),
                           (self._pin_rst, 1),
                           (self._pin_bl,  0)]:
            try:
                lgpio.gpio_claim_output(self._chip, pin, level, 0)
            except Exception:
                lgpio.gpio_free(self._chip, pin)
                lgpio.gpio_claim_output(self._chip, pin, level, 0)

    def _detect_gpio_chip(self) -> int:
        """RPi 5 uses gpiochip4; earlier models use gpiochip0."""
        try:
            with open("/proc/device-tree/model") as f:
                model = f.read()
            if "Raspberry Pi 5" in model:
                print(f"[GC9A01] Detected: {model.strip()}")
                return 4
        except Exception:
            pass
        for n in (4, 0):
            try:
                h = lgpio.gpiochip_open(n)
                lgpio.gpiochip_close(h)
                return n
            except Exception:
                pass
        return 0

    def _hard_reset(self):
        lgpio.gpio_write(self._chip, self._pin_rst, 1); time.sleep(0.010)
        lgpio.gpio_write(self._chip, self._pin_rst, 0); time.sleep(0.020)
        lgpio.gpio_write(self._chip, self._pin_rst, 1); time.sleep(0.120)

    # ── Low-level SPI ─────────────────────────────────────────────
    def _cmd(self, c: int):
        """Send one command byte (DC low)."""
        lgpio.gpio_write(self._chip, self._pin_dc, 0)
        self._spi.writebytes([c])
        lgpio.gpio_write(self._chip, self._pin_dc, 1)

    def _dat(self, data):
        """Send data bytes (DC stays high)."""
        if isinstance(data, int):
            self._spi.writebytes([data])
        else:
            self._spi.writebytes2(data)

    def _cd(self, cmd: int, *args):
        """Send command followed by data bytes."""
        self._cmd(cmd)
        if args:
            self._dat(list(args))

    # ══════════════════════════════════════════════════════════════
    # PRIVATE — Full GC9A01A init sequence
    # ══════════════════════════════════════════════════════════════

    def _init_sequence(self):
        print("[GC9A01] Running init sequence...")

        self._cmd(self._INTREN1)     # Enable inter-register commands
        self._cmd(self._INTREN2)

        # Undocumented tuning registers (manufacturer sample)
        self._cd(0xEB, 0x14)
        self._cd(0x84, 0x40);  self._cd(0x85, 0xFF);  self._cd(0x86, 0xFF)
        self._cd(0x87, 0xFF);  self._cd(0x88, 0x0A);  self._cd(0x89, 0x21)
        self._cd(0x8A, 0x00);  self._cd(0x8B, 0x80);  self._cd(0x8C, 0x01)
        self._cd(0x8D, 0x01);  self._cd(0x8E, 0xFF);  self._cd(0x8F, 0xFF)

        # Display function control
        self._cd(0xB6, 0x00, 0x20)

        # Memory access control — BGR colour order, normal portrait
        self._cd(self._MADCTL, 0x08)

        # Interface pixel format — 16-bit RGB565
        self._cd(self._COLMOD, 0x55)

        # Porch / gate / power settings
        self._cd(0x90, 0x08, 0x08, 0x08, 0x08)
        self._cd(0xBD, 0x06);  self._cd(0xBC, 0x00)
        self._cd(0xFF, 0x60, 0x01, 0x04)
        self._cd(0xC3, 0x13);  self._cd(0xC4, 0x13);  self._cd(0xC9, 0x22)
        self._cd(0xBE, 0x11);  self._cd(0xE1, 0x10, 0x0E)
        self._cd(0xDF, 0x21, 0x0C, 0x02)

        # Gamma correction (positive + negative pairs)
        self._cd(0xF0, 0x45, 0x09, 0x08, 0x08, 0x26, 0x2A)
        self._cd(0xF1, 0x43, 0x70, 0x72, 0x36, 0x37, 0x6F)
        self._cd(0xF2, 0x45, 0x09, 0x08, 0x08, 0x26, 0x2A)
        self._cd(0xF3, 0x43, 0x70, 0x72, 0x36, 0x37, 0x6F)

        # Frame rate / timing
        self._cd(0xED, 0x1B, 0x0B)
        self._cd(0xAE, 0x77);  self._cd(0xCD, 0x63)
        self._cd(0x70, 0x07, 0x07, 0x04, 0x0E, 0x0F, 0x09, 0x07, 0x08, 0x03)
        self._cd(0xE8, 0x34)   # 60Hz frame rate

        self._cd(0x62, 0x18,0x0D,0x71,0xED,0x70,0x70, 0x18,0x0F,0x71,0xEF,0x70,0x70)
        self._cd(0x63, 0x18,0x11,0x71,0xF1,0x70,0x70, 0x18,0x13,0x71,0xF3,0x70,0x70)
        self._cd(0x64, 0x28,0x29,0xF1,0x01,0xF1,0x00,0x07)
        self._cd(0x66, 0x3C,0x00,0xCD,0x67,0x45,0x45,0x10,0x00,0x00,0x00)
        self._cd(0x67, 0x00,0x3C,0x00,0x00,0x00,0x01,0x54,0x10,0x32,0x98)
        self._cd(0x74, 0x10,0x85,0x80,0x00,0x00,0x4E,0x00)
        self._cd(0x98, 0x3E, 0x07)

        self._cmd(self._TEOFF)      # Tearing effect off
        self._cmd(self._INVON)      # Colour inversion on (required)
        self._cmd(self._SLPOUT);  time.sleep(0.120)   # Sleep out
        self._cmd(self._DISPON);  time.sleep(0.020)   # Display on

        lgpio.gpio_write(self._chip, self._pin_bl, 1)  # Backlight on
        print("[GC9A01] Init sequence complete")


# ─────────────────────────────────────────────────────────────────────
# Quick test — run this file directly to test the display
# ─────────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    import sys

    print("GC9A01 Display Test")
    print("Cycling through colours...\n")

    display = GC9A01()

    try:
        display.begin()
    except Exception as e:
        print(f"[ERROR] {e}")
        print("Check: SPI enabled? Wiring correct? Run with sudo?")
        sys.exit(1)

    colors = [
        ("BLACK",   BLACK),
        ("RED",     RED),
        ("GREEN",   GREEN),
        ("BLUE",    BLUE),
        ("CYAN",    CYAN),
        ("YELLOW",  YELLOW),
        ("MAGENTA", MAGENTA),
        ("WHITE",   WHITE),
    ]

    for name, color in colors:
        print(f"  {name}")
        display.fill(color)
        display.flush()
        time.sleep(0.8)

    # Draw some shapes
    display.fill(DARK_BG)
    display.fill_circle(120, 120, 60, CYAN)
    display.fill_round_rect(80, 80, 80, 80, 16, rgb(255, 80, 0))
    display.fill_rect(100, 100, 40, 40, WHITE)
    display.flush()
    print("\n  Shapes drawn!")
    time.sleep(2)

    display.cleanup()
    print("\nTest complete.")
