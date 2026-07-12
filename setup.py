"""
PyNES 安装配置
用法:
    pip install -e .                    # 开发模式安装
    python setup.py build_ext --inplace # Cython 编译加速（可选）
"""
from setuptools import setup, find_packages

try:
    from Cython.Build import cythonize
    from setuptools import Extension
    import numpy as np

    extensions = cythonize(
        [
            Extension("pynes.ppu", ["pynes/ppu.py"], include_dirs=[np.get_include()]),
            Extension("pynes.cpu", ["pynes/cpu.py"]),
            Extension("pynes.bus", ["pynes/bus.py"]),
            Extension("pynes.cartridge", ["pynes/cartridge.py"]),
            Extension("pynes.apu", ["pynes/apu.py"], include_dirs=[np.get_include()]),
            Extension("pynes.controller", ["pynes/controller.py"]),
            Extension("pynes.renderer", ["pynes/renderer.py"], include_dirs=[np.get_include()]),
        ],
        compiler_directives={
            "language_level": "3",
            "boundscheck": False,
            "wraparound": False,
            "cdivision": True,
        },
    )
except ImportError:
    extensions = []

setup(
    name="pynes",
    version="1.0.0",
    description="Python NES (Nintendo Entertainment System) Emulator",
    packages=find_packages(),
    python_requires=">=3.8",
    install_requires=[
        "pygame>=2.0",
        "numpy>=1.20",
        "sounddevice>=0.4",
    ],
    extras_require={
        "cython": ["cython>=0.29", "numpy>=1.20"],
    },
    entry_points={
        "console_scripts": [
            "pynes=pynes.__main__:main",
        ],
    },
    ext_modules=extensions,
)
