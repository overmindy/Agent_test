import os
import base64
import re
from turtle import pd
from typing import List, Dict, Optional, Tuple, Union
from dataclasses import dataclass
from volcenginesdkarkruntime import Ark
import dotenv

dotenv.load_dotenv()

# 手机 GUI 任务场景的提示词模板
PHONE_USE_DOUBAO = '''
You are a GUI agent. You are given a task and your action history, with screenshots. You need to perform the next action to complete the task. 
## Output Format
```
Thought: ...
Action: ...
```

## Action Space
click(point='<point>x1 y1</point>')
long_press(point='<point>x1 y1</point>')
type(content='') #If you want to submit your input, use "\\n" at the end of `content`.
scroll(point='<point>x1 y1</point>', direction='down or up or right or left')
open_app(app_name=\'\')
drag(start_point='<point>x1 y1</point>', end_point='<point>x2 y2</point>')
press_home()
press_back()
finished(content='xxx') # Use escape characters \\', \\", and \\n in content part to ensure we can parse the content in normal python string format.

## Note
- Use {language} in `Thought` part.
- Write a small plan and finally summarize your next action (with its target element) in one sentence in `Thought` part.

## User Instruction
{instruction}
'''

@dataclass
class MobileAction:
    """
    定义手机操作的动作类
    """
    action_type: str  # click, long_press, type, scroll, open_app, drag, press_home, press_back, finished, error
    point: Optional[Tuple[int, int]] = None
    end_point: Optional[Tuple[int, int]] = None
    direction: Optional[str] = None
    content: Optional[str] = None
    app_name: Optional[str] = None
    thought: str = ""      # 模型输出的思考过程
    raw_response: str = "" # 原始回复

    def __repr__(self):
        attrs = []
        if self.point: attrs.append(f"point={self.point}")
        if self.end_point: attrs.append(f"end={self.end_point}")
        if self.direction: attrs.append(f"dir='{self.direction}'")
        if self.content: attrs.append(f"content='{self.content}'")
        if self.app_name: attrs.append(f"app='{self.app_name}'")
        return f"MobileAction(type='{self.action_type}', {', '.join(attrs)})"

class DoubaoAgent:
    def __init__(self, 
                 model_id: str, 
                 api_key: str = None, 
                 screen_size: Tuple[int, int] = (1080, 2400),
                 language: str = "Chinese"):
        """
        初始化 Agent
        :param model_id:火山引擎的模型接入点 ID (Endpoint ID)
        :param api_key: API Key，如果不传则默认从环境变量 ARK_API_KEY 读取
        :param screen_size: 手机屏幕分辨率 (宽, 高)，用于坐标转换
        :param language: 模型思考语言，默认中文
        """
        self.client = Ark(api_key=api_key or os.environ.get("ARK_API_KEY"))
        self.model_id = model_id
        self.screen_width, self.screen_height = screen_size
        self.language = language
        
        self.messages: List[Dict] = []
        self.max_history_images = 5 # 文档建议最多保留5张历史截图

    def reset(self):
        """清空历史消息，重置会话"""
        self.messages = []
        print("[Agent] History reset.")

    def _encode_image(self, image_source: Union[str, bytes]) -> str:
        """Helper: 将图片路径或二进制转换为Base64字符串"""
        if isinstance(image_source, str):
            if os.path.exists(image_source):
                with open(image_source, "rb") as f:
                    return base64.b64encode(f.read()).decode('utf-8')
            return image_source # 假设已经是base64
        elif isinstance(image_source, bytes):
            return base64.b64encode(image_source).decode('utf-8')
        raise ValueError("Invalid image source")

    def _convert_coordinate(self, point_str: str) -> Tuple[int, int]:
        """Helper: 解析 <point>x y</point> 并转换为绝对坐标"""
        # 提取数字
        nums = re.findall(r'\d+', point_str)
        if len(nums) >= 2:
            x_rel, y_rel = int(nums[0]), int(nums[1])
            # 归一化坐标转换 (模型输出通常基于 1000x1000)
            x_abs = int((x_rel / 1000.0) * self.screen_width)
            y_abs = int((y_rel / 1000.0) * self.screen_height)
            return (x_abs, y_abs)
        return (0, 0)

    def _parse_response(self, response: str) -> MobileAction:
        """
        解析模型输出，增强了对 scroll 参数的鲁棒性
        """
        # 1. 提取 Thought (可选)
        thought = ""
        thought_match = re.search(r'Thought:(.*?)(?=Action:|$)', response, re.DOTALL | re.IGNORECASE)
        if thought_match:
            thought = thought_match.group(1).strip()

        # 2. 提取 Action 部分
        action_text = response
        if "Action:" in response:
            action_text = response.split("Action:")[-1].strip()
        
        # 清理 Markdown 和空白
        action_text = action_text.replace("```", "").strip()

        # 3. 匹配函数名和参数区: func_name(parameters)
        match = re.match(r'(\w+)\((.*)\)', action_text, re.DOTALL) # re.DOTALL 防止参数换行导致匹配失败
        if not match:
            return MobileAction(action_type="unknown", thought=thought, raw_response=response)

        action_type = match.group(1)
        params_str = match.group(2)
        
        # 初始化 Action
        action = MobileAction(action_type=action_type, thought=thought, raw_response=response)

        # --- 解析参数 (增强版) ---

        # 1. 解析 point / start_box
        # 兼容: point=, start_point=, start_box=, box=
        point_match = re.search(r"(?:point|start_point|start_box|box)=['\"](<point>.*?</point>)['\"]", params_str)
        if point_match:
            action.point = self._convert_coordinate(point_match.group(1))
        else:
            # 【兜底策略】: 如果没找到 key=value 格式，但字符串里确实有 <point>，直接抓第一个
            # 应对: scroll(direction='down', '<point>100 200</point>') 这种非法但常见的输出
            fallback_match = re.search(r"(<point>.*?</point>)", params_str)
            if fallback_match:
                # 注意：如果是 drag，这里可能会把 start 和 end 搞混，但在 scroll 场景下通常只有一个点，所以安全
                action.point = self._convert_coordinate(fallback_match.group(1))

        # 2. 解析 end_point (用于 drag)
        end_point_match = re.search(r"(?:end_point|end_box)=['\"](<point>.*?</point>)['\"]", params_str)
        if end_point_match:
            action.end_point = self._convert_coordinate(end_point_match.group(1))

        # 3. 解析 content (用于 type, finished)
        # 使用非贪婪匹配 .*?
        content_match = re.search(r"content=['\"](.*?)['\"]", params_str, re.DOTALL)
        if content_match:
            action.content = content_match.group(1)

        # 4. 解析 direction (用于 scroll)
        dir_match = re.search(r"direction=['\"](\w+)['\"]", params_str)
        if dir_match:
            action.direction = dir_match.group(1)

        # 5. 解析 app_name (用于 open_app)
        app_match = re.search(r"app_name=['\"](.*?)['\"]", params_str)
        if app_match:
            action.app_name = app_match.group(1)

        return action

    def _manage_history(self):
        """
        维护历史记录 (最终优化版)：
        1. 始终保留 System Prompt (index 0)。
        2. 始终保留所有的 Assistant 回复 (保留思考链路)。
        3. 始终保留 User 的文本指令。
        4. 仅保留最近的 N 张截图。
        5. 动作：
           - 对于超出的旧截图，直接从 content 列表里移除。
           - 如果移除图片后该 User 消息变为空（说明原来只有图没字），则物理删除整条消息。
        """
        if not self.messages:
            return

        # 1. 扫描所有包含图片的 User 消息的索引
        # 我们只关心 message 列表里的绝对索引
        image_msg_indices = []
        for i, msg in enumerate(self.messages):
            if msg['role'] == 'user' and isinstance(msg['content'], list):
                if any(item.get('type') == 'image_url' for item in msg['content']):
                    image_msg_indices.append(i)

        # 2. 计算需要清理多少个旧消息中的图片
        excess_count = len(image_msg_indices) - self.max_history_images
        
        if excess_count <= 0:
            return

        print(f"[DoubaoDriver] Pruning {excess_count} old images...")

        # 3. 记录需要彻底删除的消息索引 (倒序删除防止索引偏移)
        indices_to_delete = []

        # 4. 遍历前 excess_count 个包含图片的消息（也就是最旧的那几条）
        for i in range(excess_count):
            msg_idx = image_msg_indices[i]
            msg = self.messages[msg_idx]
            
            # 过滤掉 image_url，只保留 text
            new_content = [item for item in msg['content'] if item.get('type') != 'image_url']
            
            # 检查剩下的是否包含有效文本
            has_text = any(item.get('type') == 'text' and item.get('text', '').strip() for item in new_content)
            
            if has_text:
                # 情况A: 有文字，只更新 content，去图留文
                self.messages[msg_idx]['content'] = new_content
            else:
                # 情况B: 没文字了（原来是纯图），标记删除整条消息
                indices_to_delete.append(msg_idx)

        # 5. 物理删除空消息
        # 必须倒序删除，否则删除前面的会改变后面的索引
        if indices_to_delete:
            for idx in sorted(indices_to_delete, reverse=True):
                del self.messages[idx]
                print(f"[DoubaoDriver] Deleted empty user message at index {idx}")

    def predict(self, image_path: str, task_description: str = "") -> MobileAction:
        """
        执行预测 (带重试机制)
        :param image_path: 截图的文件路径
        :param task_description: 任务描述。
        :return: MobileAction 对象
        """
        import time  # 确保导入 time

        base64_img = self._encode_image(image_path)

        img_format = image_path.split('.')[-1] if '.' in image_path else 'jpeg'
        
        # --- 1. 构造 System Prompt (仅首轮) ---
        if not self.messages:
            if not task_description:
                raise ValueError("Task description is required for the first turn.")
            
            system_content = PHONE_USE_DOUBAO.format(
                instruction=task_description, 
                language=self.language
            )
            self.messages.append({"role": "user", "content": system_content})
        
        # --- 2. 构造当前轮次的用户消息 (图片) ---
        content_list = []
        
        # 注释掉的 Instruction 逻辑保持您的原样
        # if len(self.messages) > 1 and task_description:
        #     content_list.append({"type": "text", "text": f"Instruction: {task_description}"})
            
        content_list.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/{img_format};base64,{base64_img}"}
        })

        self.messages.append({
            "role": "user",
            "content": content_list
        })

        # --- 3. 历史记录裁剪 ---
        self._manage_history()

        # --- 4. 调用 API (带重试循环) ---
        max_retries = 3
        retry_delay = 2  # 重试间隔(秒)

        for attempt in range(max_retries):
            try:
                print(f"[Agent] Sending request... (Attempt {attempt + 1}/{max_retries}, History len: {len(self.messages)})")
                
                completion = self.client.chat.completions.create(
                    model=self.model_id,
                    messages=self.messages,
                    temperature=0.0,
                    top_p=0.7,
                    timeout=1200,
                    thinking={
                        "type": "disabled"
                    }
                )
                
                # 检查 choice 是否存在
                if not completion.choices:
                    print(f"[Agent] Warning: No choices returned. Retrying...")
                    time.sleep(retry_delay)
                    continue

                response_text = completion.choices[0].message.content

                # 检查内容是否为空
                if not response_text or not response_text.strip():
                    print(f"[Agent] Warning: Empty response text received. Retrying...")
                    time.sleep(retry_delay)
                    continue

                # --- 成功获取结果 ---
                print(f"[Agent] Response: {response_text}")

                # 5. 更新历史 (只有成功了才加进去)
                self.messages.append({"role": "assistant", "content": response_text})

                # 6. 解析结果
                return self._parse_response(response_text)

            except Exception as e:
                print(f"[Agent] Error on attempt {attempt + 1}: {e}")
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
                else:
                    # 最后一次尝试也失败
                    return MobileAction(action_type="error", raw_response=f"Failed after {max_retries} retries. Error: {str(e)}")

        # 如果循环结束仍未返回 (比如一直收到空包)
        return MobileAction(action_type="error", raw_response="Empty response received after max retries.")

# --- 使用示例 ---
# if __name__ == "__main__":
#     # 请替换为您实际的模型 ID (Endpoint ID)
#     # 例如: ep-20250101000000-xxxxx
#     MODEL_ID = "ep-202xxxxx-xxxxx" 
    
#     agent = DoubaoAgent(model_id=MODEL_ID, screen_size=(1080, 2400))
    
#     # 1. 第一轮：设置闹钟
#     print("--- Turn 1 ---")
#     action1 = agent.predict("screenshot1.png", "请帮我设置一个明天早上8点的闹钟")
#     print(f"Action 1: {action1}")
    
#     if action1.action_type == "click":
#         # 模拟执行点击操作...
#         print(f"Executing click at {action1.point}")

#     # 2. 第二轮：传入新截图（假设任务还在继续，不需要新的文本指令）
#     print("\n--- Turn 2 ---")
#     action2 = agent.predict("screenshot2.png")
#     print(f"Action 2: {action2}")