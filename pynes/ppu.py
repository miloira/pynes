"""
NES PPU (Picture Processing Unit) - 2C02
Scanline-based 渲染：每条扫描线一次性渲染 256 像素，大幅减少 Python 调用开销。
"""
import numpy as np


class PPU:
    """NES PPU - Scanline-based 实现"""

    SCREEN_WIDTH = 256
    SCREEN_HEIGHT = 240

    # 镜像模式
    MIRROR_HORIZONTAL = 0
    MIRROR_VERTICAL = 1
    MIRROR_SINGLE0 = 2
    MIRROR_SINGLE1 = 3
    MIRROR_FOUR = 4

    def __init__(self, bus):
        self.bus = bus

        # PPU 内部内存
        self.vram = bytearray(2048)
        self.palette = bytearray(32)
        self.oam = bytearray(256)

        # 帧缓冲 (RGB)
        self.frame_buffer = np.zeros((240, 256, 3), dtype=np.uint8)
        self.frame_ready = False

        # PPU 寄存器
        self.ctrl = 0
        self.mask = 0
        self.status = 0
        self.oam_addr = 0

        # 内部寄存器
        self.v = 0
        self.t = 0
        self.x_fine = 0
        self.w = 0
        self.data_buffer = 0

        # 渲染状态
        self.scanline = -1  # -1 = prerender
        self.frame_count = 0
        self.nmi_occurred = False
        self.nmi_output = False

        # Sprite 0 hit
        self.sprite_zero_hit = False
        self.sprite_zero_line = -1

        # 系统调色板 (numpy array 加速查找)
        self._init_palette()

    def _init_palette(self):
        """初始化 NES 系统调色板"""
        pal = [
            (84, 84, 84), (0, 30, 116), (8, 16, 144), (48, 0, 136),
            (68, 0, 100), (92, 0, 48), (84, 4, 0), (60, 24, 0),
            (32, 42, 0), (8, 58, 0), (0, 64, 0), (0, 60, 0),
            (0, 50, 60), (0, 0, 0), (0, 0, 0), (0, 0, 0),
            (152, 150, 152), (8, 76, 196), (48, 50, 236), (92, 30, 228),
            (136, 20, 176), (160, 20, 100), (152, 34, 32), (120, 60, 0),
            (84, 90, 0), (40, 114, 0), (8, 124, 0), (0, 118, 40),
            (0, 102, 120), (0, 0, 0), (0, 0, 0), (0, 0, 0),
            (236, 238, 236), (76, 154, 236), (120, 124, 236), (176, 98, 236),
            (228, 84, 236), (236, 88, 180), (236, 106, 100), (212, 136, 32),
            (160, 170, 0), (116, 196, 0), (76, 208, 32), (56, 204, 108),
            (56, 180, 204), (60, 60, 60), (0, 0, 0), (0, 0, 0),
            (236, 238, 236), (168, 204, 236), (188, 188, 236), (212, 178, 236),
            (236, 174, 236), (236, 174, 212), (236, 180, 176), (228, 196, 144),
            (204, 210, 120), (180, 222, 120), (168, 226, 144), (152, 226, 180),
            (160, 214, 228), (160, 162, 160), (0, 0, 0), (0, 0, 0),
        ]
        self.sys_palette = np.array(pal, dtype=np.uint8)

    # =========================================================================
    # 寄存器访问 (CPU 侧)
    # =========================================================================

    def cpu_read(self, addr):
        reg = addr & 0x07
        if reg == 2:  # PPUSTATUS
            result = (self.status & 0xE0) | (self.data_buffer & 0x1F)
            self.status &= ~0x80
            self.nmi_occurred = False
            self.w = 0
            return result
        elif reg == 4:  # OAMDATA
            return self.oam[self.oam_addr]
        elif reg == 7:  # PPUDATA
            data = self._ppu_read(self.v)
            if (self.v & 0x3FFF) < 0x3F00:
                buffered = self.data_buffer
                self.data_buffer = data
                data = buffered
            else:
                self.data_buffer = self._ppu_read(self.v - 0x1000)
            self.v = (self.v + (32 if self.ctrl & 0x04 else 1)) & 0x7FFF
            return data
        return 0

    def cpu_write(self, addr, value):
        reg = addr & 0x07
        if reg == 0:  # PPUCTRL
            self.ctrl = value
            self.nmi_output = bool(value & 0x80)
            self.t = (self.t & 0xF3FF) | ((value & 0x03) << 10)
            if self.nmi_output and self.nmi_occurred:
                self.bus.cpu.trigger_nmi()
        elif reg == 1:  # PPUMASK
            self.mask = value
        elif reg == 3:  # OAMADDR
            self.oam_addr = value
        elif reg == 4:  # OAMDATA
            self.oam[self.oam_addr] = value
            self.oam_addr = (self.oam_addr + 1) & 0xFF
        elif reg == 5:  # PPUSCROLL
            if self.w == 0:
                self.x_fine = value & 0x07
                self.t = (self.t & 0xFFE0) | (value >> 3)
                self.w = 1
            else:
                self.t = (self.t & 0x8C1F) | ((value & 0x07) << 12) | ((value & 0xF8) << 2)
                self.w = 0
        elif reg == 6:  # PPUADDR
            if self.w == 0:
                self.t = (self.t & 0x00FF) | ((value & 0x3F) << 8)
                self.w = 1
            else:
                self.t = (self.t & 0xFF00) | value
                self.v = self.t
                self.w = 0
        elif reg == 7:  # PPUDATA
            self._ppu_write(self.v, value)
            self.v = (self.v + (32 if self.ctrl & 0x04 else 1)) & 0x7FFF

    # =========================================================================
    # PPU 内部内存
    # =========================================================================

    def _ppu_read(self, addr):
        addr &= 0x3FFF
        if addr < 0x2000:
            return self.bus.ppu_read(addr)
        elif addr < 0x3F00:
            return self.vram[self._mirror_vram(addr)]
        else:
            return self.palette[self._mirror_palette(addr)]

    def _ppu_write(self, addr, value):
        addr &= 0x3FFF
        if addr < 0x2000:
            self.bus.ppu_write(addr, value)
        elif addr < 0x3F00:
            self.vram[self._mirror_vram(addr)] = value
        else:
            self.palette[self._mirror_palette(addr)] = value

    def _mirror_vram(self, addr):
        addr = (addr - 0x2000) & 0x0FFF
        mirror = self.bus.cartridge.mirror if self.bus.cartridge else 0
        if mirror == self.MIRROR_HORIZONTAL:
            return (addr & 0x03FF) if addr < 0x0800 else (0x0400 | (addr & 0x03FF))
        elif mirror == self.MIRROR_VERTICAL:
            return addr & 0x07FF
        elif mirror == self.MIRROR_SINGLE0:
            return addr & 0x03FF
        elif mirror == self.MIRROR_SINGLE1:
            return 0x0400 | (addr & 0x03FF)
        return addr & 0x0FFF

    def _mirror_palette(self, addr):
        idx = addr & 0x1F
        if idx >= 16 and (idx & 0x03) == 0:
            idx -= 16
        return idx

    # =========================================================================
    # Scanline-based 渲染核心
    # =========================================================================

    def run_scanline(self):
        """
        执行一条扫描线。
        返回是否触发 NMI。
        """
        scanline = self.scanline
        rendering = bool(self.mask & 0x18)

        if scanline == -1:
            # 预渲染行
            self.status &= ~0xE0  # 清除 VBlank, Sprite0, Overflow
            self.nmi_occurred = False
            self.sprite_zero_hit = False
            if rendering:
                # 恢复垂直滚动
                self.v = (self.v & ~0x7BE0) | (self.t & 0x7BE0)
                # 恢复水平滚动
                self.v = (self.v & ~0x041F) | (self.t & 0x041F)

        elif 0 <= scanline <= 239:
            # 可见行：渲染
            if rendering:
                self._render_scanline(scanline)
                # 增量垂直滚动
                self._increment_y()
                # 恢复水平滚动
                self.v = (self.v & ~0x041F) | (self.t & 0x041F)
            else:
                # 渲染关闭时填充背景色
                bg_color = self.sys_palette[self.palette[0] & 0x3F]
                self.frame_buffer[scanline, :] = bg_color

        elif scanline == 241:
            # VBlank 开始
            self.status |= 0x80
            self.nmi_occurred = True
            if self.nmi_output:
                self.bus.cpu.trigger_nmi()

        # 推进到下一行
        self.scanline += 1
        if self.scanline > 260:
            self.scanline = -1
            self.frame_count += 1
            self.frame_ready = True

    def _render_scanline(self, y):
        """渲染一整条可见扫描线（256像素）"""
        v = self.v
        x_fine = self.x_fine
        ctrl = self.ctrl
        mask = self.mask
        vram = self.vram
        palette_ram = self.palette
        sys_palette = self.sys_palette

        bg_enabled = bool(mask & 0x08)
        sp_enabled = bool(mask & 0x10)
        bg_left8 = bool(mask & 0x02)
        sp_left8 = bool(mask & 0x04)
        bg_pattern_base = 0x1000 if (ctrl & 0x10) else 0
        sp_pattern_base = 0x1000 if (ctrl & 0x08) else 0
        sprite_height = 16 if (ctrl & 0x20) else 8

        # 镜像模式缓存
        mirror = self.bus.cartridge.mirror if self.bus.cartridge else 0
        ppu_read = self.bus.ppu_read

        # === 背景渲染 ===
        bg_pixels = bytearray(256)
        bg_palettes = bytearray(256)

        if bg_enabled:
            tv = v
            px_out = 0
            first_tile = True

            for tile_col in range(33):
                if px_out >= 256:
                    break

                # Tile ID
                nt_addr = tv & 0x0FFF
                mapped = self._fast_mirror(nt_addr, mirror)
                tile_id = vram[mapped]

                # Attribute
                attr_nt = (0x03C0 | (tv & 0x0C00) | ((tv >> 4) & 0x38) | ((tv >> 2) & 0x07)) & 0x0FFF
                attrib = vram[self._fast_mirror(attr_nt, mirror)]
                if tv & 0x40:
                    attrib >>= 4
                if tv & 0x02:
                    attrib >>= 2
                pal = attrib & 0x03

                # Pattern
                fine_y = (tv >> 12) & 0x07
                addr = bg_pattern_base + tile_id * 16 + fine_y
                lo = ppu_read(addr)
                hi = ppu_read(addr + 8)

                # 解码 8 像素
                start_bit = x_fine if first_tile else 0
                first_tile = False
                for bit in range(start_bit, 8):
                    if px_out >= 256:
                        break
                    shift = 7 - bit
                    pixel = ((lo >> shift) & 1) | (((hi >> shift) & 1) << 1)
                    bg_pixels[px_out] = pixel
                    bg_palettes[px_out] = pal
                    px_out += 1

                # Coarse X 增量
                if (tv & 0x001F) == 31:
                    tv = (tv & ~0x001F) ^ 0x0400
                else:
                    tv += 1

        # === 精灵渲染 ===
        sp_pixels = bytearray(256)
        sp_palettes = bytearray(256)
        sp_priorities = bytearray(256)
        sp_is_zero = bytearray(256)

        if sp_enabled:
            sprites_found = 0
            for i in range(64):
                sy = self.oam[i * 4]
                diff = y - sy
                if not (0 <= diff < sprite_height):
                    continue
                sprites_found += 1
                if sprites_found > 8:
                    self.status |= 0x20
                    break

                tile = self.oam[i * 4 + 1]
                attr = self.oam[i * 4 + 2]
                sx = self.oam[i * 4 + 3]
                flip_h = bool(attr & 0x40)
                flip_v = bool(attr & 0x80)
                sp_pal = (attr & 0x03) + 4
                priority = (attr >> 5) & 1

                row = diff
                if flip_v:
                    row = sprite_height - 1 - row

                if sprite_height == 8:
                    tile_addr = sp_pattern_base + tile * 16 + row
                else:
                    base = 0x1000 if (tile & 0x01) else 0
                    tile_num = tile & 0xFE
                    if row >= 8:
                        tile_num += 1
                        row -= 8
                    tile_addr = base + tile_num * 16 + row

                lo = ppu_read(tile_addr)
                hi = ppu_read(tile_addr + 8)

                for bit in range(8):
                    px = sx + bit
                    if px >= 256:
                        break
                    if sp_pixels[px]:
                        continue  # 已有高优先级精灵
                    shift = bit if flip_h else (7 - bit)
                    pixel = ((lo >> shift) & 1) | (((hi >> shift) & 1) << 1)
                    if pixel == 0:
                        continue
                    sp_pixels[px] = pixel
                    sp_palettes[px] = sp_pal
                    sp_priorities[px] = priority
                    if i == 0:
                        sp_is_zero[px] = 1

        # === 合成 ===
        line = self.frame_buffer[y]
        bg_color_idx = palette_ram[0] & 0x3F

        for x in range(256):
            bg_p = bg_pixels[x]
            sp_p = sp_pixels[x]

            # 左8像素裁剪
            if x < 8:
                if not bg_left8:
                    bg_p = 0
                if not sp_left8:
                    sp_p = 0

            # Sprite 0 命中
            if sp_is_zero[x] and bg_p and sp_p and x < 255 and bg_enabled and sp_enabled:
                if not self.sprite_zero_hit:
                    self.status |= 0x40
                    self.sprite_zero_hit = True

            # 优先级
            if bg_p == 0 and sp_p == 0:
                ci = bg_color_idx
            elif bg_p == 0:
                ci = palette_ram[(sp_palettes[x] << 2) | sp_p] & 0x3F
            elif sp_p == 0:
                ci = palette_ram[(bg_palettes[x] << 2) | bg_p] & 0x3F
            elif sp_priorities[x] == 0:
                ci = palette_ram[(sp_palettes[x] << 2) | sp_p] & 0x3F
            else:
                ci = palette_ram[(bg_palettes[x] << 2) | bg_p] & 0x3F

            line[x] = sys_palette[ci]

    @staticmethod
    def _fast_mirror(addr, mirror):
        """快速名称表镜像"""
        if mirror == 0:  # HORIZONTAL
            return (addr & 0x03FF) if addr < 0x0800 else (0x0400 | (addr & 0x03FF))
        elif mirror == 1:  # VERTICAL
            return addr & 0x07FF
        elif mirror == 2:  # SINGLE0
            return addr & 0x03FF
        elif mirror == 3:  # SINGLE1
            return 0x0400 | (addr & 0x03FF)
        return addr & 0x0FFF

    def _increment_y(self):
        """垂直滚动增量"""
        if (self.v & 0x7000) != 0x7000:
            self.v += 0x1000
        else:
            self.v &= ~0x7000
            y = (self.v & 0x03E0) >> 5
            if y == 29:
                y = 0
                self.v ^= 0x0800
            elif y == 31:
                y = 0
            else:
                y += 1
            self.v = (self.v & ~0x03E0) | (y << 5)
