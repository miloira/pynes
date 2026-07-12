"""
NES 卡带 - iNES ROM 解析器 + Mapper 实现
支持 Mapper 0 (NROM), 1 (MMC1), 2 (UxROM), 3 (CNROM), 4 (MMC3)
"""


class Cartridge:
    """NES 卡带"""

    MIRROR_HORIZONTAL = 0
    MIRROR_VERTICAL = 1
    MIRROR_SINGLE0 = 2
    MIRROR_SINGLE1 = 3
    MIRROR_FOUR = 4

    def __init__(self, filename):
        with open(filename, 'rb') as f:
            data = f.read()

        # 解析 iNES 头部
        if data[0:4] != b'NES\x1a':
            raise ValueError("不是有效的 iNES ROM 文件")

        self.prg_rom_size = data[4]  # 16KB 单位
        self.chr_rom_size = data[5]  # 8KB 单位
        flags6 = data[6]
        flags7 = data[7]

        # 镜像
        if flags6 & 0x08:
            self.mirror = self.MIRROR_FOUR
        elif flags6 & 0x01:
            self.mirror = self.MIRROR_VERTICAL
        else:
            self.mirror = self.MIRROR_HORIZONTAL

        # Mapper 编号
        self.mapper_id = (flags7 & 0xF0) | (flags6 >> 4)

        # 是否有电池备份 RAM
        self.has_battery = bool(flags6 & 0x02)

        # 是否有 trainer
        has_trainer = bool(flags6 & 0x04)

        # 数据偏移
        offset = 16
        if has_trainer:
            offset += 512

        # PRG ROM
        prg_size = self.prg_rom_size * 16384
        self.prg_rom = bytearray(data[offset:offset + prg_size])
        offset += prg_size

        # CHR ROM（如果为0则使用 CHR RAM）
        if self.chr_rom_size > 0:
            chr_size = self.chr_rom_size * 8192
            self.chr_rom = bytearray(data[offset:offset + chr_size])
            self.chr_is_ram = False
        else:
            self.chr_rom = bytearray(8192)
            self.chr_is_ram = True

        # PRG RAM (8KB)
        self.prg_ram = bytearray(8192)

        # 创建 mapper
        self.mapper = self._create_mapper()

    def _create_mapper(self):
        if self.mapper_id == 0:
            return Mapper0(self)
        elif self.mapper_id == 1:
            return Mapper1(self)
        elif self.mapper_id == 2:
            return Mapper2(self)
        elif self.mapper_id == 3:
            return Mapper3(self)
        elif self.mapper_id == 4:
            return Mapper4(self)
        else:
            print(f"警告: 不支持的 Mapper {self.mapper_id}，使用 Mapper 0")
            return Mapper0(self)

    def cpu_read(self, addr):
        return self.mapper.cpu_read(addr)

    def cpu_write(self, addr, value):
        self.mapper.cpu_write(addr, value)

    def ppu_read(self, addr):
        return self.mapper.ppu_read(addr)

    def ppu_write(self, addr, value):
        self.mapper.ppu_write(addr, value)


# =============================================================================
# Mapper 实现
# =============================================================================

class Mapper0:
    """NROM - 无 bank switching"""

    def __init__(self, cart):
        self.cart = cart

    def cpu_read(self, addr):
        if 0x6000 <= addr < 0x8000:
            return self.cart.prg_ram[addr - 0x6000]
        elif addr >= 0x8000:
            # NROM-128: 镜像  NROM-256: 全部
            if self.cart.prg_rom_size == 1:
                return self.cart.prg_rom[(addr - 0x8000) & 0x3FFF]
            else:
                return self.cart.prg_rom[(addr - 0x8000) & 0x7FFF]
        return 0

    def cpu_write(self, addr, value):
        if 0x6000 <= addr < 0x8000:
            self.cart.prg_ram[addr - 0x6000] = value

    def ppu_read(self, addr):
        if addr < 0x2000:
            return self.cart.chr_rom[addr]
        return 0

    def ppu_write(self, addr, value):
        if addr < 0x2000 and self.cart.chr_is_ram:
            self.cart.chr_rom[addr] = value


class Mapper1:
    """MMC1 (SxROM)"""

    def __init__(self, cart):
        self.cart = cart
        self.shift = 0x10
        self.control = 0x0C
        self.chr_bank0 = 0
        self.chr_bank1 = 0
        self.prg_bank = 0
        self.prg_ram_enable = True

    def _write_register(self, addr, value):
        if addr < 0xA000:
            # Control
            self.control = value & 0x1F
            mirror = value & 0x03
            if mirror == 0:
                self.cart.mirror = Cartridge.MIRROR_SINGLE0
            elif mirror == 1:
                self.cart.mirror = Cartridge.MIRROR_SINGLE1
            elif mirror == 2:
                self.cart.mirror = Cartridge.MIRROR_VERTICAL
            else:
                self.cart.mirror = Cartridge.MIRROR_HORIZONTAL
        elif addr < 0xC000:
            self.chr_bank0 = value & 0x1F
        elif addr < 0xE000:
            self.chr_bank1 = value & 0x1F
        else:
            self.prg_bank = value & 0x0F
            self.prg_ram_enable = not (value & 0x10)

    def cpu_read(self, addr):
        if 0x6000 <= addr < 0x8000:
            if self.prg_ram_enable:
                return self.cart.prg_ram[addr - 0x6000]
            return 0
        elif addr >= 0x8000:
            prg_mode = (self.control >> 2) & 0x03
            if prg_mode <= 1:
                # 32KB 模式
                bank = (self.prg_bank & 0x0E) * 16384
                return self.cart.prg_rom[(bank + (addr - 0x8000)) % len(self.cart.prg_rom)]
            elif prg_mode == 2:
                # 固定低16KB bank0，切换高
                if addr < 0xC000:
                    return self.cart.prg_rom[(addr - 0x8000) % len(self.cart.prg_rom)]
                else:
                    bank = self.prg_bank * 16384
                    return self.cart.prg_rom[(bank + (addr - 0xC000)) % len(self.cart.prg_rom)]
            else:
                # 切换低，固定高16KB 最后bank
                if addr < 0xC000:
                    bank = self.prg_bank * 16384
                    return self.cart.prg_rom[(bank + (addr - 0x8000)) % len(self.cart.prg_rom)]
                else:
                    last_bank = (self.cart.prg_rom_size - 1) * 16384
                    return self.cart.prg_rom[(last_bank + (addr - 0xC000)) % len(self.cart.prg_rom)]
        return 0

    def cpu_write(self, addr, value):
        if 0x6000 <= addr < 0x8000:
            if self.prg_ram_enable:
                self.cart.prg_ram[addr - 0x6000] = value
        elif addr >= 0x8000:
            if value & 0x80:
                self.shift = 0x10
                self.control |= 0x0C
            else:
                complete = self.shift & 1
                self.shift = (self.shift >> 1) | ((value & 1) << 4)
                if complete:
                    self._write_register(addr, self.shift)
                    self.shift = 0x10

    def ppu_read(self, addr):
        if addr < 0x2000:
            chr_mode = (self.control >> 4) & 1
            if chr_mode == 0:
                # 8KB 模式
                bank = (self.chr_bank0 & 0x1E) * 4096
                return self.cart.chr_rom[(bank + addr) % len(self.cart.chr_rom)]
            else:
                if addr < 0x1000:
                    bank = self.chr_bank0 * 4096
                    return self.cart.chr_rom[(bank + addr) % len(self.cart.chr_rom)]
                else:
                    bank = self.chr_bank1 * 4096
                    return self.cart.chr_rom[(bank + (addr - 0x1000)) % len(self.cart.chr_rom)]
        return 0

    def ppu_write(self, addr, value):
        if addr < 0x2000 and self.cart.chr_is_ram:
            self.cart.chr_rom[addr] = value


class Mapper2:
    """UxROM"""

    def __init__(self, cart):
        self.cart = cart
        self.bank_select = 0

    def cpu_read(self, addr):
        if 0x6000 <= addr < 0x8000:
            return self.cart.prg_ram[addr - 0x6000]
        elif 0x8000 <= addr < 0xC000:
            bank = self.bank_select * 16384
            return self.cart.prg_rom[(bank + (addr - 0x8000)) % len(self.cart.prg_rom)]
        elif addr >= 0xC000:
            # 最后一个 bank 固定
            last_bank = (self.cart.prg_rom_size - 1) * 16384
            return self.cart.prg_rom[(last_bank + (addr - 0xC000)) % len(self.cart.prg_rom)]
        return 0

    def cpu_write(self, addr, value):
        if 0x6000 <= addr < 0x8000:
            self.cart.prg_ram[addr - 0x6000] = value
        elif addr >= 0x8000:
            self.bank_select = value & 0x0F

    def ppu_read(self, addr):
        if addr < 0x2000:
            return self.cart.chr_rom[addr % len(self.cart.chr_rom)]
        return 0

    def ppu_write(self, addr, value):
        if addr < 0x2000 and self.cart.chr_is_ram:
            self.cart.chr_rom[addr] = value


class Mapper3:
    """CNROM"""

    def __init__(self, cart):
        self.cart = cart
        self.chr_bank = 0

    def cpu_read(self, addr):
        if 0x6000 <= addr < 0x8000:
            return self.cart.prg_ram[addr - 0x6000]
        elif addr >= 0x8000:
            if self.cart.prg_rom_size == 1:
                return self.cart.prg_rom[(addr - 0x8000) & 0x3FFF]
            else:
                return self.cart.prg_rom[(addr - 0x8000) & 0x7FFF]
        return 0

    def cpu_write(self, addr, value):
        if 0x6000 <= addr < 0x8000:
            self.cart.prg_ram[addr - 0x6000] = value
        elif addr >= 0x8000:
            self.chr_bank = value & 0x03

    def ppu_read(self, addr):
        if addr < 0x2000:
            bank = self.chr_bank * 8192
            return self.cart.chr_rom[(bank + addr) % len(self.cart.chr_rom)]
        return 0

    def ppu_write(self, addr, value):
        if addr < 0x2000 and self.cart.chr_is_ram:
            self.cart.chr_rom[addr] = value


class Mapper4:
    """MMC3 (TxROM) - 最常用的 mapper 之一"""

    def __init__(self, cart):
        self.cart = cart
        self.bank_select = 0
        self.bank_values = [0] * 8
        self.prg_mode = 0
        self.chr_mode = 0
        self.irq_counter = 0
        self.irq_latch = 0
        self.irq_enable = False
        self.irq_reload = False

        # PRG banks
        self.prg_banks = [0, 0, 0, 0]
        self._update_prg_banks()

    def _update_prg_banks(self):
        n_prg = self.cart.prg_rom_size * 2  # 8KB banks
        if self.prg_mode == 0:
            self.prg_banks[0] = (self.bank_values[6] % n_prg) * 8192
            self.prg_banks[1] = (self.bank_values[7] % n_prg) * 8192
            self.prg_banks[2] = ((n_prg - 2) % n_prg) * 8192
            self.prg_banks[3] = ((n_prg - 1) % n_prg) * 8192
        else:
            self.prg_banks[0] = ((n_prg - 2) % n_prg) * 8192
            self.prg_banks[1] = (self.bank_values[7] % n_prg) * 8192
            self.prg_banks[2] = (self.bank_values[6] % n_prg) * 8192
            self.prg_banks[3] = ((n_prg - 1) % n_prg) * 8192

    def cpu_read(self, addr):
        if 0x6000 <= addr < 0x8000:
            return self.cart.prg_ram[addr - 0x6000]
        elif addr >= 0x8000:
            bank_idx = (addr - 0x8000) // 8192
            offset = (addr - 0x8000) % 8192
            return self.cart.prg_rom[(self.prg_banks[bank_idx] + offset) % len(self.cart.prg_rom)]
        return 0

    def cpu_write(self, addr, value):
        if 0x6000 <= addr < 0x8000:
            self.cart.prg_ram[addr - 0x6000] = value
        elif addr >= 0x8000:
            if addr < 0xA000:
                if addr & 1 == 0:
                    # Bank select
                    self.bank_select = value & 0x07
                    self.prg_mode = (value >> 6) & 1
                    self.chr_mode = (value >> 7) & 1
                else:
                    # Bank data
                    self.bank_values[self.bank_select] = value
                    self._update_prg_banks()
            elif addr < 0xC000:
                if addr & 1 == 0:
                    # Mirroring
                    if value & 1:
                        self.cart.mirror = Cartridge.MIRROR_HORIZONTAL
                    else:
                        self.cart.mirror = Cartridge.MIRROR_VERTICAL
                # else: PRG RAM protect (ignored)
            elif addr < 0xE000:
                if addr & 1 == 0:
                    self.irq_latch = value
                else:
                    self.irq_reload = True
            else:
                if addr & 1 == 0:
                    self.irq_enable = False
                else:
                    self.irq_enable = True

    def ppu_read(self, addr):
        if addr < 0x2000:
            n_chr = len(self.cart.chr_rom) // 1024
            if n_chr == 0:
                return self.cart.chr_rom[addr % len(self.cart.chr_rom)]
            bank_1k = addr // 1024
            if self.chr_mode == 0:
                # R0 -> 2x1KB at 0,1; R1 -> 2x1KB at 2,3
                # R2-R5 -> 1KB at 4-7
                if bank_1k < 2:
                    b = (self.bank_values[0] & 0xFE) + bank_1k
                elif bank_1k < 4:
                    b = (self.bank_values[1] & 0xFE) + (bank_1k - 2)
                else:
                    b = self.bank_values[bank_1k - 2]
            else:
                if bank_1k < 4:
                    b = self.bank_values[bank_1k + 2]
                elif bank_1k < 6:
                    b = (self.bank_values[0] & 0xFE) + (bank_1k - 4)
                else:
                    b = (self.bank_values[1] & 0xFE) + (bank_1k - 6)
            offset = addr % 1024
            return self.cart.chr_rom[((b % n_chr) * 1024 + offset) % len(self.cart.chr_rom)]
        return 0

    def ppu_write(self, addr, value):
        if addr < 0x2000 and self.cart.chr_is_ram:
            self.cart.chr_rom[addr] = value

    def scanline_counter(self):
        """A12 上升沿触发（每扫描线调用一次）"""
        if self.irq_counter == 0 or self.irq_reload:
            self.irq_counter = self.irq_latch
            self.irq_reload = False
        else:
            self.irq_counter -= 1

        if self.irq_counter == 0 and self.irq_enable:
            return True  # 触发 IRQ
        return False
