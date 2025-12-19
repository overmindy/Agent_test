from typing import Dict, Any
from loguru import logger
from core.protocol import AgentAction
from core.device import DeviceController

class UniversalExecutor:
    """
    通用执行器：连接 AgentAction 和 DeviceController
    """
    
    @staticmethod
    def execute(action: AgentAction, device: DeviceController) -> bool:
        """
        执行动作。
        Returns:
            bool: 如果任务结束（finished 或 error），返回 True；否则返回 False。
        """
        cmd = action.action_type
        params = action.params
        
        logger.info(f"执行操作 -> Type: {cmd} | Params: {params}")

        try:
            if cmd == 'click':
                # 默认点击屏幕中心作为容错，或者必须要求 x,y
                x = params.get('x', 500)
                y = params.get('y', 1000)
                device.click(int(x), int(y))

            elif cmd == 'long_press':
                x = params.get('x', 0)
                y = params.get('y', 0)
                logger.info(f"执行长按: ({x}, {y})")
            
                # 调用 Device 层的 long_press
                device.long_press(int(x), int(y))

            elif cmd == 'type':
                text = params.get('text', '')
                device.type_text(text)

            elif cmd == 'scroll':
                start_x = params.get('start_x', 500)
                start_y = params.get('start_y', 1000)
                direction = params.get('direction', 'down')
                device.scroll(int(start_x), int(start_y), direction)

            elif cmd == 'press_home':
                device.press_home()

            elif cmd == 'press_back':
                device.press_back()
            elif cmd == 'drag':
            # 提取起点和终点，设置默认值防止报错
                sx = params.get('start_x', 0)
                sy = params.get('start_y', 0)
                ex = params.get('end_x', 0)
                ey = params.get('end_y', 0)
                
                logger.info(f"执行拖拽: ({sx},{sy}) -> ({ex},{ey})")
                device.drag(int(sx), int(sy), int(ex), int(ey))
            elif cmd == 'finished':
                reason = params.get('reason', '无结束理由')
                logger.success(f"Agent 判定任务完成: {reason}")
                return True # 停止循环

            elif cmd == 'error':
                logger.error(f"Agent 发生错误: {action.thought}")
                # 可以在这里决定是重试还是停止，这里选择停止
                return True
            elif cmd == 'open_app':
                app_name = params.get('app_name', '')
                if app_name:
                    logger.info(f"正在尝试打开应用: {app_name}")
                    device.open_app(app_name) # 调用设备层
                else:
                    logger.warning("open_app 指令缺失 app_name 参数")
            else:
                logger.warning(f"未知的动作类型: {cmd}")

        except Exception as e:
            logger.exception(f"执行动作时发生异常: {e}")
            # 也可以选择 return True 来终止任务
            
        return False