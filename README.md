# PyNES

一个用纯 Python 编写的 NES (Nintendo Entertainment System / FC) 模拟器。

支持大部分经典 NES 游戏，实现了完整的 CPU、PPU、APU 模拟以及多种 Mapper。

## 快速开始

```bash
# 安装依赖
pip install -r requirements.txt

# 运行游戏
python -m pynes <rom_file.nes>

# 指定窗口缩放倍数 (默认 3x, 即 768x720)
python -m pynes <rom_file.nes> --scale 4
```

### 按键映射

| 按键 | 功能 |
|------|------|
| 方向键 | 十字键 |
| Z | A 按钮 |
| X | B 按钮 |
| Enter | Start |
| Right Shift | Select |
| P | 暂停 |
| R | 复位 |
| ESC | 退出 |

## 项目结构

```
pynes/
├── pynes/
│   ├── __init__.py      # 包定义
│   ├── __main__.py      # 主程序入口 (python -m pynes)
│   ├── cpu.py           # MOS 6502 CPU (Ricoh 2A03)
│   ├── ppu.py           # 图形处理单元 (2C02)
│   ├── apu.py           # 音频处理单元
│   ├── bus.py           # 系统总线
│   ├── cartridge.py     # 卡带与 Mapper 实现
│   ├── controller.py    # 手柄控制器
│   └── renderer.py      # Pygame 渲染输出
├── setup.py             # 安装配置 (支持 Cython 编译加速)
├── requirements.txt     # 依赖列表
├── LICENSE
└── README.md
```

## NES 硬件架构原理

NES 于 1983 年由任天堂推出，其硬件架构简洁而精巧。整台机器围绕几个核心芯片协作运行：

```
┌─────────────────────────────────────────────────────┐
│                    NES 系统架构                       │
│                                                     │
│  ┌─────────┐    CPU Bus     ┌───────────────────┐  │
│  │  2A03   │◄──────────────►│    Cartridge      │  │
│  │ (CPU +  │                │  (PRG ROM + CHR)  │  │
│  │  APU)   │                └────────┬──────────┘  │
│  └────┬────┘                         │             │
│       │                              │ PPU Bus     │
│       │ 寄存器读写                    │             │
│       │                     ┌────────▼──────────┐  │
│       └────────────────────►│      2C02         │  │
│                             │     (PPU)         │  │
│                             └────────┬──────────┘  │
│                                      │             │
│                              视频信号输出            │
│                                      ▼             │
│                              ┌──────────────┐      │
│                              │    显示器     │      │
│                              └──────────────┘      │
└─────────────────────────────────────────────────────┘
```

### CPU — Ricoh 2A03

NES 的 CPU 是 Ricoh 2A03，本质上是一颗 **MOS 6502** 的变体，主频 1.789773 MHz (NTSC)。

**核心特性：**
- 8 位数据总线，16 位地址总线（可寻址 64KB）
- 3 个通用寄存器：A (累加器)、X、Y (变址寄存器)
- 栈指针 SP 固定在 $0100-$01FF 页
- 状态寄存器 P：N(负) V(溢) - - D(十进制，NES中禁用) I(中断禁止) Z(零) C(进位)
- 支持 13 种寻址模式
- 无 BCD (十进制) 模式——这是与标准 6502 的唯一区别

**CPU 内存映射：**

| 地址范围 | 用途 |
|----------|------|
| $0000-$07FF | 2KB 内部 RAM（$0800-$1FFF 为镜像） |
| $2000-$2007 | PPU 寄存器（$2008-$3FFF 为镜像） |
| $4000-$4017 | APU 与 I/O 寄存器 |
| $4020-$FFFF | 卡带空间（PRG ROM / RAM） |

**中断机制：**
- **NMI** (不可屏蔽中断)：PPU 每帧 VBlank 开始时触发，是游戏主循环的驱动力
- **IRQ** (可屏蔽中断)：APU 帧计数器或 Mapper 产生，用于精确定时
- **RESET**：上电复位，从 $FFFC 读取入口地址

### PPU — Picture Processing Unit (2C02)

PPU 是 NES 的图形引擎，负责将图案表(Pattern Table)、命名表(Nametable)和精灵数据组合渲染成 256×240 的画面。

**渲染原理：**

PPU 以扫描线为单位工作。每帧 262 条扫描线（NTSC），其中：
- 第 -1 行：预渲染行（清除标志位，恢复滚动寄存器）
- 第 0-239 行：可见行（逐行渲染背景 + 精灵）
- 第 241 行：VBlank 开始（设置 VBlank 标志，触发 NMI）
- 第 242-260 行：VBlank 期间（CPU 在此时更新 VRAM）

**背景渲染流程：**

```
Pattern Table (图案表)        Nametable (命名表)         Attribute Table (属性表)
存储 8x8 像素 Tile 图案       32x30 网格，每格引用       每 2x2 Tile 区域指定
每 Tile 2个位平面 = 4色索引   一个 Pattern Table ID     调色板组（4选1）
     │                            │                          │
     └────────────┬───────────────┘──────────────────────────┘
                  ▼
          组合成 2-bit 像素 + 2-bit 调色板选择 = 4-bit 颜色索引
                  │
                  ▼
            Palette RAM (调色板)
            每组4色，共4个背景调色板
                  │
                  ▼
          最终 RGB 颜色 (64色系统调色板)
```

**精灵系统：**
- OAM (Object Attribute Memory) 存储 64 个精灵的信息
- 每个精灵：Y坐标、Tile编号、属性(翻转/优先级/调色板)、X坐标
- 每条扫描线最多显示 8 个精灵（超出时设置溢出标志）
- 支持 8×8 和 8×16 两种精灵尺寸
- **Sprite 0 Hit**：精灵0与背景像素重叠时设置标志，用于实现分屏滚动

**VRAM 镜像：**

PPU 有 2KB VRAM 用于 Nametable，但地址空间有 4 个 Nametable 位置。卡带硬件决定镜像方式：
- 水平镜像：上下两屏相同，适合横版卷轴
- 垂直镜像：左右两屏相同，适合纵版卷轴
- 四屏：需要卡带上额外 RAM
- 单屏：固定显示一个 Nametable

### APU — Audio Processing Unit

APU 集成在 2A03 芯片内，提供 5 个音频通道：

| 通道 | 类型 | 特性 |
|------|------|------|
| Pulse 1 | 脉冲波 | 4种占空比 (12.5%, 25%, 50%, 75%)，支持 Sweep 频率扫描 |
| Pulse 2 | 脉冲波 | 同上，Sweep 计算略有差异 |
| Triangle | 三角波 | 固定音量，无占空比控制，音色柔和 |
| Noise | 噪声 | 15-bit LFSR 伪随机，两种模式（长/短序列） |
| DMC | 差分调制 | 1-bit Delta PCM 采样回放，用于语音/鼓点 |

**帧计数器 (Frame Counter)：**

APU 使用帧计数器驱动各通道的包络(Envelope)、长度计数器(Length Counter)和扫频(Sweep)：
- 4步模式：每帧触发4次（240Hz），在步骤1和3 clock 包络/线性计数器，在步骤2和4 clock 长度/扫频
- 5步模式：每帧5次，无 IRQ

**混音：**

NES 使用非线性混音公式：
```
pulse_out  = 95.52 / (8128.0 / (pulse1 + pulse2) + 100)
tnd_out    = 163.67 / (24329.0 / (3*triangle + 2*noise + dmc) + 100)
output     = pulse_out + tnd_out
```

### Bus — 系统总线

总线是各组件通信的桥梁。在真实硬件中 CPU 和 PPU 有各自独立的地址总线：

- **CPU Bus**：CPU 通过它访问 RAM、PPU 寄存器、APU、手柄和卡带 PRG ROM
- **PPU Bus**：PPU 通过它访问 Pattern Table（卡带 CHR ROM/RAM）和 Nametable（VRAM）

**时钟同步：**

本模拟器采用 Scanline-based 同步策略：
1. 每条扫描线执行约 114 个 CPU 周期（341 PPU 周期 ÷ 3）
2. 执行完 CPU 周期后，PPU 渲染该扫描线
3. 每帧 262 条扫描线循环

这比逐周期精确模拟（cycle-accurate）性能高很多，同时对绝大多数游戏已经足够准确。

### Cartridge — 卡带与 Mapper

NES 卡带不只是存储介质，它是系统架构的一部分。卡带硬件可以包含：
- PRG ROM：程序代码（CPU 地址空间 $8000-$FFFF）
- CHR ROM/RAM：图案数据（PPU 地址空间 $0000-$1FFF）
- PRG RAM：存档用 SRAM（通常 $6000-$7FFF）
- Mapper 芯片：Bank Switching 逻辑

**iNES 文件格式：**

```
偏移   内容
0-3    "NES\x1A" 魔数
4      PRG ROM 大小 (16KB 为单位)
5      CHR ROM 大小 (8KB 为单位, 0 = CHR RAM)
6      Flags 6: 镜像方式、Mapper 低4位
7      Flags 7: Mapper 高4位
16+    PRG ROM 数据，紧跟 CHR ROM 数据
```

**Mapper 支持：**

| Mapper | 名称 | 说明 | 代表游戏 |
|--------|------|------|----------|
| 0 | NROM | 无切换，最大 32KB PRG + 8KB CHR | 超级马里奥兄弟、大金刚 |
| 1 | MMC1 | 串行写入控制 PRG/CHR 切换 | 塞尔达传说、洛克人2 |
| 2 | UxROM | 16KB PRG 切换，固定最后 bank | 魂斗罗、恶魔城 |
| 3 | CNROM | CHR bank 切换 | 所罗门之锁 |
| 4 | MMC3 | 细粒度 8KB PRG + 1/2KB CHR 切换，扫描线 IRQ | 超级马里奥兄弟3、忍者龙剑传 |

Mapper 4 (MMC3) 是最复杂也最常用的 Mapper，它通过监控 PPU 地址线变化来产生精确的扫描线 IRQ，让游戏可以在一帧内改变滚动位置实现分屏效果。

### Controller — 手柄

NES 标准手柄有 8 个按钮：A、B、Select、Start、上、下、左、右。

手柄通过移位寄存器与 CPU 通信：
1. CPU 写入 $4016 bit0=1：锁存(Strobe)当前按键状态
2. CPU 写入 $4016 bit0=0：结束锁存
3. CPU 逐次读取 $4016：每次返回一个按钮状态（移位输出）

## 模拟器工作流程

```
加载 ROM (iNES 解析)
        │
        ▼
  初始化各组件 (CPU/PPU/APU/Bus/Controller)
        │
        ▼
    CPU Reset (从 $FFFC 读取 PC)
        │
        ▼
┌───────────────────────────────┐
│         主循环 (每帧)          │
│                               │
│  for scanline in 262:         │
│    ├─ CPU 执行 ~114 周期      │
│    ├─ APU 同步 clock          │
│    └─ PPU 渲染该扫描线         │
│         │                     │
│    if scanline == 241:        │
│         触发 NMI              │
│         │                     │
│  帧完成 → 输出到屏幕           │
│  处理手柄输入                  │
│  限制 60 FPS                  │
└───────────────────────────────┘
```

## 性能优化

本项目采用了以下策略提升 Python 实现的性能：

1. **Scanline-based 渲染**：PPU 不逐像素模拟，而是按扫描线批量处理 256 个像素
2. **NumPy 加速**：帧缓冲和调色板查找使用 numpy 数组
3. **查找表**：CPU 指令表、APU 混合表预计算避免运行时开销
4. **Cython 可选编译**：通过 `python setup.py build_ext --inplace` 将热点模块编译为 C 扩展

## 依赖

- **Python** >= 3.8
- **pygame** >= 2.0 — 窗口显示与输入处理
- **numpy** >= 1.20 — 帧缓冲与数值计算
- **sounddevice** >= 0.4 — 音频输出

可选：
- **Cython** >= 0.29 — 编译加速

## 安装

```bash
# 克隆仓库
git clone https://github.com/miloira/pynes.git
cd pynes

# 安装依赖
pip install -r requirements.txt

# (可选) 开发模式安装，支持 pynes 命令
pip install -e .

# (可选) Cython 编译加速
pip install cython
python setup.py build_ext --inplace
```

## 运行

```bash
# 方式一：模块运行
python -m pynes path/to/game.nes

# 指定窗口大小 (缩放倍数 1-5)
python -m pynes path/to/game.nes --scale 2   # 512x480
python -m pynes path/to/game.nes -s 4        # 1024x960

# 方式二：安装后直接运行
pynes path/to/game.nes --scale 3
```

## 已知限制

- 仅支持 NTSC 制式
- Mapper 覆盖有限 (0/1/2/3/4)，部分游戏不支持
- Scanline-based 渲染对少数依赖 mid-scanline 效果的游戏不够精确
- 纯 Python 性能有限，复杂场景可能无法满帧（建议使用 Cython 编译）

## 许可证

MIT License
