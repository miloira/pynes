"""
NES 渲染器 - 使用 pygame 显示
"""
import pygame
import numpy as np


class Renderer:
    """Pygame 渲染器"""

    NES_WIDTH = 256
    NES_HEIGHT = 240

    def __init__(self, width=None, height=None, scale=3, title="NES Emulator"):
        """
        初始化渲染器。

        参数:
            width: 窗口宽度（像素）。若指定则忽略 scale。
            height: 窗口高度（像素）。若指定则忽略 scale。
            scale: 缩放倍数（仅在 width/height 未指定时生效）。
            title: 窗口标题。
        """
        if width or height:
            self.display_width = width or int((height / self.NES_HEIGHT) * self.NES_WIDTH)
            self.display_height = height or int((width / self.NES_WIDTH) * self.NES_HEIGHT)
        else:
            self.display_width = self.NES_WIDTH * scale
            self.display_height = self.NES_HEIGHT * scale

        pygame.init()
        self.screen = pygame.display.set_mode(
            (self.display_width, self.display_height)
        )
        pygame.display.set_caption(title)
        self.clock = pygame.time.Clock()
        self.surface = pygame.Surface((self.NES_WIDTH, self.NES_HEIGHT))

    def render_frame(self, frame_buffer):
        pygame.surfarray.blit_array(self.surface, frame_buffer.swapaxes(0, 1))
        scaled = pygame.transform.scale(
            self.surface, (self.display_width, self.display_height)
        )
        self.screen.blit(scaled, (0, 0))
        pygame.display.flip()

    def set_title(self, title):
        pygame.display.set_caption(title)

    def limit_fps(self, fps=60):
        return self.clock.tick(fps)

    def get_fps(self):
        return self.clock.get_fps()

    def cleanup(self):
        pygame.quit()
