"""
NES 模拟器 - 主程序入口
使用方法: python -m pynes <rom_file.nes> [--scale N]
"""
import sys
import os
import argparse
import pygame

from pynes.cpu import CPU
from pynes.ppu import PPU
from pynes.apu import APU
from pynes.bus import Bus
from pynes.cartridge import Cartridge
from pynes.controller import Controller
from pynes.renderer import Renderer


class NES:
    def __init__(self, rom_path, scale=3, width=None, height=None):
        self.bus = Bus()
        self.cpu = CPU(self.bus)
        self.ppu = PPU(self.bus)
        self.apu = APU(self.bus)
        self.cartridge = Cartridge(rom_path)
        self.controller1 = Controller()
        self.controller2 = Controller()

        self.bus.connect(
            self.cpu, self.ppu, self.apu,
            self.cartridge,
            self.controller1, self.controller2
        )

        rom_name = os.path.splitext(os.path.basename(rom_path))[0]
        self.renderer = Renderer(
            width=width, height=height, scale=scale,
            title=f"NES - {rom_name}"
        )
        self.cpu.reset()
        self.running = True
        self.paused = False

    def run(self):
        try:
            while self.running:
                self._handle_events()

                if not self.paused:
                    self.ppu.frame_ready = False
                    self.bus.run_frame()
                    self.apu.get_audio_chunk()
                    self.renderer.render_frame(self.ppu.frame_buffer)

                    fps = self.renderer.get_fps()
                    if fps > 0:
                        self.renderer.set_title(f"NES - {fps:.1f} FPS")

                self.renderer.limit_fps(60)
        except KeyboardInterrupt:
            pass
        finally:
            self.apu.cleanup()
            self.renderer.cleanup()

    def _handle_events(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    self.running = False
                elif event.key == pygame.K_p:
                    self.paused = not self.paused
                elif event.key == pygame.K_r:
                    self.cpu.reset()

        keys = pygame.key.get_pressed()
        self.controller1.buttons = [
            keys[pygame.K_z],        # A
            keys[pygame.K_x],        # B
            keys[pygame.K_RSHIFT],   # Select
            keys[pygame.K_RETURN],   # Start
            keys[pygame.K_UP],       # Up
            keys[pygame.K_DOWN],     # Down
            keys[pygame.K_LEFT],     # Left
            keys[pygame.K_RIGHT],    # Right
        ]


def main():
    parser = argparse.ArgumentParser(
        prog="pynes",
        description="PyNES - Python NES 模拟器"
    )
    parser.add_argument("rom", help="ROM 文件路径 (.nes)")
    parser.add_argument(
        "--scale", "-s", type=int, default=3,
        help="窗口缩放倍数 (默认: 3)，与 --width/--height 互斥"
    )
    parser.add_argument(
        "--width", "-W", type=int, default=None,
        help="窗口宽度 (像素)，指定后忽略 --scale"
    )
    parser.add_argument(
        "--height", "-H", type=int, default=None,
        help="窗口高度 (像素)，指定后忽略 --scale"
    )

    args = parser.parse_args()

    rom_path = args.rom
    if not os.path.exists(rom_path):
        print(f"错误: 文件不存在 - {rom_path}")
        sys.exit(1)

    scale = max(1, args.scale)
    width = args.width
    height = args.height

    print(f"加载 ROM: {rom_path}")
    if width or height:
        w = width or int((height / 240) * 256)
        h = height or int((width / 256) * 240)
        print(f"  窗口大小: {w}x{h}")
    else:
        print(f"  窗口大小: {256 * scale}x{240 * scale} ({scale}x)")

    try:
        nes = NES(rom_path, scale=scale, width=width, height=height)
        cart = nes.cartridge
        print(f"  PRG ROM: {cart.prg_rom_size * 16}KB")
        print(f"  CHR {'RAM' if cart.chr_is_ram else 'ROM'}: "
              f"{max(cart.chr_rom_size, 1) * 8}KB")
        print(f"  Mapper: {cart.mapper_id}")
        print(f"  镜像: {'垂直' if cart.mirror == 1 else '水平'}")
        print()
        print("开始运行...")
        nes.run()
    except Exception as e:
        print(f"错误: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()
