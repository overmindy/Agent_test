from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, Any, Optional

@dataclass
class AgentAction:
    """
    通用动作对象。
    无论后端是 Doubao 还是 GPT-4，最终都输出这个格式给执行器。
    """
    action_type: str  # click, type, scroll, finish, error
    params: Dict[str, Any] = field(default_factory=dict) # 比如 {'x': 100, 'y': 200, 'text': 'hello'}
    thought: str = "" # Agent 的思考过程

class BaseAgent(ABC):
    """
    Agent 基类。
    所有新接入的 Agent 都要继承这个类。
    """
    @abstractmethod
    def predict(self, image_path: str, instruction: str) -> AgentAction:
        """
        接收图片和指令，返回通用动作。
        """
        pass

    @abstractmethod
    def reset(self):
        """重置历史"""
        pass