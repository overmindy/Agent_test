import os
import time
import datetime
import json
import math
import shutil
import pyautogui
from loguru import logger

# 引入 PIL 进行绘图
from PIL import Image, ImageDraw, ImageFont

from core.device import AndroidDevice, ComputerDevice
from core.executor import UniversalExecutor
from agents.doubao_adapter import DoubaoAgentAdapter

# --- Agent 工厂 ---
def create_agent(agent_name: str, **kwargs):
    if agent_name == "doubao":
        model_id = kwargs.get("model_id") or os.environ.get("DOUBAO_MODEL_ID")
        if not model_id:
            raise ValueError("请设置 DOUBAO_MODEL_ID 环境变量")
        return DoubaoAgentAdapter(
            model_id=model_id, 
            screen_size=kwargs.get("screen_size", (1080, 2400))
        )
    raise ValueError(f"未知的 Agent: {agent_name}")

class Recorder:
    """负责记录运行过程并绘制可视化轨迹"""
    def __init__(self, base_dir="records"):
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.run_dir = os.path.join(base_dir, f"run_{timestamp}")
        if not os.path.exists(self.run_dir):
            os.makedirs(self.run_dir)
        
        self.md_file = os.path.join(self.run_dir, "report.md")
        self.json_file = os.path.join(self.run_dir, "trace.jsonl")
        
        with open(self.md_file, "w", encoding="utf-8") as f:
            f.write(f"# Agent Execution Report\n")
            f.write(f"- Time: {timestamp}\n")
            f.write(f"- Log Dir: `{self.run_dir}`\n\n")
            f.write("---\n\n")

    def get_screenshot_path(self, step: int) -> str:
        # 原始截图路径
        return os.path.join(self.run_dir, f"step_{step:02d}.png")

    def _draw_arrow(self, draw, start, end, color='red', width=5):
        """辅助函数：画箭头"""
        x1, y1 = start
        x2, y2 = end
        # 画主线
        draw.line([start, end], fill=color, width=width)
        
        # 画箭头头部 (简单算法)
        # 计算角度
        angle = math.atan2(y2 - y1, x2 - x1)
        arrow_len = 20
        # 箭头两个翼的坐标
        p1 = (x2 - arrow_len * math.cos(angle - math.pi / 6),
              y2 - arrow_len * math.sin(angle - math.pi / 6))
        p2 = (x2 - arrow_len * math.cos(angle + math.pi / 6),
              y2 - arrow_len * math.sin(angle + math.pi / 6))
        
        draw.polygon([tuple(end), p1, p2], fill=color)

    def _annotate_image(self, original_path: str, action) -> str:
        """
        在截图上绘制动作轨迹
        返回: 标注后的图片路径 (例如 step_01_marked.png)
        """
        try:
            img = Image.open(original_path).convert("RGB")
            draw = ImageDraw.Draw(img, "RGBA") # RGBA 支持透明度
            w, h = img.size
            
            # 颜色定义
            COLOR_CLICK = (255, 0, 0, 200)   # 红色半透明
            COLOR_DRAG = (0, 0, 255, 200)    # 蓝色
            COLOR_TEXT = (255, 255, 0, 255)  # 黄色
            
            p = action.params
            cmd = action.action_type

            if cmd in ['click', 'long_press']:
                x, y = p.get('x', w//2), p.get('y', h//2)
                r = 30 # 半径
                # 画同心圆
                draw.ellipse((x-r, y-r, x+r, y+r), outline=COLOR_CLICK, width=4)
                draw.ellipse((x-5, y-5, x+5, y+5), fill=COLOR_CLICK)
                # 画十字准星
                draw.line((0, y, w, y), fill=(255, 0, 0, 50), width=1)
                draw.line((x, 0, x, h), fill=(255, 0, 0, 50), width=1)

            elif cmd in ['scroll', 'drag']:
                sx, sy = p.get('start_x', w//2), p.get('start_y', h//2)
                
                if cmd == 'drag':
                    ex, ey = p.get('end_x', sx), p.get('end_y', sy)
                    self._draw_arrow(draw, (sx, sy), (ex, ey), color=COLOR_DRAG)
                    # 起点画个点
                    draw.ellipse((sx-5, sy-5, sx+5, sy+5), fill=COLOR_DRAG)
                
                elif cmd == 'scroll':
                    # scroll 比较特殊，如果没有终点，我们就根据 direction 画一个虚拟箭头
                    direction = p.get('direction', 'down')
                    dist = 300 # 示意长度
                    ex, ey = sx, sy
                    
                    # 注意：scroll down 意味着手指向上划，屏幕内容向下动
                    # 这里我们画“手指移动方向”比较直观
                    if direction == 'down': ey -= dist
                    elif direction == 'up': ey += dist
                    elif direction == 'left': ex += dist
                    elif direction == 'right': ex -= dist
                    
                    self._draw_arrow(draw, (sx, sy), (ex, ey), color=(0, 255, 0, 200))

            elif cmd == 'type':
                text = p.get('text', '')
                # 在底部画一个半透明黑条显示文字
                draw.rectangle((0, h-100, w, h), fill=(0, 0, 0, 150))
                # 简单居中写字 (默认字体可能很小，可以用 ImageFont.truetype 加载系统字体，这里用默认)
                try:
                    # 尝试加载大一点的字体 (Windows/Linux 路径可能不同，这里作为备选)
                    font = ImageFont.truetype("arial.ttf", 40)
                except:
                    font = ImageFont.load_default()
                
                draw.text((50, h-80), f"Type: {text}", fill=COLOR_TEXT, font=font)

            # 保存标注后的图片
            marked_path = original_path.replace(".png", "_marked.png")
            img.save(marked_path)
            return marked_path

        except Exception as e:
            logger.warning(f"绘图失败: {e}")
            return original_path # 如果失败，返回原图

    def log_step(self, step: int, instruction: str, screenshot_path: str, action):
        """记录步骤并生成 Markdown"""
        
        # 1. 生成带标注的图片
        marked_path = self._annotate_image(screenshot_path, action)
        marked_filename = os.path.basename(marked_path)
        
        # 2. 写入 JSONL
        record = {
            "step": step,
            "timestamp": datetime.datetime.now().isoformat(),
            "instruction": instruction,
            "screenshot": os.path.basename(screenshot_path),
            "marked_screenshot": marked_filename,
            "thought": action.thought,
            "action_type": action.action_type,
            "params": action.params
        }
        with open(self.json_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        # 3. 写入 Markdown (使用标注后的图)
        with open(self.md_file, "a", encoding="utf-8") as f:
            f.write(f"## Step {step}\n")
            if instruction:
                f.write(f"**Task**: `{instruction}`\n\n")
            
            # 展示两列：原图 vs 动作图 (可选，这里只展示动作图更清晰)
            # f.write(f"| Observation | Action |\n|---|---|\n")
            # f.write(f"| <img src='{os.path.basename(screenshot_path)}' width='200' /> | <img src='{marked_filename}' width='200' /> |\n\n")
            
            # 单图展示模式：
            f.write(f"<img src='{marked_filename}' width='350' />\n\n")
            
            f.write(f"> **Thought**: {action.thought}\n\n")
            f.write(f"- **Action**: `{action.action_type}`\n")
            f.write(f"- **Params**: `{action.params}`\n")
            f.write("---\n\n")

# --- 主程序 ---
def main():
    logger.add("logs/agent_run.log", rotation="10 MB")
    
    print("=== GUI Agent 轨迹可视化版 ===")
    choice = input("1. Android\n2. PC\n请选择: ").strip()
    task_desc = input("任务描述: ").strip()
    
    # 初始化 Recorder
    recorder = Recorder()
    logger.info(f"Report: {recorder.md_file}")

    # 初始化设备
    if choice == "1":
        device = AndroidDevice(input("Device ID: ").strip() or None)
        screen_size = (1080, 2400)
    else:
        device = ComputerDevice()
        screen_size = pyautogui.size()

    # 初始化 Agent
    try:
        agent = create_agent("doubao", screen_size=screen_size)
        agent.reset()
    except Exception as e:
        logger.error(str(e))
        return

    # 循环
    MAX_STEPS = 20
    step = 0
    
    try:
        while step < MAX_STEPS:
            step += 1
            logger.info(f"--- Step {step}/{MAX_STEPS} ---")
            
            # 1. 截图 (Raw)
            ss_path = recorder.get_screenshot_path(step)
            device.capture_screenshot(ss_path)
            
            # 2. 预测
            instruction = task_desc if step == 1 else ""
            try:
                action = agent.predict(ss_path, instruction)
            except Exception as e:
                logger.error(f"Predict Error: {e}")
                break
            
            # 3. 记录 (在这里进行绘图标注)
            recorder.log_step(step, instruction, ss_path, action)
            logger.debug(f"Action: {action.action_type} {action.params}")

            # 4. 执行
            if UniversalExecutor.execute(action, device):
                break
                
            time.sleep(3)
            
    except KeyboardInterrupt:
        logger.warning("Stopped by user")
    finally:
        print(f"\n[完成] 报告已生成: {recorder.md_file}")

if __name__ == "__main__":
    main()