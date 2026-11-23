"""硬體抽象層：一顆綠色 LED、蜂鳴器、七段顯示器、HC-SR04 超音波。

每個裝置都有「實體」與「模擬」兩種來源：
  * 輸出裝置的狀態一律同步到 twin（數位分身），網頁照著畫。
  * 超音波在 auto 模式下讀不到就自動退回模擬值，網頁會標示來源。
"""
import queue
import random
import threading
import time

from .config import HW_MODE, PINS

# 蜂鳴器旋律：(頻率 Hz, 秒)；頻率 0 = 休止
MELODIES = {
    "wake": [(880, 0.06)],
    "key": [(1320, 0.04)],
    "success": [(523, 0.12), (659, 0.12), (784, 0.2)],
    "fail": [(196, 0.25), (0, 0.05), (196, 0.25)],
    "alarm": [(988, 0.15), (0, 0.08), (988, 0.15), (0, 0.08), (988, 0.15)],
    "lock": [(659, 0.08), (523, 0.12)],
}


class Hardware:
    def __init__(self):
        # led_mode：off / on（恆亮）/ fast（快閃）/ slow（慢閃），給網頁顯示「現在這樣閃代表什麼」
        self.twin = {"led": False, "led_mode": "off", "display": "    ",
                     "buzzer": None, "buzzer_seq": 0}
        self.source = {"outputs": "sim", "distance": "sim"}
        self.sim = {"distance": 150.0}
        self.readings = {"distance": None}
        self.errors = []
        self._gpio = None
        self._tm = None
        self._pwm = None
        self._beeps = queue.Queue(maxsize=4)
        self._dist_fail = 0
        self._stop = False

        if HW_MODE in ("auto", "real"):
            self._init_real()
        threading.Thread(target=self._beep_worker, daemon=True).start()
        threading.Thread(target=self._sensor_worker, daemon=True).start()

    def _err(self, msg):
        if msg not in self.errors:
            self.errors.append(msg)
            del self.errors[:-20]

    # ------------------------------------------------------------ 初始化
    def _init_real(self):
        try:
            import RPi.GPIO as GPIO
            GPIO.setwarnings(False)
            GPIO.setmode(GPIO.BCM)
            for k in ("led", "buzzer", "trig"):
                GPIO.setup(PINS[k], GPIO.OUT, initial=GPIO.LOW)
            GPIO.setup(PINS["echo"], GPIO.IN)
            self._gpio = GPIO
            self._pwm = GPIO.PWM(PINS["buzzer"], 440)
            from . import tm1637
            self._tm = tm1637.TM1637(clk=PINS["tm_clk"], dio=PINS["tm_dio"])
            self.source["outputs"] = "real"
            self.source["distance"] = "real"
        except Exception as e:  # 沒有 GPIO（例如在筆電上跑）就整個退回模擬
            self._err(f"GPIO 初始化失敗，改用模擬：{e}")
            self._gpio = None

    # ------------------------------------------------------------ 輸出裝置
    def led(self, on, mode=None):
        """點亮／熄滅唯一的那顆綠燈。mode 只是說明用（恆亮、快閃、慢閃），閃爍節奏由狀態機控制。"""
        on = bool(on)
        if mode:
            self.twin["led_mode"] = mode
        if self.twin["led"] == on:
            return
        self.twin["led"] = on
        if self._gpio:
            self._gpio.output(PINS["led"], on)

    def display(self, text, colon=False):
        text = str(text)[:4].ljust(4)
        key = text + (":" if colon else "")
        if self.twin["display"] == key:
            return
        self.twin["display"] = key
        if self._tm:
            try:
                self._tm.show(text.lower(), colon=colon)
            except Exception as e:
                self._err(f"七段顯示器寫入失敗：{e}")
                self._tm = None

    def beep(self, melody):
        """排入一段旋律（非阻塞）；佇列滿了就丟掉，避免警報聲堆積。"""
        try:
            self._beeps.put_nowait(melody)
        except queue.Full:
            pass

    def _beep_worker(self):
        while not self._stop:
            name = self._beeps.get()
            self.twin["buzzer"] = name          # 網頁用 WebAudio 播同一段旋律
            self.twin["buzzer_last"] = name
            self.twin["buzzer_seq"] += 1
            for freq, dur in MELODIES.get(name, []):
                if self._pwm and freq:
                    self._pwm.ChangeFrequency(freq)
                    self._pwm.start(50)
                time.sleep(dur)
                if self._pwm:
                    self._pwm.stop()
            self.twin["buzzer"] = None

    # ------------------------------------------------------------ 感測器
    def _measure_distance(self):
        """HC-SR04：送 10us 脈衝，量 ECHO 高電位時間。逾時回傳 None。"""
        G = self._gpio
        G.output(PINS["trig"], True)
        time.sleep(0.00001)
        G.output(PINS["trig"], False)
        t0 = time.time()
        start = end = None
        while G.input(PINS["echo"]) == 0:
            start = time.time()
            if start - t0 > 0.03:
                return None
        if start is None:
            start = time.time()
        while G.input(PINS["echo"]) == 1:
            end = time.time()
            if end - start > 0.03:
                return None
        if end is None:
            return None
        d = (end - start) * 17150
        return round(d, 1) if 2 <= d <= 400 else None

    def _sensor_worker(self):
        while not self._stop:
            # --- 距離：取 3 次中位數去掉雜訊
            if self.source["distance"] == "real":
                vals = []
                for _ in range(3):
                    try:
                        v = self._measure_distance()
                    except Exception:      # 關機時 GPIO 已釋放，或讀取瞬間出錯：這次就跳過
                        v = None
                        if self._stop:
                            return
                    if v is not None:
                        vals.append(v)
                    time.sleep(0.02)
                if vals:
                    self.readings["distance"] = sorted(vals)[len(vals) // 2]
                    self._dist_fail = 0
                else:
                    self._dist_fail += 1
                    if self._dist_fail >= 15:
                        self.source["distance"] = "sim"
                        self._err("超音波沒有回應，改用模擬距離")
            if self.source["distance"] == "sim":
                self.readings["distance"] = round(max(2, self.sim["distance"] + random.uniform(-0.4, 0.4)), 1)
            time.sleep(0.15)

    def set_sim(self, distance=None):
        if distance is not None:
            self.sim["distance"] = float(distance)

    def close(self):
        self._stop = True
        if self._gpio:
            try:
                self.display("    ")
                self._gpio.output(PINS["led"], False)
                self._gpio.cleanup()
            except Exception:
                pass
