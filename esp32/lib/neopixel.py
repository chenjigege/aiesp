# WS2812 driver using machine.bitstream (ESP32-S3 native)
from machine import Pin, bitstream

class NeoPixel:
    ORDER = (1, 0, 2, 3)  # GRB order

    def __init__(self, pin, n, bpp=3, timing=1):
        self.n = n
        self.bpp = bpp
        self.buf = bytearray(n * bpp)
        if isinstance(pin, Pin):
            self.pin = pin
        else:
            self.pin = Pin(pin, Pin.OUT)
        self._timing = (350, 800, 700, 600)

    def __len__(self):
        return self.n

    def __setitem__(self, index, val):
        offset = index * self.bpp
        for i in range(self.bpp):
            self.buf[offset + self.ORDER[i]] = val[i]

    def __getitem__(self, index):
        offset = index * self.bpp
        return tuple(self.buf[offset + self.ORDER[i]] for i in range(self.bpp))

    def fill(self, color):
        for i in range(self.n):
            self[i] = color

    def write(self):
        bitstream(self.pin, 0, self._timing, self.buf)
