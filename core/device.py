import os
import time
import subprocess
import platform
from abc import ABC, abstractmethod
from typing import Tuple
import base64

try:
    import pyautogui
    from PIL import ImageGrab
except ImportError:
    print("Warning: pyautogui or Pillow not installed. ComputerDevice will not work.")

class DeviceController(ABC):
    """设备控制抽象基类"""
    
    @abstractmethod
    def capture_screenshot(self, filename: str) -> str:
        """截屏并保存到指定路径，返回路径"""
        pass

    @abstractmethod
    def click(self, x: int, y: int):
        pass

    @abstractmethod
    def type_text(self, text: str):
        pass

    @abstractmethod
    def scroll(self, start_x: int, start_y: int, direction: str):
        """direction: 'up', 'down', 'left', 'right'"""
        pass

    @abstractmethod
    def drag(self, start_x: int, start_y: int, end_x: int, end_y: int):
        """从起点拖拽到终点"""
        pass

    @abstractmethod
    def press_home(self):
        pass
    
    @abstractmethod
    def press_back(self):
        pass

    @abstractmethod
    def open_app(self, app_name: str):
        """打开指定名称的应用"""
        pass

    @abstractmethod
    def long_press(self, x: int, y: int, duration: float = 1.0):
        """长按操作"""
        pass

class AndroidDevice(DeviceController):
    """通过 ADB 控制安卓设备"""
    def __init__(self, device_id: str = None):
        self.device_id = device_id
        self._check_adb()
        self.ADB_IME_ID = "com.android.adbkeyboard/.AdbIME"
        self.app_map = {
            "豆包": "com.xs.doubao",  # 豆包 APP 的包名
            "微信": "com.tencent.mm",
            "抖音": "com.ss.android.ugc.aweme",
            "设置": "com.android.settings",
            "相机": "com.android.camera",
            "相册": "com.android.gallery3d", # 不同手机可能不同
            "浏览器": "com.android.chrome"
        }
    def _check_adb(self):
        # 简单检查连接
        res = self._run_adb("devices")
        if b"device" not in res.stdout:
            print("Warning: No Android device found via ADB.")

    def _run_adb(self, cmd: str):
        prefix = f"adb -s {self.device_id}" if self.device_id else "adb"
        full_cmd = f"{prefix} {cmd}"
        return subprocess.run(full_cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def capture_screenshot(self, filename: str) -> str:
        # 使用 exec-out 直接获取流，速度更快
        prefix = f"adb -s {self.device_id}" if self.device_id else "adb"
        cmd = f"{prefix} exec-out screencap -p > {filename}"
        subprocess.run(cmd, shell=True)
        return filename

    def click(self, x: int, y: int):
        self._run_adb(f"shell input tap {x} {y}")

    def _get_current_ime(self) -> str:
        """获取当前默认输入法 ID"""
        res = self._run_adb("shell settings get secure default_input_method")
        return res.stdout.decode('utf-8').strip()

    def _set_ime(self, ime_id: str):
        """切换输入法"""
        self._run_adb(f"shell ime set {ime_id}")

    def _enable_adb_keyboard(self):
        """确保 ADBKeyBoard 已启用 (不是设为默认，只是开启开关)"""
        # 为了保险，先 enable 一下，防止用户安装了但没勾选
        self._run_adb(f"shell ime enable {self.ADB_IME_ID}")

    def type_text(self, text: str):
        """
        临时切换到 ADBKeyBoard 输入，输入完立即切回原输入法
        """
        # 1. 获取原来的输入法 (例如 com.sohu.inputmethod.sogou/.SogouIME)
        original_ime = self._get_current_ime()
        
        # 如果当前已经是 ADBKeyBoard，直接输就行，不用切来切去
        need_switch = original_ime != self.ADB_IME_ID
        
        try:
            if need_switch:
                # 启用并切换到 ADBKeyBoard
                self._enable_adb_keyboard()
                self._set_ime(self.ADB_IME_ID)
                # 给一点点时间让系统切换完成
                time.sleep(0.5)

            # 2. 执行 Base64 广播输入 (完美支持中文)
            b64_text = str(base64.b64encode(text.encode('utf-8')))[1:]
            cmd = f"shell am broadcast -a ADB_INPUT_B64 --es msg {b64_text}"
            self._run_adb(cmd)
            
            # 如果有换行，补一个回车键
            if "\n" in text:
                time.sleep(0.2)
                self._run_adb("shell input keyevent 66")

        except Exception as e:
            print(f"[Error] 输入文本失败: {e}")
        
        finally:
            # 3. 【关键】无论成功还是报错，最后必须切回原来的输入法
            if need_switch and original_ime:
                self._set_ime(original_ime)
                # print(f"已恢复输入法: {original_ime}")

    def drag(self, start_x: int, start_y: int, end_x: int, end_y: int):
        """
        Android 拖拽实现
        关键点: swipe 的最后一个参数是 duration (ms)。
        设置为 1000ms 可以模拟"按住-移动-松开"的效果，适用于拖动图标或进度条。
        如果设得太短(如 300ms)，系统会认为是"快速滑动(Fling)"操作。
        """
        duration = 1000 
        cmd = f"shell input swipe {start_x} {start_y} {end_x} {end_y} {duration}"
        self._run_adb(cmd)

    def open_app(self, app_name: str):
        package_name = self.app_map.get(app_name)
        
        if not package_name:
            print(f"[Warn] 未找到应用 '{app_name}' 的包名，请在 AndroidDevice.app_map 中添加配置。")
            # 备选方案：如果找不到包名，可以尝试把 app_name 当作包名直接试一下
            package_name = app_name 
            
        print(f"尝试启动包名: {package_name}")
        # 使用 monkey 命令启动应用（这是一种比较通用的启动方式，比 am start 更简单，不需要知道 Activity 名）
        # adb shell monkey -p com.xs.doubao -c android.intent.category.LAUNCHER 1
        cmd = f"shell monkey -p {package_name} -c android.intent.category.LAUNCHER 1"
        self._run_adb(cmd)
        
    def scroll(self, start_x: int, start_y: int, direction: str):
        distance = 600
        end_x, end_y = start_x, start_y
        
        # 这里的方向是“手指移动方向”，与内容滚动方向相反
        # 比如 direction='down' 意味着想看下面的内容，手指应该向上滑 (end_y < start_y)
        if direction == 'down': 
            end_y -= distance
        elif direction == 'up': 
            end_y += distance
        elif direction == 'right': # 想看右边的内容，手指左滑
            end_x -= distance
        elif direction == 'left': 
            end_x += distance
            
        self._run_adb(f"shell input swipe {start_x} {start_y} {end_x} {end_y} 1000")

    def press_home(self):
        self._run_adb("shell input keyevent 3")

    def press_back(self):
        self._run_adb("shell input keyevent 4")

    def long_press(self, x: int, y: int, duration: float = 1.0):
        """
        Android 长按: 使用 swipe 模拟，原地滑动 duration 秒
        duration 单位是秒，ADB 需要毫秒，所以 * 1000
        """
        ms_duration = int(duration * 1000)
        # 两个坐标相同，即为长按
        cmd = f"shell input swipe {x} {y} {x} {y} {ms_duration}"
        self._run_adb(cmd)

class ComputerDevice(DeviceController):
    """通过 PyAutoGUI 控制电脑桌面"""
    def __init__(self):
        # 鼠标移动到角落时触发异常，防止失控
        pyautogui.FAILSAFE = True 

    def capture_screenshot(self, filename: str) -> str:
        screenshot = ImageGrab.grab()
        screenshot.save(filename)
        return filename

    def click(self, x: int, y: int):
        pyautogui.click(x, y)

    def type_text(self, text: str):
        # 注意：PyAutoGUI 在某些系统上不支持直接输入中文
        pyautogui.write(text, interval=0.05)
        if "\n" in text:
            pyautogui.press('enter')

    def scroll(self, start_x: int, start_y: int, direction: str):
        pyautogui.moveTo(start_x, start_y)
        # 负数向下滚动，正数向上
        clicks = -500 if direction == 'down' else 500
        pyautogui.scroll(clicks)

    def press_home(self):
        # 模拟回到桌面
        system = platform.system()
        if system == "Windows":
            pyautogui.hotkey('win', 'd')
        elif system == "Darwin": # macOS
            pyautogui.hotkey('command', 'h') # 隐藏当前窗口，或者自定义快捷键
        else:
            pyautogui.hotkey('super', 'd') # Linux

    def drag(self, start_x: int, start_y: int, end_x: int, end_y: int):
        """
        PC 拖拽实现
        """
        # 1. 移动到起点
        pyautogui.moveTo(start_x, start_y)
        # 2. 按住并拖动到终点，duration 控制移动速度
        # button='left' 表示左键拖拽
        pyautogui.dragTo(end_x, end_y, duration=1.0, button='left')

    def press_back(self):
        # 浏览器或资源管理器的后退
        pyautogui.press('backspace') # 或者 'alt'+'left'

    def open_app(self, app_name: str):
        system = platform.system()
        
        if system == "Windows":
            # 1. 按下 Win 键打开开始菜单
            pyautogui.press('win')
            time.sleep(0.5)
            # 2. 输入应用名称
            # 注意：PyAutoGUI 输入中文可能无效，如果 app_name 是中文，建议复制到剪贴板粘贴
            import pyperclip
            pyperclip.copy(app_name)
            pyautogui.hotkey('ctrl', 'v')
            time.sleep(1)
            # 3. 回车
            pyautogui.press('enter')
            
        elif system == "Darwin": # macOS
            # 1. Command + Space 打开聚焦搜索
            pyautogui.hotkey('command', 'space')
            time.sleep(0.5)
            # 2. 粘贴名称
            import pyperclip
            pyperclip.copy(app_name)
            pyautogui.hotkey('command', 'v')
            time.sleep(1)
            # 3. 回车
            pyautogui.press('enter')

    def long_press(self, x: int, y: int, duration: float = 1.0):
        """
        PC 长按: 移动 -> 按下 -> 等待 -> 松开
        """
        pyautogui.moveTo(x, y)
        pyautogui.mouseDown()
        time.sleep(duration)
        pyautogui.mouseUp()