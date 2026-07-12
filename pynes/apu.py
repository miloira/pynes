"""
NES APU (Audio Processing Unit) - 完整实现
支持 2x Pulse, Triangle, Noise, DMC 通道
使用 sounddevice 回调流输出音频
"""
import numpy as np


# 长度计数器查找表
LENGTH_TABLE = [
    10, 254, 20, 2, 40, 4, 80, 6, 160, 8, 60, 10, 14, 12, 26, 14,
    12, 16, 24, 18, 48, 20, 96, 22, 192, 24, 72, 26, 16, 28, 32, 30
]

# Duty cycle 波形表 (Pulse)
DUTY_TABLE = [
    [0, 1, 0, 0, 0, 0, 0, 0],  # 12.5%
    [0, 1, 1, 0, 0, 0, 0, 0],  # 25%
    [0, 1, 1, 1, 1, 0, 0, 0],  # 50%
    [1, 0, 0, 1, 1, 1, 1, 1],  # 75% (inverted 25%)
]

# Triangle 波形表
TRIANGLE_TABLE = [
    15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0,
    0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15,
]

# Noise 周期表 (NTSC)
NOISE_TABLE = [
    4, 8, 16, 32, 64, 96, 128, 160, 202, 254, 380, 508, 762, 1016, 2034, 4068
]

# DMC 频率表 (NTSC)
DMC_TABLE = [
    428, 380, 340, 320, 286, 254, 226, 214, 190, 160, 142, 128, 106, 84, 72, 54
]


class Pulse:
    """脉冲波通道"""

    def __init__(self):
        self.enabled = False
        self.length_counter = 0
        self.timer = 0
        self.timer_period = 0
        self.duty_mode = 0
        self.duty_pos = 0

        # Envelope
        self.envelope_enabled = False
        self.envelope_loop = False
        self.envelope_start = False
        self.envelope_period = 0
        self.envelope_value = 0
        self.envelope_volume = 0
        self.constant_volume = 0

        # Sweep
        self.sweep_enabled = False
        self.sweep_period = 0
        self.sweep_negate = False
        self.sweep_shift = 0
        self.sweep_reload = False
        self.sweep_value = 0
        self.sweep_channel = 0  # 0=pulse1, 1=pulse2

        # Length halt
        self.length_halt = False

    def write_reg(self, reg, value):
        if reg == 0:  # $4000/$4004
            self.duty_mode = (value >> 6) & 3
            self.length_halt = bool(value & 0x20)
            self.envelope_loop = bool(value & 0x20)
            self.envelope_enabled = not bool(value & 0x10)
            self.envelope_period = value & 0x0F
            self.constant_volume = value & 0x0F
        elif reg == 1:  # $4001/$4005
            self.sweep_enabled = bool(value & 0x80)
            self.sweep_period = (value >> 4) & 7
            self.sweep_negate = bool(value & 0x08)
            self.sweep_shift = value & 0x07
            self.sweep_reload = True
        elif reg == 2:  # $4002/$4006
            self.timer_period = (self.timer_period & 0x700) | value
        elif reg == 3:  # $4003/$4007
            self.timer_period = (self.timer_period & 0x0FF) | ((value & 0x07) << 8)
            if self.enabled:
                self.length_counter = LENGTH_TABLE[value >> 3]
            self.envelope_start = True
            self.duty_pos = 0

    def clock_timer(self):
        if self.timer == 0:
            self.timer = self.timer_period
            self.duty_pos = (self.duty_pos + 1) & 7
        else:
            self.timer -= 1

    def clock_envelope(self):
        if self.envelope_start:
            self.envelope_start = False
            self.envelope_value = 15
            self.envelope_volume = self.envelope_period
        else:
            if self.envelope_volume > 0:
                self.envelope_volume -= 1
            else:
                self.envelope_volume = self.envelope_period
                if self.envelope_value > 0:
                    self.envelope_value -= 1
                elif self.envelope_loop:
                    self.envelope_value = 15

    def clock_length(self):
        if not self.length_halt and self.length_counter > 0:
            self.length_counter -= 1

    def clock_sweep(self):
        delta = self.timer_period >> self.sweep_shift
        if self.sweep_negate:
            delta = -delta - (1 - self.sweep_channel)

        target = self.timer_period + delta

        if self.sweep_value == 0 and self.sweep_enabled and self.sweep_shift > 0:
            if self.timer_period >= 8 and target <= 0x7FF:
                self.timer_period = target

        if self.sweep_value == 0 or self.sweep_reload:
            self.sweep_value = self.sweep_period
            self.sweep_reload = False
        else:
            self.sweep_value -= 1

    def output(self):
        if not self.enabled:
            return 0
        if self.length_counter == 0:
            return 0
        if self.timer_period < 8:
            return 0
        # Sweep target 超范围也静音
        delta = self.timer_period >> self.sweep_shift
        if not self.sweep_negate:
            if self.timer_period + delta > 0x7FF:
                return 0
        if DUTY_TABLE[self.duty_mode][self.duty_pos] == 0:
            return 0
        if self.envelope_enabled:
            return self.envelope_value
        return self.constant_volume


class Triangle:
    """三角波通道"""

    def __init__(self):
        self.enabled = False
        self.length_counter = 0
        self.timer = 0
        self.timer_period = 0
        self.pos = 0

        # Linear counter
        self.linear_counter = 0
        self.linear_period = 0
        self.linear_reload = False
        self.length_halt = False  # also controls linear counter

    def write_reg(self, reg, value):
        if reg == 0:  # $4008
            self.length_halt = bool(value & 0x80)
            self.linear_period = value & 0x7F
        elif reg == 2:  # $400A
            self.timer_period = (self.timer_period & 0x700) | value
        elif reg == 3:  # $400B
            self.timer_period = (self.timer_period & 0x0FF) | ((value & 0x07) << 8)
            if self.enabled:
                self.length_counter = LENGTH_TABLE[value >> 3]
            self.linear_reload = True

    def clock_timer(self):
        if self.timer == 0:
            self.timer = self.timer_period
            if self.length_counter > 0 and self.linear_counter > 0:
                self.pos = (self.pos + 1) & 31
        else:
            self.timer -= 1

    def clock_linear(self):
        if self.linear_reload:
            self.linear_counter = self.linear_period
        elif self.linear_counter > 0:
            self.linear_counter -= 1
        if not self.length_halt:
            self.linear_reload = False

    def clock_length(self):
        if not self.length_halt and self.length_counter > 0:
            self.length_counter -= 1

    def output(self):
        if not self.enabled:
            return 0
        if self.length_counter == 0:
            return 0
        if self.linear_counter == 0:
            return 0
        if self.timer_period < 2:
            return 7  # 超高频静音（输出中间值）
        return TRIANGLE_TABLE[self.pos]


class Noise:
    """噪声通道"""

    def __init__(self):
        self.enabled = False
        self.length_counter = 0
        self.timer = 0
        self.timer_period = 0
        self.mode = False  # short mode
        self.shift_reg = 1  # 15-bit LFSR

        # Envelope
        self.envelope_enabled = False
        self.envelope_loop = False
        self.envelope_start = False
        self.envelope_period = 0
        self.envelope_value = 0
        self.envelope_volume = 0
        self.constant_volume = 0
        self.length_halt = False

    def write_reg(self, reg, value):
        if reg == 0:  # $400C
            self.length_halt = bool(value & 0x20)
            self.envelope_loop = bool(value & 0x20)
            self.envelope_enabled = not bool(value & 0x10)
            self.envelope_period = value & 0x0F
            self.constant_volume = value & 0x0F
        elif reg == 2:  # $400E
            self.mode = bool(value & 0x80)
            self.timer_period = NOISE_TABLE[value & 0x0F]
        elif reg == 3:  # $400F
            if self.enabled:
                self.length_counter = LENGTH_TABLE[value >> 3]
            self.envelope_start = True

    def clock_timer(self):
        if self.timer == 0:
            self.timer = self.timer_period
            # LFSR
            if self.mode:
                feedback = (self.shift_reg & 1) ^ ((self.shift_reg >> 6) & 1)
            else:
                feedback = (self.shift_reg & 1) ^ ((self.shift_reg >> 1) & 1)
            self.shift_reg = (self.shift_reg >> 1) | (feedback << 14)
        else:
            self.timer -= 1

    def clock_envelope(self):
        if self.envelope_start:
            self.envelope_start = False
            self.envelope_value = 15
            self.envelope_volume = self.envelope_period
        else:
            if self.envelope_volume > 0:
                self.envelope_volume -= 1
            else:
                self.envelope_volume = self.envelope_period
                if self.envelope_value > 0:
                    self.envelope_value -= 1
                elif self.envelope_loop:
                    self.envelope_value = 15

    def clock_length(self):
        if not self.length_halt and self.length_counter > 0:
            self.length_counter -= 1

    def output(self):
        if not self.enabled:
            return 0
        if self.length_counter == 0:
            return 0
        if self.shift_reg & 1:
            return 0
        if self.envelope_enabled:
            return self.envelope_value
        return self.constant_volume


class DMC:
    """Delta Modulation Channel"""

    def __init__(self):
        self.enabled = False
        self.irq_enabled = False
        self.loop = False
        self.timer = 0
        self.timer_period = 0
        self.output_level = 0

        # 采样
        self.sample_addr = 0xC000
        self.sample_length = 0
        self.current_addr = 0
        self.bytes_remaining = 0
        self.sample_buffer = 0
        self.sample_buffer_empty = True
        self.shift_reg = 0
        self.bits_remaining = 0

    def write_reg(self, reg, value, bus=None):
        if reg == 0:  # $4010
            self.irq_enabled = bool(value & 0x80)
            self.loop = bool(value & 0x40)
            self.timer_period = DMC_TABLE[value & 0x0F]
        elif reg == 1:  # $4011
            self.output_level = value & 0x7F
        elif reg == 2:  # $4012
            self.sample_addr = 0xC000 | (value << 6)
        elif reg == 3:  # $4013
            self.sample_length = (value << 4) | 1

    def restart(self):
        self.current_addr = self.sample_addr
        self.bytes_remaining = self.sample_length

    def clock_timer(self, bus):
        if self.timer == 0:
            self.timer = self.timer_period

            if not self.sample_buffer_empty:
                if self.shift_reg & 1:
                    if self.output_level <= 125:
                        self.output_level += 2
                else:
                    if self.output_level >= 2:
                        self.output_level -= 2
                self.shift_reg >>= 1
                self.bits_remaining -= 1

                if self.bits_remaining == 0:
                    self.sample_buffer_empty = True

            # 需要新采样
            if self.sample_buffer_empty and self.bytes_remaining > 0:
                # 读取采样字节
                if bus:
                    self.sample_buffer = bus.cpu_read(self.current_addr)
                    self.sample_buffer_empty = False
                    self.shift_reg = self.sample_buffer
                    self.bits_remaining = 8
                    self.current_addr = (self.current_addr + 1) | 0x8000
                    if self.current_addr > 0xFFFF:
                        self.current_addr = 0x8000
                    self.bytes_remaining -= 1
                    if self.bytes_remaining == 0 and self.loop:
                        self.restart()
        else:
            self.timer -= 1

    def output(self):
        return self.output_level


class APU:
    """NES APU - 使用 sounddevice 回调流输出音频"""

    SAMPLE_RATE = 44100
    CPU_FREQ = 1789773

    def __init__(self, bus):
        self.bus = bus

        # 通道
        self.pulse1 = Pulse()
        self.pulse1.sweep_channel = 0
        self.pulse2 = Pulse()
        self.pulse2.sweep_channel = 1
        self.triangle = Triangle()
        self.noise = Noise()
        self.dmc = DMC()

        # 帧计数器
        self.frame_mode = 0
        self.frame_irq_inhibit = False
        self.frame_step = 0
        self.frame_value = 0

        # 采样时钟
        self.cpu_cycles = 0
        self.sample_counter = 0.0
        self.sample_step = self.CPU_FREQ / self.SAMPLE_RATE

        # 线程安全环形缓冲
        self._buf_size = 16384
        self._buffer = np.zeros(self._buf_size, dtype=np.float32)
        self._write_idx = 0
        self._read_idx = 0

        # 低通滤波
        self._prev_sample = 0.0

        # 混合查找表
        self._pulse_table = np.zeros(31, dtype=np.float32)
        for i in range(1, 31):
            self._pulse_table[i] = 95.52 / (8128.0 / i + 100.0)
        self._tnd_table = np.zeros(203, dtype=np.float32)
        for i in range(1, 203):
            self._tnd_table[i] = 163.67 / (24329.0 / i + 100.0)

        # 启动音频流
        self._stream = None
        self._init_audio()

    def _init_audio(self):
        """启动 sounddevice 输出流"""
        try:
            import sounddevice as sd
            self._stream = sd.OutputStream(
                samplerate=self.SAMPLE_RATE,
                channels=1,
                dtype='float32',
                blocksize=1024,
                latency='low',
                callback=self._audio_callback,
            )
            self._stream.start()
        except Exception:
            self._stream = None

    def _audio_callback(self, outdata, frames, time_info, status):
        """sounddevice 回调：从环形缓冲读取数据"""
        buf = self._buffer
        size = self._buf_size
        read = self._read_idx
        write = self._write_idx

        for i in range(frames):
            if read != write:
                outdata[i, 0] = buf[read]
                read = (read + 1) % size
            else:
                # 缓冲空了，输出静音
                outdata[i, 0] = 0.0

        self._read_idx = read

    def get_audio_chunk(self):
        """兼容接口 — 回调模式下不需要手动刷新"""
        pass

    def cleanup(self):
        """关闭音频流"""
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass

    def write(self, addr, value):
        """写入 APU 寄存器"""
        if 0x4000 <= addr <= 0x4003:
            self.pulse1.write_reg(addr - 0x4000, value)
        elif 0x4004 <= addr <= 0x4007:
            self.pulse2.write_reg(addr - 0x4004, value)
        elif addr == 0x4008:
            self.triangle.write_reg(0, value)
        elif addr == 0x4009:
            pass  # unused
        elif addr == 0x400A:
            self.triangle.write_reg(2, value)
        elif addr == 0x400B:
            self.triangle.write_reg(3, value)
        elif 0x400C <= addr <= 0x400F:
            self.noise.write_reg(addr - 0x400C, value)
        elif 0x4010 <= addr <= 0x4013:
            self.dmc.write_reg(addr - 0x4010, value, self.bus)
        elif addr == 0x4015:
            # Status
            self.pulse1.enabled = bool(value & 0x01)
            self.pulse2.enabled = bool(value & 0x02)
            self.triangle.enabled = bool(value & 0x04)
            self.noise.enabled = bool(value & 0x08)
            self.dmc.enabled = bool(value & 0x10)
            if not self.pulse1.enabled:
                self.pulse1.length_counter = 0
            if not self.pulse2.enabled:
                self.pulse2.length_counter = 0
            if not self.triangle.enabled:
                self.triangle.length_counter = 0
            if not self.noise.enabled:
                self.noise.length_counter = 0
            if not self.dmc.enabled:
                self.dmc.bytes_remaining = 0
            elif self.dmc.bytes_remaining == 0:
                self.dmc.restart()
        elif addr == 0x4017:
            self.frame_mode = (value >> 7) & 1
            self.frame_irq_inhibit = bool(value & 0x40)
            self.frame_step = 0
            if self.frame_mode == 1:
                self._quarter_frame()
                self._half_frame()

    def read_status(self):
        """读取 $4015"""
        result = 0
        if self.pulse1.length_counter > 0:
            result |= 0x01
        if self.pulse2.length_counter > 0:
            result |= 0x02
        if self.triangle.length_counter > 0:
            result |= 0x04
        if self.noise.length_counter > 0:
            result |= 0x08
        if self.dmc.bytes_remaining > 0:
            result |= 0x10
        return result

    def clock(self):
        """每 CPU 周期调用"""
        self.cpu_cycles += 1

        # Triangle 计时器以 CPU 频率运行
        self.triangle.clock_timer()

        # Pulse 和 Noise 以 CPU/2 频率运行
        if self.cpu_cycles & 1 == 0:
            self.pulse1.clock_timer()
            self.pulse2.clock_timer()
            self.noise.clock_timer()
            self.dmc.clock_timer(self.bus)

        # 帧计数器 (~240Hz, 每 ~7457 CPU 周期)
        self.frame_value += 1
        if self.frame_value >= 7457:
            self.frame_value = 0
            self.frame_step += 1

            if self.frame_mode == 0:
                # 4步模式
                if self.frame_step <= 4:
                    self._quarter_frame()
                if self.frame_step == 2 or self.frame_step == 4:
                    self._half_frame()
                if self.frame_step >= 4:
                    self.frame_step = 0
                    if not self.frame_irq_inhibit:
                        self.bus.cpu.trigger_irq()
            else:
                # 5步模式
                if self.frame_step <= 4:
                    self._quarter_frame()
                if self.frame_step == 2 or self.frame_step == 4:
                    self._half_frame()
                if self.frame_step >= 5:
                    self.frame_step = 0

        # 采样输出
        self.sample_counter += 1
        if self.sample_counter >= self.sample_step:
            self.sample_counter -= self.sample_step
            self._output_sample()

    def _quarter_frame(self):
        """四分之一帧：envelope + triangle linear"""
        self.pulse1.clock_envelope()
        self.pulse2.clock_envelope()
        self.triangle.clock_linear()
        self.noise.clock_envelope()

    def _half_frame(self):
        """半帧：length + sweep"""
        self.pulse1.clock_length()
        self.pulse2.clock_length()
        self.triangle.clock_length()
        self.noise.clock_length()
        self.pulse1.clock_sweep()
        self.pulse2.clock_sweep()

    def _output_sample(self):
        """混合并输出一个音频采样到环形缓冲"""
        p1 = self.pulse1.output()
        p2 = self.pulse2.output()
        t = self.triangle.output()
        n = self.noise.output()
        d = self.dmc.output()

        # NES 非线性混合
        pulse_out = self._pulse_table[min(p1 + p2, 30)]
        tnd_idx = min(3 * t + 2 * n + d, 202)
        tnd_out = self._tnd_table[tnd_idx]

        sample = (pulse_out + tnd_out) * 0.6

        # 一阶低通滤波
        sample = self._prev_sample + 0.65 * (sample - self._prev_sample)
        self._prev_sample = sample

        # 写入环形缓冲（回调会从另一端读取）
        write = self._write_idx
        next_write = (write + 1) % self._buf_size
        if next_write != self._read_idx:  # 不覆盖未读数据
            self._buffer[write] = sample
            self._write_idx = next_write
