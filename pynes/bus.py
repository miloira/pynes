"""
NES 系统总线 - Scanline-based 同步
CPU 运行若干周期后与 PPU 按扫描线同步。
"""


class Bus:
    """NES 主总线"""

    # 每条扫描线 CPU 周期数 (341 PPU cycles / 3 ≈ 113.67)
    CPU_CYCLES_PER_SCANLINE = 114

    def __init__(self):
        self.cpu = None
        self.ppu = None
        self.apu = None
        self.cartridge = None
        self.controller1 = None
        self.controller2 = None

        # CPU 内部 RAM (2KB)
        self.ram = bytearray(2048)

        # DMA
        self.dma_pending = False
        self.dma_page = 0

    def connect(self, cpu, ppu, apu, cartridge, ctrl1, ctrl2):
        self.cpu = cpu
        self.ppu = ppu
        self.apu = apu
        self.cartridge = cartridge
        self.controller1 = ctrl1
        self.controller2 = ctrl2

    # =========================================================================
    # CPU 总线
    # =========================================================================

    def cpu_read(self, addr):
        if addr < 0x2000:
            return self.ram[addr & 0x07FF]
        elif addr < 0x4000:
            return self.ppu.cpu_read(addr)
        elif addr == 0x4015:
            return self.apu.read_status() if self.apu else 0
        elif addr == 0x4016:
            return self.controller1.read() if self.controller1 else 0
        elif addr == 0x4017:
            return self.controller2.read() if self.controller2 else 0
        elif addr >= 0x4020:
            return self.cartridge.cpu_read(addr) if self.cartridge else 0
        return 0

    def cpu_write(self, addr, value):
        if addr < 0x2000:
            self.ram[addr & 0x07FF] = value
        elif addr < 0x4000:
            self.ppu.cpu_write(addr, value)
        elif addr == 0x4014:
            # OAM DMA - 立即执行
            self._do_dma(value)
        elif addr == 0x4016:
            if self.controller1:
                self.controller1.write(value)
            if self.controller2:
                self.controller2.write(value)
        elif 0x4000 <= addr <= 0x4013 or addr == 0x4015 or addr == 0x4017:
            if self.apu:
                self.apu.write(addr, value)
        elif addr >= 0x4020:
            if self.cartridge:
                self.cartridge.cpu_write(addr, value)

    def _do_dma(self, page):
        """执行 OAM DMA (暂停 CPU 513 周期)"""
        base = page << 8
        oam = self.ppu.oam
        oam_addr = self.ppu.oam_addr
        for i in range(256):
            oam[(oam_addr + i) & 0xFF] = self.cpu_read(base + i)
        self.cpu.stall += 513

    # =========================================================================
    # PPU 总线
    # =========================================================================

    def ppu_read(self, addr):
        if self.cartridge:
            return self.cartridge.ppu_read(addr)
        return 0

    def ppu_write(self, addr, value):
        if self.cartridge:
            self.cartridge.ppu_write(addr, value)

    # =========================================================================
    # 帧执行 (Scanline-based)
    # =========================================================================

    def run_frame(self):
        """
        运行一帧。
        每条扫描线：先跑 ~114 个 CPU 周期，再跑一行 PPU。
        总共 262 行 (包含 prerender + vblank)。
        """
        cpu = self.cpu
        ppu = self.ppu
        apu = self.apu
        cycles_per_line = self.CPU_CYCLES_PER_SCANLINE

        for _ in range(262):
            # CPU 执行本行的周期
            cpu_budget = cycles_per_line
            while cpu_budget > 0:
                if cpu.stall > 0:
                    stall = min(cpu.stall, cpu_budget)
                    cpu.stall -= stall
                    cpu_budget -= stall
                    # APU 也需要跟踪 stall 周期
                    if apu:
                        for _ in range(stall):
                            apu.clock()
                else:
                    cycles_used = cpu.clock()
                    cpu_budget -= cycles_used
                    # APU 每个 CPU 周期运行
                    if apu:
                        for _ in range(cycles_used):
                            apu.clock()

            # PPU 渲染一条扫描线
            ppu.run_scanline()

            if ppu.frame_ready:
                return
