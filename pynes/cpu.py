"""
MOS 6502 CPU - NES 变体 (Ricoh 2A03)
支持全部官方指令 + 常用非法指令，无 BCD 模式（NES 的 2A03 禁用了 BCD）。
"""


class CPU:
    """6502 CPU for NES"""

    # 状态标志位
    C = 0x01  # Carry
    Z = 0x02  # Zero
    I = 0x04  # Interrupt Disable
    D = 0x08  # Decimal (NES 中无效但可读写)
    B = 0x10  # Break
    U = 0x20  # Unused (always 1)
    V = 0x40  # Overflow
    N = 0x80  # Negative

    # 中断类型
    INT_NONE = 0
    INT_NMI = 1
    INT_IRQ = 2

    def __init__(self, bus):
        self.bus = bus

        # 寄存器
        self.a = 0x00
        self.x = 0x00
        self.y = 0x00
        self.sp = 0xFD
        self.pc = 0x0000
        self.status = 0x24

        # 状态
        self.cycles = 0
        self.stall = 0  # DMA 等待周期
        self.interrupt = self.INT_NONE

        # 寻址模式枚举
        self.IMP = 0
        self.ACC = 1
        self.IMM = 2
        self.ZP = 3
        self.ZPX = 4
        self.ZPY = 5
        self.ABS = 6
        self.ABX = 7
        self.ABY = 8
        self.IND = 9
        self.IZX = 10
        self.IZY = 11
        self.REL = 12

        # 构建指令表
        self._build_tables()

    # =========================================================================
    # 内存访问
    # =========================================================================

    def read(self, addr):
        return self.bus.cpu_read(addr & 0xFFFF)

    def write(self, addr, value):
        self.bus.cpu_write(addr & 0xFFFF, value & 0xFF)

    def read_word(self, addr):
        lo = self.read(addr)
        hi = self.read((addr + 1) & 0xFFFF)
        return (hi << 8) | lo

    def read_word_bug(self, addr):
        """页边界 bug"""
        lo = self.read(addr)
        hi_addr = (addr & 0xFF00) | ((addr + 1) & 0x00FF)
        hi = self.read(hi_addr)
        return (hi << 8) | lo

    # =========================================================================
    # 栈
    # =========================================================================

    def push(self, value):
        self.write(0x0100 | self.sp, value)
        self.sp = (self.sp - 1) & 0xFF

    def pull(self):
        self.sp = (self.sp + 1) & 0xFF
        return self.read(0x0100 | self.sp)

    def push16(self, value):
        self.push((value >> 8) & 0xFF)
        self.push(value & 0xFF)

    def pull16(self):
        lo = self.pull()
        hi = self.pull()
        return (hi << 8) | lo

    # =========================================================================
    # 标志位
    # =========================================================================

    def get_flag(self, flag):
        return 1 if (self.status & flag) else 0

    def set_flag(self, flag, val):
        if val:
            self.status |= flag
        else:
            self.status &= ~flag

    def set_nz(self, value):
        self.set_flag(self.Z, (value & 0xFF) == 0)
        self.set_flag(self.N, value & 0x80)

    # =========================================================================
    # 复位和中断
    # =========================================================================

    def reset(self):
        self.sp = 0xFD
        self.status = 0x24
        self.pc = self.read_word(0xFFFC)
        self.cycles = 7
        self.stall = 0
        self.interrupt = self.INT_NONE

    def trigger_nmi(self):
        self.interrupt = self.INT_NMI

    def trigger_irq(self):
        if not self.get_flag(self.I):
            self.interrupt = self.INT_IRQ

    def _handle_nmi(self):
        self.push16(self.pc)
        self.push((self.status | self.U) & ~self.B)
        self.set_flag(self.I, True)
        self.pc = self.read_word(0xFFFA)
        self.cycles += 7

    def _handle_irq(self):
        self.push16(self.pc)
        self.push((self.status | self.U) & ~self.B)
        self.set_flag(self.I, True)
        self.pc = self.read_word(0xFFFE)
        self.cycles += 7

    # =========================================================================
    # 执行
    # =========================================================================

    def clock(self):
        """执行一个CPU周期，返回实际消耗周期"""
        if self.stall > 0:
            self.stall -= 1
            self.cycles += 1
            return 1

        # 处理中断
        if self.interrupt == self.INT_NMI:
            self._handle_nmi()
            self.interrupt = self.INT_NONE
        elif self.interrupt == self.INT_IRQ:
            self._handle_irq()
            self.interrupt = self.INT_NONE

        start = self.cycles
        opcode = self.read(self.pc)
        self.pc = (self.pc + 1) & 0xFFFF

        mode = self.addr_modes[opcode]
        base_cycles = self.cycle_counts[opcode]
        page_crossed = False

        # 解析地址
        if mode == self.IMP or mode == self.ACC:
            addr = 0
        elif mode == self.IMM:
            addr = self.pc
            self.pc = (self.pc + 1) & 0xFFFF
        elif mode == self.ZP:
            addr = self.read(self.pc) & 0xFF
            self.pc = (self.pc + 1) & 0xFFFF
        elif mode == self.ZPX:
            addr = (self.read(self.pc) + self.x) & 0xFF
            self.pc = (self.pc + 1) & 0xFFFF
        elif mode == self.ZPY:
            addr = (self.read(self.pc) + self.y) & 0xFF
            self.pc = (self.pc + 1) & 0xFFFF
        elif mode == self.ABS:
            addr = self.read_word(self.pc)
            self.pc = (self.pc + 2) & 0xFFFF
        elif mode == self.ABX:
            base = self.read_word(self.pc)
            self.pc = (self.pc + 2) & 0xFFFF
            addr = (base + self.x) & 0xFFFF
            page_crossed = (base & 0xFF00) != (addr & 0xFF00)
        elif mode == self.ABY:
            base = self.read_word(self.pc)
            self.pc = (self.pc + 2) & 0xFFFF
            addr = (base + self.y) & 0xFFFF
            page_crossed = (base & 0xFF00) != (addr & 0xFF00)
        elif mode == self.IND:
            ptr = self.read_word(self.pc)
            self.pc = (self.pc + 2) & 0xFFFF
            addr = self.read_word_bug(ptr)
        elif mode == self.IZX:
            zp = (self.read(self.pc) + self.x) & 0xFF
            self.pc = (self.pc + 1) & 0xFFFF
            addr = self.read_word_bug(zp)
        elif mode == self.IZY:
            zp = self.read(self.pc)
            self.pc = (self.pc + 1) & 0xFFFF
            base = self.read_word_bug(zp)
            addr = (base + self.y) & 0xFFFF
            page_crossed = (base & 0xFF00) != (addr & 0xFF00)
        elif mode == self.REL:
            offset = self.read(self.pc)
            self.pc = (self.pc + 1) & 0xFFFF
            if offset >= 0x80:
                offset -= 256
            addr = (self.pc + offset) & 0xFFFF
        else:
            addr = 0

        # 执行指令
        self.cycles += base_cycles
        handler = self.handlers[opcode]
        handler(addr, mode, page_crossed)

        return self.cycles - start

    # =========================================================================
    # 指令实现
    # =========================================================================

    # --- 加载/存储 ---
    def _lda(self, addr, mode, pc):
        self.a = self.read(addr)
        self.set_nz(self.a)
        if pc:
            self.cycles += 1

    def _ldx(self, addr, mode, pc):
        self.x = self.read(addr)
        self.set_nz(self.x)
        if pc:
            self.cycles += 1

    def _ldy(self, addr, mode, pc):
        self.y = self.read(addr)
        self.set_nz(self.y)
        if pc:
            self.cycles += 1

    def _sta(self, addr, mode, pc):
        self.write(addr, self.a)

    def _stx(self, addr, mode, pc):
        self.write(addr, self.x)

    def _sty(self, addr, mode, pc):
        self.write(addr, self.y)

    # --- 算术 ---
    def _adc(self, addr, mode, pc):
        val = self.read(addr)
        if pc:
            self.cycles += 1
        carry = self.get_flag(self.C)
        result = self.a + val + carry
        self.set_flag(self.C, result > 0xFF)
        self.set_flag(self.V, (~(self.a ^ val) & (self.a ^ result)) & 0x80)
        self.a = result & 0xFF
        self.set_nz(self.a)

    def _sbc(self, addr, mode, pc):
        val = self.read(addr)
        if pc:
            self.cycles += 1
        carry = self.get_flag(self.C)
        result = self.a - val - (1 - carry)
        self.set_flag(self.C, result >= 0)
        self.set_flag(self.V, ((self.a ^ val) & (self.a ^ (result & 0xFF))) & 0x80)
        self.a = result & 0xFF
        self.set_nz(self.a)

    # --- 比较 ---
    def _cmp(self, addr, mode, pc):
        val = self.read(addr)
        if pc:
            self.cycles += 1
        r = self.a - val
        self.set_flag(self.C, self.a >= val)
        self.set_nz(r & 0xFF)

    def _cpx(self, addr, mode, pc):
        val = self.read(addr)
        r = self.x - val
        self.set_flag(self.C, self.x >= val)
        self.set_nz(r & 0xFF)

    def _cpy(self, addr, mode, pc):
        val = self.read(addr)
        r = self.y - val
        self.set_flag(self.C, self.y >= val)
        self.set_nz(r & 0xFF)

    # --- 逻辑 ---
    def _and(self, addr, mode, pc):
        self.a &= self.read(addr)
        self.set_nz(self.a)
        if pc:
            self.cycles += 1

    def _ora(self, addr, mode, pc):
        self.a |= self.read(addr)
        self.set_nz(self.a)
        if pc:
            self.cycles += 1

    def _eor(self, addr, mode, pc):
        self.a ^= self.read(addr)
        self.set_nz(self.a)
        if pc:
            self.cycles += 1

    def _bit(self, addr, mode, pc):
        val = self.read(addr)
        self.set_flag(self.Z, (self.a & val) == 0)
        self.set_flag(self.V, val & 0x40)
        self.set_flag(self.N, val & 0x80)

    # --- 移位 ---
    def _asl(self, addr, mode, pc):
        if mode == self.ACC:
            self.set_flag(self.C, self.a & 0x80)
            self.a = (self.a << 1) & 0xFF
            self.set_nz(self.a)
        else:
            val = self.read(addr)
            self.set_flag(self.C, val & 0x80)
            val = (val << 1) & 0xFF
            self.write(addr, val)
            self.set_nz(val)

    def _lsr(self, addr, mode, pc):
        if mode == self.ACC:
            self.set_flag(self.C, self.a & 0x01)
            self.a = (self.a >> 1) & 0xFF
            self.set_nz(self.a)
        else:
            val = self.read(addr)
            self.set_flag(self.C, val & 0x01)
            val = (val >> 1) & 0xFF
            self.write(addr, val)
            self.set_nz(val)

    def _rol(self, addr, mode, pc):
        c = self.get_flag(self.C)
        if mode == self.ACC:
            self.set_flag(self.C, self.a & 0x80)
            self.a = ((self.a << 1) | c) & 0xFF
            self.set_nz(self.a)
        else:
            val = self.read(addr)
            self.set_flag(self.C, val & 0x80)
            val = ((val << 1) | c) & 0xFF
            self.write(addr, val)
            self.set_nz(val)

    def _ror(self, addr, mode, pc):
        c = self.get_flag(self.C)
        if mode == self.ACC:
            self.set_flag(self.C, self.a & 0x01)
            self.a = ((self.a >> 1) | (c << 7)) & 0xFF
            self.set_nz(self.a)
        else:
            val = self.read(addr)
            self.set_flag(self.C, val & 0x01)
            val = ((val >> 1) | (c << 7)) & 0xFF
            self.write(addr, val)
            self.set_nz(val)

    # --- 递增/递减 ---
    def _inc(self, addr, mode, pc):
        val = (self.read(addr) + 1) & 0xFF
        self.write(addr, val)
        self.set_nz(val)

    def _dec(self, addr, mode, pc):
        val = (self.read(addr) - 1) & 0xFF
        self.write(addr, val)
        self.set_nz(val)

    def _inx(self, addr, mode, pc):
        self.x = (self.x + 1) & 0xFF
        self.set_nz(self.x)

    def _iny(self, addr, mode, pc):
        self.y = (self.y + 1) & 0xFF
        self.set_nz(self.y)

    def _dex(self, addr, mode, pc):
        self.x = (self.x - 1) & 0xFF
        self.set_nz(self.x)

    def _dey(self, addr, mode, pc):
        self.y = (self.y - 1) & 0xFF
        self.set_nz(self.y)

    # --- 分支 ---
    def _branch(self, addr, condition):
        if condition:
            self.cycles += 1
            if (self.pc & 0xFF00) != (addr & 0xFF00):
                self.cycles += 1
            self.pc = addr

    def _bcc(self, addr, mode, pc):
        self._branch(addr, not self.get_flag(self.C))

    def _bcs(self, addr, mode, pc):
        self._branch(addr, self.get_flag(self.C))

    def _beq(self, addr, mode, pc):
        self._branch(addr, self.get_flag(self.Z))

    def _bne(self, addr, mode, pc):
        self._branch(addr, not self.get_flag(self.Z))

    def _bmi(self, addr, mode, pc):
        self._branch(addr, self.get_flag(self.N))

    def _bpl(self, addr, mode, pc):
        self._branch(addr, not self.get_flag(self.N))

    def _bvs(self, addr, mode, pc):
        self._branch(addr, self.get_flag(self.V))

    def _bvc(self, addr, mode, pc):
        self._branch(addr, not self.get_flag(self.V))

    # --- 跳转 ---
    def _jmp(self, addr, mode, pc):
        self.pc = addr

    def _jsr(self, addr, mode, pc):
        self.push16((self.pc - 1) & 0xFFFF)
        self.pc = addr

    def _rts(self, addr, mode, pc):
        self.pc = (self.pull16() + 1) & 0xFFFF

    def _rti(self, addr, mode, pc):
        self.status = (self.pull() & 0xEF) | self.U
        self.pc = self.pull16()

    # --- 栈 ---
    def _pha(self, addr, mode, pc):
        self.push(self.a)

    def _pla(self, addr, mode, pc):
        self.a = self.pull()
        self.set_nz(self.a)

    def _php(self, addr, mode, pc):
        self.push(self.status | self.B | self.U)

    def _plp(self, addr, mode, pc):
        self.status = (self.pull() & 0xEF) | self.U

    # --- 传送 ---
    def _tax(self, addr, mode, pc):
        self.x = self.a
        self.set_nz(self.x)

    def _tay(self, addr, mode, pc):
        self.y = self.a
        self.set_nz(self.y)

    def _txa(self, addr, mode, pc):
        self.a = self.x
        self.set_nz(self.a)

    def _tya(self, addr, mode, pc):
        self.a = self.y
        self.set_nz(self.a)

    def _tsx(self, addr, mode, pc):
        self.x = self.sp
        self.set_nz(self.x)

    def _txs(self, addr, mode, pc):
        self.sp = self.x

    # --- 标志 ---
    def _clc(self, addr, mode, pc):
        self.set_flag(self.C, False)

    def _sec(self, addr, mode, pc):
        self.set_flag(self.C, True)

    def _cli(self, addr, mode, pc):
        self.set_flag(self.I, False)

    def _sei(self, addr, mode, pc):
        self.set_flag(self.I, True)

    def _cld(self, addr, mode, pc):
        self.set_flag(self.D, False)

    def _sed(self, addr, mode, pc):
        self.set_flag(self.D, True)

    def _clv(self, addr, mode, pc):
        self.set_flag(self.V, False)

    # --- 系统 ---
    def _brk(self, addr, mode, pc):
        self.pc = (self.pc + 1) & 0xFFFF
        self.push16(self.pc)
        self.push(self.status | self.B | self.U)
        self.set_flag(self.I, True)
        self.pc = self.read_word(0xFFFE)

    def _nop(self, addr, mode, pc):
        if pc:
            self.cycles += 1

    # --- 非法指令 ---
    def _lax(self, addr, mode, pc):
        """LAX: LDA + LDX"""
        val = self.read(addr)
        self.a = val
        self.x = val
        self.set_nz(val)
        if pc:
            self.cycles += 1

    def _sax(self, addr, mode, pc):
        """SAX: STA & STX"""
        self.write(addr, self.a & self.x)

    def _dcp(self, addr, mode, pc):
        """DCP: DEC + CMP"""
        val = (self.read(addr) - 1) & 0xFF
        self.write(addr, val)
        r = self.a - val
        self.set_flag(self.C, self.a >= val)
        self.set_nz(r & 0xFF)

    def _isb(self, addr, mode, pc):
        """ISB/ISC: INC + SBC"""
        val = (self.read(addr) + 1) & 0xFF
        self.write(addr, val)
        carry = self.get_flag(self.C)
        result = self.a - val - (1 - carry)
        self.set_flag(self.C, result >= 0)
        self.set_flag(self.V, ((self.a ^ val) & (self.a ^ (result & 0xFF))) & 0x80)
        self.a = result & 0xFF
        self.set_nz(self.a)

    def _slo(self, addr, mode, pc):
        """SLO: ASL + ORA"""
        val = self.read(addr)
        self.set_flag(self.C, val & 0x80)
        val = (val << 1) & 0xFF
        self.write(addr, val)
        self.a |= val
        self.set_nz(self.a)

    def _rla(self, addr, mode, pc):
        """RLA: ROL + AND"""
        c = self.get_flag(self.C)
        val = self.read(addr)
        self.set_flag(self.C, val & 0x80)
        val = ((val << 1) | c) & 0xFF
        self.write(addr, val)
        self.a &= val
        self.set_nz(self.a)

    def _sre(self, addr, mode, pc):
        """SRE: LSR + EOR"""
        val = self.read(addr)
        self.set_flag(self.C, val & 0x01)
        val = (val >> 1) & 0xFF
        self.write(addr, val)
        self.a ^= val
        self.set_nz(self.a)

    def _rra(self, addr, mode, pc):
        """RRA: ROR + ADC"""
        c = self.get_flag(self.C)
        val = self.read(addr)
        new_c = val & 0x01
        val = ((val >> 1) | (c << 7)) & 0xFF
        self.write(addr, val)
        self.set_flag(self.C, new_c)
        # ADC
        carry = self.get_flag(self.C)
        result = self.a + val + carry
        self.set_flag(self.C, result > 0xFF)
        self.set_flag(self.V, (~(self.a ^ val) & (self.a ^ result)) & 0x80)
        self.a = result & 0xFF
        self.set_nz(self.a)

    def _illegal_nop(self, addr, mode, pc):
        """非法 NOP（各种长度）"""
        if pc:
            self.cycles += 1

    # =========================================================================
    # 指令表构建
    # =========================================================================

    def _build_tables(self):
        """构建 256 项查找表"""
        IMP, ACC, IMM, ZP, ZPX, ZPY = self.IMP, self.ACC, self.IMM, self.ZP, self.ZPX, self.ZPY
        ABS, ABX, ABY, IND, IZX, IZY, REL = self.ABS, self.ABX, self.ABY, self.IND, self.IZX, self.IZY, self.REL

        # 默认全部为非法 NOP
        self.handlers = [self._illegal_nop] * 256
        self.addr_modes = [IMP] * 256
        self.cycle_counts = [2] * 256

        def op(code, handler, mode, cycles):
            self.handlers[code] = handler
            self.addr_modes[code] = mode
            self.cycle_counts[code] = cycles

        # LDA
        op(0xA9, self._lda, IMM, 2); op(0xA5, self._lda, ZP, 3)
        op(0xB5, self._lda, ZPX, 4); op(0xAD, self._lda, ABS, 4)
        op(0xBD, self._lda, ABX, 4); op(0xB9, self._lda, ABY, 4)
        op(0xA1, self._lda, IZX, 6); op(0xB1, self._lda, IZY, 5)

        # LDX
        op(0xA2, self._ldx, IMM, 2); op(0xA6, self._ldx, ZP, 3)
        op(0xB6, self._ldx, ZPY, 4); op(0xAE, self._ldx, ABS, 4)
        op(0xBE, self._ldx, ABY, 4)

        # LDY
        op(0xA0, self._ldy, IMM, 2); op(0xA4, self._ldy, ZP, 3)
        op(0xB4, self._ldy, ZPX, 4); op(0xAC, self._ldy, ABS, 4)
        op(0xBC, self._ldy, ABX, 4)

        # STA
        op(0x85, self._sta, ZP, 3); op(0x95, self._sta, ZPX, 4)
        op(0x8D, self._sta, ABS, 4); op(0x9D, self._sta, ABX, 5)
        op(0x99, self._sta, ABY, 5); op(0x81, self._sta, IZX, 6)
        op(0x91, self._sta, IZY, 6)

        # STX
        op(0x86, self._stx, ZP, 3); op(0x96, self._stx, ZPY, 4)
        op(0x8E, self._stx, ABS, 4)

        # STY
        op(0x84, self._sty, ZP, 3); op(0x94, self._sty, ZPX, 4)
        op(0x8C, self._sty, ABS, 4)

        # ADC
        op(0x69, self._adc, IMM, 2); op(0x65, self._adc, ZP, 3)
        op(0x75, self._adc, ZPX, 4); op(0x6D, self._adc, ABS, 4)
        op(0x7D, self._adc, ABX, 4); op(0x79, self._adc, ABY, 4)
        op(0x61, self._adc, IZX, 6); op(0x71, self._adc, IZY, 5)

        # SBC
        op(0xE9, self._sbc, IMM, 2); op(0xE5, self._sbc, ZP, 3)
        op(0xF5, self._sbc, ZPX, 4); op(0xED, self._sbc, ABS, 4)
        op(0xFD, self._sbc, ABX, 4); op(0xF9, self._sbc, ABY, 4)
        op(0xE1, self._sbc, IZX, 6); op(0xF1, self._sbc, IZY, 5)
        op(0xEB, self._sbc, IMM, 2)  # 非法 SBC 立即

        # CMP
        op(0xC9, self._cmp, IMM, 2); op(0xC5, self._cmp, ZP, 3)
        op(0xD5, self._cmp, ZPX, 4); op(0xCD, self._cmp, ABS, 4)
        op(0xDD, self._cmp, ABX, 4); op(0xD9, self._cmp, ABY, 4)
        op(0xC1, self._cmp, IZX, 6); op(0xD1, self._cmp, IZY, 5)

        # CPX
        op(0xE0, self._cpx, IMM, 2); op(0xE4, self._cpx, ZP, 3)
        op(0xEC, self._cpx, ABS, 4)

        # CPY
        op(0xC0, self._cpy, IMM, 2); op(0xC4, self._cpy, ZP, 3)
        op(0xCC, self._cpy, ABS, 4)

        # AND
        op(0x29, self._and, IMM, 2); op(0x25, self._and, ZP, 3)
        op(0x35, self._and, ZPX, 4); op(0x2D, self._and, ABS, 4)
        op(0x3D, self._and, ABX, 4); op(0x39, self._and, ABY, 4)
        op(0x21, self._and, IZX, 6); op(0x31, self._and, IZY, 5)

        # ORA
        op(0x09, self._ora, IMM, 2); op(0x05, self._ora, ZP, 3)
        op(0x15, self._ora, ZPX, 4); op(0x0D, self._ora, ABS, 4)
        op(0x1D, self._ora, ABX, 4); op(0x19, self._ora, ABY, 4)
        op(0x01, self._ora, IZX, 6); op(0x11, self._ora, IZY, 5)

        # EOR
        op(0x49, self._eor, IMM, 2); op(0x45, self._eor, ZP, 3)
        op(0x55, self._eor, ZPX, 4); op(0x4D, self._eor, ABS, 4)
        op(0x5D, self._eor, ABX, 4); op(0x59, self._eor, ABY, 4)
        op(0x41, self._eor, IZX, 6); op(0x51, self._eor, IZY, 5)

        # BIT
        op(0x24, self._bit, ZP, 3); op(0x2C, self._bit, ABS, 4)

        # ASL
        op(0x0A, self._asl, ACC, 2); op(0x06, self._asl, ZP, 5)
        op(0x16, self._asl, ZPX, 6); op(0x0E, self._asl, ABS, 6)
        op(0x1E, self._asl, ABX, 7)

        # LSR
        op(0x4A, self._lsr, ACC, 2); op(0x46, self._lsr, ZP, 5)
        op(0x56, self._lsr, ZPX, 6); op(0x4E, self._lsr, ABS, 6)
        op(0x5E, self._lsr, ABX, 7)

        # ROL
        op(0x2A, self._rol, ACC, 2); op(0x26, self._rol, ZP, 5)
        op(0x36, self._rol, ZPX, 6); op(0x2E, self._rol, ABS, 6)
        op(0x3E, self._rol, ABX, 7)

        # ROR
        op(0x6A, self._ror, ACC, 2); op(0x66, self._ror, ZP, 5)
        op(0x76, self._ror, ZPX, 6); op(0x6E, self._ror, ABS, 6)
        op(0x7E, self._ror, ABX, 7)

        # INC/DEC
        op(0xE6, self._inc, ZP, 5); op(0xF6, self._inc, ZPX, 6)
        op(0xEE, self._inc, ABS, 6); op(0xFE, self._inc, ABX, 7)
        op(0xC6, self._dec, ZP, 5); op(0xD6, self._dec, ZPX, 6)
        op(0xCE, self._dec, ABS, 6); op(0xDE, self._dec, ABX, 7)

        # INX/INY/DEX/DEY
        op(0xE8, self._inx, IMP, 2); op(0xC8, self._iny, IMP, 2)
        op(0xCA, self._dex, IMP, 2); op(0x88, self._dey, IMP, 2)

        # 分支
        op(0x90, self._bcc, REL, 2); op(0xB0, self._bcs, REL, 2)
        op(0xF0, self._beq, REL, 2); op(0xD0, self._bne, REL, 2)
        op(0x30, self._bmi, REL, 2); op(0x10, self._bpl, REL, 2)
        op(0x70, self._bvs, REL, 2); op(0x50, self._bvc, REL, 2)

        # JMP
        op(0x4C, self._jmp, ABS, 3); op(0x6C, self._jmp, IND, 5)

        # JSR/RTS/RTI
        op(0x20, self._jsr, ABS, 6); op(0x60, self._rts, IMP, 6)
        op(0x40, self._rti, IMP, 6)

        # 栈
        op(0x48, self._pha, IMP, 3); op(0x68, self._pla, IMP, 4)
        op(0x08, self._php, IMP, 3); op(0x28, self._plp, IMP, 4)

        # 传送
        op(0xAA, self._tax, IMP, 2); op(0xA8, self._tay, IMP, 2)
        op(0x8A, self._txa, IMP, 2); op(0x98, self._tya, IMP, 2)
        op(0xBA, self._tsx, IMP, 2); op(0x9A, self._txs, IMP, 2)

        # 标志
        op(0x18, self._clc, IMP, 2); op(0x38, self._sec, IMP, 2)
        op(0x58, self._cli, IMP, 2); op(0x78, self._sei, IMP, 2)
        op(0xD8, self._cld, IMP, 2); op(0xF8, self._sed, IMP, 2)
        op(0xB8, self._clv, IMP, 2)

        # BRK/NOP
        op(0x00, self._brk, IMP, 7); op(0xEA, self._nop, IMP, 2)

        # --- 常用非法指令 ---
        # LAX
        op(0xA7, self._lax, ZP, 3); op(0xB7, self._lax, ZPY, 4)
        op(0xAF, self._lax, ABS, 4); op(0xBF, self._lax, ABY, 4)
        op(0xA3, self._lax, IZX, 6); op(0xB3, self._lax, IZY, 5)

        # SAX
        op(0x87, self._sax, ZP, 3); op(0x97, self._sax, ZPY, 4)
        op(0x8F, self._sax, ABS, 4); op(0x83, self._sax, IZX, 6)

        # DCP
        op(0xC7, self._dcp, ZP, 5); op(0xD7, self._dcp, ZPX, 6)
        op(0xCF, self._dcp, ABS, 6); op(0xDF, self._dcp, ABX, 7)
        op(0xDB, self._dcp, ABY, 7); op(0xC3, self._dcp, IZX, 8)
        op(0xD3, self._dcp, IZY, 8)

        # ISB (ISC)
        op(0xE7, self._isb, ZP, 5); op(0xF7, self._isb, ZPX, 6)
        op(0xEF, self._isb, ABS, 6); op(0xFF, self._isb, ABX, 7)
        op(0xFB, self._isb, ABY, 7); op(0xE3, self._isb, IZX, 8)
        op(0xF3, self._isb, IZY, 8)

        # SLO
        op(0x07, self._slo, ZP, 5); op(0x17, self._slo, ZPX, 6)
        op(0x0F, self._slo, ABS, 6); op(0x1F, self._slo, ABX, 7)
        op(0x1B, self._slo, ABY, 7); op(0x03, self._slo, IZX, 8)
        op(0x13, self._slo, IZY, 8)

        # RLA
        op(0x27, self._rla, ZP, 5); op(0x37, self._rla, ZPX, 6)
        op(0x2F, self._rla, ABS, 6); op(0x3F, self._rla, ABX, 7)
        op(0x3B, self._rla, ABY, 7); op(0x23, self._rla, IZX, 8)
        op(0x33, self._rla, IZY, 8)

        # SRE
        op(0x47, self._sre, ZP, 5); op(0x57, self._sre, ZPX, 6)
        op(0x4F, self._sre, ABS, 6); op(0x5F, self._sre, ABX, 7)
        op(0x5B, self._sre, ABY, 7); op(0x43, self._sre, IZX, 8)
        op(0x53, self._sre, IZY, 8)

        # RRA
        op(0x67, self._rra, ZP, 5); op(0x77, self._rra, ZPX, 6)
        op(0x6F, self._rra, ABS, 6); op(0x7F, self._rra, ABX, 7)
        op(0x7B, self._rra, ABY, 7); op(0x63, self._rra, IZX, 8)
        op(0x73, self._rra, IZY, 8)

        # 非法 NOP（各种宽度）
        for code in [0x1A, 0x3A, 0x5A, 0x7A, 0xDA, 0xFA]:
            op(code, self._nop, IMP, 2)
        for code in [0x04, 0x44, 0x64]:
            op(code, self._illegal_nop, ZP, 3)
        for code in [0x14, 0x34, 0x54, 0x74, 0xD4, 0xF4]:
            op(code, self._illegal_nop, ZPX, 4)
        for code in [0x0C]:
            op(code, self._illegal_nop, ABS, 4)
        for code in [0x1C, 0x3C, 0x5C, 0x7C, 0xDC, 0xFC]:
            op(code, self._illegal_nop, ABX, 4)
        op(0x80, self._illegal_nop, IMM, 2)
        op(0x82, self._illegal_nop, IMM, 2)
        op(0x89, self._illegal_nop, IMM, 2)
        op(0xC2, self._illegal_nop, IMM, 2)
        op(0xE2, self._illegal_nop, IMM, 2)
