"""Wish2Board —— 面向 PCB 初学者的一句话硬件开发独立 Agent。

产品定义
--------
输入：一句自然语言（"我想要个能测温湿度、Type-C 供电的小板子"）
输出：一块能直接下单打样的板子

硬指标（做不到即玩具）：
    1. .eprj3 工程（原理图 + PCB，可在嘉立创EDA专业版打开编辑）
    2. DRC = 0 错误
    3. BOM 每颗料有真实立创编号且嘉立创贴片库有货
    4. Gerber + 坐标文件存在且非空
    5. 网表无漏件 / 无错连 / 无电源-地短接
    6. 中文网表审查报告

形态：独立 Agent（自带入口 + agent loop + Provider 抽象），
      将 lceda-pro CLI 作为执行工具调用，不寄生任何宿主。
"""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = ["__version__"]
