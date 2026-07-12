"""
NES 控制器 (标准手柄)
按键状态由外部设置，控制器只负责移位寄存器逻辑。
"""


class Controller:
    """NES 标准控制器"""

    def __init__(self):
        # buttons[0..7] = A, B, Select, Start, Up, Down, Left, Right
        self.buttons = [False] * 8
        self.shift_reg = 0
        self.strobe = False

    def write(self, value):
        """写入 $4016（选通信号）"""
        self.strobe = bool(value & 1)
        if self.strobe:
            self._latch()

    def read(self):
        """读取 $4016/$4017"""
        if self.strobe:
            return 0x40 | (1 if self.buttons[0] else 0)

        result = 0x40 | (self.shift_reg & 1)
        self.shift_reg >>= 1
        self.shift_reg |= 0x80
        return result

    def _latch(self):
        """锁存当前按键状态"""
        self.shift_reg = 0
        for i in range(8):
            self.shift_reg |= (1 if self.buttons[i] else 0) << i
