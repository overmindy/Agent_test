from core.protocol import BaseAgent, AgentAction
from agents.doubao_driver import DoubaoAgent  # 假设你之前写的类保存在这里

class DoubaoAgentAdapter(BaseAgent):
    def __init__(self, model_id: str, screen_size=(1080, 2400)):
        # 实例化你之前写的 driver
        self.driver = DoubaoAgent(model_id=model_id, screen_size=screen_size)

    def reset(self):
        self.driver.reset()

    def predict(self, image_path: str, instruction: str) -> AgentAction:
        # 1. 调用原始的 DoubaoAgent
        raw_action = self.driver.predict(image_path, instruction)
        
        # 2. 将 Doubao 的 MobileAction 转换为通用的 AgentAction
        # 这样主程序就不需要知道 MobileAction 是什么了
        params = {}
        
        if raw_action.action_type == 'click' or raw_action.action_type == 'long_press':
            if raw_action.point:
                params['x'] = raw_action.point[0]
                params['y'] = raw_action.point[1]
                
        elif raw_action.action_type == 'scroll':
            if raw_action.point:
                params['start_x'] = raw_action.point[0]
                params['start_y'] = raw_action.point[1]
            params['direction'] = raw_action.direction
            
        elif raw_action.action_type == 'type':
            params['text'] = raw_action.content
            
        elif raw_action.action_type == 'finished':
            params['reason'] = raw_action.content

        elif raw_action.action_type == 'open_app':
            # 将 raw_action.app_name 塞进 params 字典
            params['app_name'] = raw_action.app_name
        elif raw_action.action_type == 'drag':
            if raw_action.point:
                params['start_x'] = raw_action.point[0]
                params['start_y'] = raw_action.point[1]
            if raw_action.end_point:
                params['end_x'] = raw_action.end_point[0]
                params['end_y'] = raw_action.end_point[1]

        # 返回通用对象
        return AgentAction(
            action_type=raw_action.action_type,
            params=params,
            thought=raw_action.thought or raw_action.raw_response
        )