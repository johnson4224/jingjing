"""
家庭秘书 - Kivy 图形界面版
"""

import os
import queue
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kivy.config import Config

Config.set("graphics", "width", "430")
Config.set("graphics", "height", "780")
Config.set("graphics", "resizable", "1")
Config.set("graphics", "borderless", "0")

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.graphics import Color, Ellipse, Line, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from agents.calendar_agent import CalendarAgent
from agents.food_agent import FoodAgent
from agents.health_agent import HealthAgent
from agents.summarizer_agent import summarize
from agents.transport_agent import TransportAgent
from agents.weather_agent import WeatherAgent
from core.ask import set_ask_func
from core.memory import SharedMemory
from core.router import AgentRouter, EventLoop
from map_layers import MapNode, build_demo_route, fit_to_bounds, interpolate_route, route_bounds

_FONT_CANDIDATES = [
    os.path.join(os.path.dirname(__file__), "font.ttf"),
    "C:/Windows/Fonts/msyh.ttc",
]
_cn_font = None
for _fp in _FONT_CANDIDATES:
    if os.path.exists(_fp):
        _cn_font = _fp
        break
if _cn_font:
    LabelBase.register(name="CN", fn_regular=_cn_font)


class CNLabel(Label):
    def __init__(self, **kwargs):
        kwargs.setdefault("font_name", "CN")
        super().__init__(**kwargs)


class CNButton(Button):
    def __init__(self, **kwargs):
        kwargs.setdefault("font_name", "CN")
        kwargs.setdefault("background_normal", "")
        kwargs.setdefault("background_down", "")
        kwargs.setdefault("border", (0, 0, 0, 0))
        super().__init__(**kwargs)


class CNTextInput(TextInput):
    def __init__(self, **kwargs):
        kwargs.setdefault("font_name", "CN")
        super().__init__(**kwargs)


class Card(BoxLayout):
    def __init__(self, bg=(1, 1, 1, 1), radius=22, auto_height=True, **kwargs):
        padding = kwargs.pop("padding", dp(16))
        spacing = kwargs.pop("spacing", dp(12))
        super().__init__(orientation="vertical", padding=padding, spacing=spacing, **kwargs)
        self._bg = bg
        self._radius = radius
        with self.canvas.before:
            Color(*bg)
            self._rect = RoundedRectangle(radius=[radius])
        self.bind(pos=self._sync, size=self._sync)
        if auto_height and self.size_hint_y is None:
            self.bind(minimum_height=self.setter("height"))

    def _sync(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size


class MapCanvas(Card):
    def __init__(self, **kwargs):
        kwargs.pop("size_hint_y", None)
        kwargs.pop("height", None)
        super().__init__(bg=(0.98, 0.98, 0.97, 1), radius=24, size_hint_y=None, height=dp(380), auto_height=False, **kwargs)
        self.points = []
        self.nodes = []
        self.progress = 0.0
        self.bind(pos=self._redraw, size=self._redraw)

    def set_route(self, nodes, points):
        self.nodes = nodes
        self.points = points
        self.progress = 0.0
        self._redraw()

    def set_progress(self, progress):
        self.progress = max(0.0, min(1.0, progress))
        self._redraw()

    def _redraw(self, *_):
        self.canvas.before.clear()
        with self.canvas.before:
            Color(0.98, 0.98, 0.97, 1)
            RoundedRectangle(pos=self.pos, size=self.size, radius=[24])
            Color(0.90, 0.89, 0.84, 1)
            Line(rectangle=(self.x + dp(12), self.y + dp(12), self.width - dp(24), self.height - dp(24)), width=1.0)

            width = self.width - dp(32)
            height = self.height - dp(32)
            if len(self.nodes) >= 2:
                bounds = route_bounds(self.nodes)
                coords = [fit_to_bounds(n.lat, n.lng, bounds, width, height, pad=dp(18)) for n in self.nodes]
                base_x = self.x + dp(16)
                base_y = self.y + dp(16)
                Color(0.46, 0.52, 0.58, 1)
                for idx in range(len(coords) - 1):
                    a = coords[idx]
                    b = coords[idx + 1]
                    Line(points=[base_x + a[0], base_y + a[1], base_x + b[0], base_y + b[1]], width=2.0)

                active_index = max(1, int(round(self.progress * (len(coords) - 1))))
                active_index = min(active_index, len(coords) - 1)
                active = coords[active_index]
                Color(0.96, 0.74, 0.26, 1)
                Ellipse(pos=(base_x + active[0] - dp(8), base_y + active[1] - dp(8)), size=(dp(16), dp(16)))

                for idx, node in enumerate(self.nodes):
                    px, py = coords[idx]
                    Color(0.26, 0.28, 0.30, 1)
                    Ellipse(pos=(base_x + px - dp(4), base_y + py - dp(4)), size=(dp(8), dp(8)))


class FamilySecretApp(App):
    def build(self):
        self.title = "家庭秘书"
        self.state = None
        self.router = None
        self.question_queue = queue.Queue()
        self.answer_queue = queue.Queue()
        self.chain_done = threading.Event()
        self.chain_summary = ""
        self.chain_trace = ""
        self.chain_error = None
        self._feedback_event = None
        self._feedback_result = None
        self.route_nodes = []
        self.route_points = []
        self.route_progress = 0.0
        self.route_event = None
        self.route_step = 0
        self.map_canvas = None

        self.bg = (1, 1, 1, 1)
        self.surface = (1, 0.92, 0.95, 1)
        self.surface_2 = (1, 0.90, 0.94, 1)
        self.map_bg = (0.98, 0.98, 0.97, 1)
        self.accent = (0.96, 0.74, 0.26, 1)
        self.accent_dark = (0.45, 0.30, 0.04, 1)
        self.text = (0.10, 0.08, 0.05, 1)
        self.muted = (0.36, 0.31, 0.24, 1)
        self.input_text = (0.08, 0.07, 0.05, 1)
        self.button_text = (0.09, 0.07, 0.03, 1)
        self.border = (0.90, 0.86, 0.77, 1)

        root = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(14))
        with root.canvas.before:
            Color(*self.bg)
            self._root_rect = RoundedRectangle(pos=root.pos, size=root.size)
        root.bind(pos=self._sync_root, size=self._sync_root)
        self.root = root

        header = Card(bg=self.surface, radius=24, size_hint_y=None, height=dp(94), padding=(dp(16), dp(14)), auto_height=False)
        header.add_widget(CNLabel(text="家庭秘书", size_hint_y=None, height=dp(36), font_size=28, bold=True, color=self.text))
        header.add_widget(CNLabel(text="为明天生成更稳妥的日程、天气、出行和饮食建议", size_hint_y=None, height=dp(22), font_size=14, color=self.muted))
        root.add_widget(header)

        scroll = ScrollView(size_hint=(1, 1), bar_width=dp(6), do_scroll_x=False, do_scroll_y=True, scroll_type=["bars", "content"], always_overscroll=False)
        self.content = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(12), padding=(0, 0, 0, dp(40)))
        self.content.bind(minimum_height=self.content.setter("height"))
        scroll.add_widget(self.content)
        root.add_widget(scroll)

        self._build_form()
        return self.root

    def _sync_root(self, *_):
        self._root_rect.pos = self.root.pos
        self._root_rect.size = self.root.size

    def _card(self, title, subtitle=None):
        box = Card(bg=self.surface, radius=24, size_hint_y=None)
        box.canvas.before.clear()
        with box.canvas.before:
            Color(*self.surface)
            RoundedRectangle(pos=box.pos, size=box.size, radius=[24])
        box.bind(pos=lambda *_: None, size=lambda *_: None)
        title_box = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(46), spacing=dp(2))
        title_box.add_widget(CNLabel(text=title, size_hint_y=None, height=dp(24), font_size=18, bold=True, color=self.text))
        if subtitle:
            title_box.add_widget(CNLabel(text=subtitle, size_hint_y=None, height=dp(18), font_size=12, color=self.muted))
        box.add_widget(title_box)
        return box

    def _build_form(self, feedback_text=""):
        self.content.clear_widgets()
        hero = self._card("输入明天信息", "尽量写短句，系统会自动整理成可执行计划")

        form = GridLayout(cols=2, size_hint_y=None, spacing=dp(10), row_default_height=dp(48), row_force_default=True)
        form.bind(minimum_height=form.setter("height"))

        def add_row(label, widget):
            form.add_widget(CNLabel(text=label, halign="right", valign="middle", size_hint_y=None, height=dp(48), color=self.text))
            form.add_widget(widget)

        self.input_city = CNTextInput(multiline=False, text="合肥", hint_text="例如：合肥")
        self.input_calendar = CNTextInput(multiline=False, hint_text="例如：上午开会，下午见客户")
        self.input_goout = CNTextInput(multiline=False, hint_text="例如：要出门 / 不出门")
        self.input_health = CNTextInput(multiline=False, hint_text="例如：控糖 / 增肌 / 早睡")
        self.input_inventory = CNTextInput(multiline=False, hint_text="例如：鸡蛋、牛奶、番茄、鸡胸肉")
        self.input_sleep = CNTextInput(multiline=False, hint_text="例如：23 或 23:30")

        for field in (self.input_city, self.input_calendar, self.input_goout, self.input_health, self.input_inventory, self.input_sleep):
            field.size_hint_y = None
            field.height = dp(42)
            field.background_normal = ""
            field.background_active = ""
            field.background_color = self.surface_2
            field.foreground_color = self.input_text
            field.cursor_color = self.accent_dark
            field.padding = (dp(12), dp(12))
            field.multiline = False
            field.foreground_hint_text_color = (0.52, 0.47, 0.38, 1)
            field.write_tab = False

        add_row("城市", self.input_city)
        add_row("固定安排", self.input_calendar)
        add_row("是否出门", self.input_goout)
        add_row("健康目标", self.input_health)
        add_row("冰箱食材", self.input_inventory)
        add_row("睡觉时间", self.input_sleep)
        hero.add_widget(form)

        if feedback_text:
            hero.add_widget(CNLabel(text=f"上一轮反馈：{feedback_text}", size_hint_y=None, height=dp(22), color=self.accent_dark, font_size=12))

        actions = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(10))
        primary = CNButton(text="开始规划", background_color=self.accent, color=self.button_text, bold=True)
        primary.bind(on_press=self._start_chain)
        actions.add_widget(primary)

        secondary = CNButton(text="恢复示例", background_color=(0.92, 0.88, 0.78, 1), color=self.text)
        secondary.bind(on_press=self._load_demo)
        actions.add_widget(secondary)

        hero.add_widget(actions)
        self.content.add_widget(hero)

    def _load_demo(self, *_):
        self.input_city.text = "合肥"
        self.input_calendar.text = "上午开会，下午在家处理文档"
        self.input_goout.text = "需要出门"
        self.input_health.text = "早点睡，少油少糖"
        self.input_inventory.text = "鸡蛋、番茄、牛奶、鸡胸肉、青菜"
        self.input_sleep.text = "23:00"

    def _collect_input(self):
        st = self.input_sleep.text.strip()
        if st.isdigit():
            st = f"凌晨{st}点" if int(st) <= 5 else f"{st}点"
        return {
            "city": self.input_city.text.strip(),
            "calendar": self.input_calendar.text.strip(),
            "go_out": self.input_goout.text.strip(),
            "health_goal": self.input_health.text.strip(),
            "inventory": self.input_inventory.text.strip(),
            "sleep_time": st,
        }

    def _gui_ask(self, question):
        self.question_queue.put(question)
        return self.answer_queue.get()

    def _set_status(self, title, detail=""):
        self.content.clear_widgets()
        card = self._card(title, detail if detail else None)
        card.add_widget(CNLabel(text="正在生成计划，请稍候…", size_hint_y=None, height=dp(24), color=self.muted))
        self.content.add_widget(card)

    def _start_chain(self, _btn=None):
        user_data = self._collect_input()
        self.state = SharedMemory(user_data)
        self.router = AgentRouter()
        self.router.register_many([CalendarAgent(), WeatherAgent(), TransportAgent(), FoodAgent(), HealthAgent()])

        self.question_queue = queue.Queue()
        self.answer_queue = queue.Queue()
        self.chain_done.clear()
        self.chain_error = None
        self._set_status("正在规划中", "系统会依次整理日程、天气、出行、饮食和健康建议")

        set_ask_func(self._gui_ask)

        def _run():
            try:
                while True:
                    el = EventLoop(self.router, self.state, max_steps=20)
                    results = el.run()
                    self.chain_trace = " -> ".join(self.state.agent_trace)
                    self.chain_summary = summarize(results, self.state.state)
                    self.chain_done.set()

                    feedback_ev = threading.Event()
                    self._feedback_event = feedback_ev
                    self._feedback_result = None
                    feedback_ev.wait()
                    fb = self._feedback_result
                    if not fb:
                        return
                    for k in list(self.state.state.keys()):
                        if k.endswith("_done"):
                            del self.state.state[k]
                    self.state.set("user_feedback", fb)
            except Exception as e:
                self.chain_error = e
                self.chain_done.set()

        threading.Thread(target=_run, daemon=True).start()
        Clock.schedule_interval(self._check_progress, 0.2)

    def _check_progress(self, _dt):
        try:
            q = self.question_queue.get_nowait()
            Clock.schedule_once(lambda dt: self._show_question_dialog(q))
        except queue.Empty:
            pass

        if self.chain_done.is_set():
            Clock.unschedule(self._check_progress)
            if self.chain_error:
                self._show_error(str(self.chain_error))
            else:
                self._show_result()

    def _show_question_dialog(self, question):
        content = BoxLayout(orientation="vertical", spacing=dp(12), padding=dp(16))
        content.canvas.before.clear()
        with content.canvas.before:
            Color(1, 0.82, 0.88, 1)
            RoundedRectangle(pos=content.pos, size=content.size, radius=[18])
        content.bind(pos=lambda *_: None, size=lambda *_: None)
        content.add_widget(CNLabel(text=question, size_hint_y=None, height=dp(82), text_size=(dp(320), None), halign="left", valign="middle", color=(0.06, 0.05, 0.04, 1), font_size=15))
        ti = CNTextInput(multiline=False, size_hint_y=None, height=dp(46))
        ti.background_normal = ""
        ti.background_active = ""
        ti.background_color = (1, 1, 1, 1)
        ti.foreground_color = (0.05, 0.04, 0.03, 1)
        ti.cursor_color = self.accent_dark
        ti.foreground_hint_text_color = (0.45, 0.38, 0.28, 1)
        ti.padding = (dp(12), dp(13))
        content.add_widget(ti)

        def on_answer(_btn):
            self.answer_queue.put(ti.text.strip())
            popup.dismiss()

        btn = CNButton(text="确认", size_hint_y=None, height=dp(44), background_color=self.accent, color=self.button_text, bold=True)
        btn.bind(on_press=on_answer)
        content.add_widget(btn)

        popup = Popup(title="补充信息", title_font="CN", title_color=(0.05, 0.04, 0.03, 1), separator_color=self.accent_dark, background_color=(1, 0.82, 0.88, 1), content=content, size_hint=(0.9, 0.52), auto_dismiss=False)
        popup.canvas.before.clear()
        with popup.canvas.before:
            Color(1, 0.82, 0.88, 1)
            RoundedRectangle(pos=popup.pos, size=popup.size, radius=[18])
        popup.bind(pos=lambda *_: None, size=lambda *_: None)
        popup.open()
        Clock.schedule_once(lambda dt: setattr(ti, "focus", True), 0.1)

    def _show_result(self):
        self.content.clear_widgets()
        result = self._card("规划结果", "你可以先看摘要，再决定是否重新规划")
        result.add_widget(CNLabel(text=f"执行路径：{self.chain_trace}", color=self.accent_dark, font_size=12, size_hint_y=None, height=dp(22), halign="left", valign="middle"))

        map_box = self._build_map_box()
        result.add_widget(map_box)

        summary_scroll = ScrollView(size_hint_y=None, height=dp(150), do_scroll_x=False)
        summary_label = CNLabel(text=self.chain_summary, size_hint_y=None, text_size=(dp(358), None), halign="left", valign="top", font_size=15, color=self.text)
        summary_label.bind(texture_size=lambda obj, val: setattr(obj, "height", val[1]))
        summary_scroll.add_widget(summary_label)
        result.add_widget(summary_scroll)

        action_row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(10))
        fb_btn = CNButton(text="不满意，重新规划", background_color=(0.92, 0.88, 0.78, 1), color=self.text)
        fb_btn.bind(on_press=lambda x: self._show_feedback_input())
        action_row.add_widget(fb_btn)
        ok_btn = CNButton(text="满意，结束", background_color=self.accent, color=self.button_text, bold=True)
        ok_btn.bind(on_press=lambda x: App.get_running_app().stop())
        action_row.add_widget(ok_btn)
        result.add_widget(action_row)
        self.content.add_widget(result)

    def _build_map_box(self):
        box = Card(bg=self.surface, radius=24, size_hint_y=None, height=dp(460), padding=(dp(12), dp(12)))
        box.add_widget(CNLabel(text="明日轨迹", size_hint_y=None, height=dp(22), font_size=16, bold=True, color=self.text))
        box.add_widget(CNLabel(text="点位会沿规则引擎生成的路线连续移动；底图为简化的 OSM 风格示意", size_hint_y=None, height=dp(18), font_size=11, color=self.muted))

        self.map_canvas = MapCanvas()
        box.add_widget(self.map_canvas)

        return box

    def _start_route_animation(self):
        if not self.route_points:
            return
        if self.route_event is not None:
            Clock.unschedule(self.route_event)
        self.route_step = 0
        self.route_progress = 0.0
        self.map_canvas.set_progress(0.0)
        total = max(1, len(self.route_points) - 1)

        def _tick(_dt):
            self.route_step += 1
            self.route_progress = min(1.0, self.route_step / float(total))
            self.map_canvas.set_progress(self.route_progress)
            if self.route_progress >= 1.0:
                return False
            return True

        self.route_event = Clock.schedule_interval(_tick, 0.03)

    def _prepare_route(self):
        user_data = self._collect_input()
        self.route_nodes = build_demo_route(
            user_data.get("city", ""),
            user_data.get("go_out", ""),
            user_data.get("calendar", ""),
            user_data.get("inventory", ""),
        )
        self.route_points = interpolate_route(self.route_nodes, steps_per_segment=25)
        if self.map_canvas is not None:
            self.map_canvas.set_route(self.route_nodes, self.route_points)
            self._start_route_animation()

    def _show_feedback_input(self):
        self.content.clear_widgets()
        card = self._card("修改需求", "告诉系统你想调整哪里，重新生成更贴近你的版本")
        ti = CNTextInput(multiline=True, size_hint_y=None, height=dp(120))
        ti.background_normal = ""
        ti.background_active = ""
        ti.background_color = self.surface_2
        ti.foreground_color = self.input_text
        ti.cursor_color = self.accent_dark
        ti.foreground_hint_text_color = (0.52, 0.47, 0.38, 1)
        ti.padding = (dp(12), dp(12))
        card.add_widget(ti)

        def on_submit(_btn):
            fb = ti.text.strip()
            if fb:
                self._feedback_result = fb
                if self._feedback_event:
                    self._feedback_event.set()
                Clock.schedule_once(lambda dt: self._show_rerun_status())
            else:
                card.add_widget(CNLabel(text="请输入要修改的内容", size_hint_y=None, height=dp(22), color=(0.84, 0.19, 0.15, 1)))

        btn = CNButton(text="重新规划", size_hint_y=None, height=dp(44), background_color=self.accent, color=self.button_text, bold=True)
        btn.bind(on_press=on_submit)
        card.add_widget(btn)
        self.content.add_widget(card)

    def _show_rerun_status(self):
        self.question_queue = queue.Queue()
        self.answer_queue = queue.Queue()
        self.chain_done.clear()
        self.chain_error = None
        self._set_status("正在重新规划", "正在根据你的反馈重算最合适的方案")

        threading.Thread(target=self._rerun, daemon=True).start()
        Clock.schedule_interval(self._check_progress, 0.2)

    def _rerun(self):
        try:
            el = EventLoop(self.router, self.state, max_steps=20)
            results = el.run()
            self.chain_trace = " -> ".join(self.state.agent_trace)
            self.chain_summary = summarize(results, self.state.state)
            self.chain_done.set()
        except Exception as e:
            self.chain_error = e
            self.chain_done.set()

    def _show_error(self, msg):
        self.content.clear_widgets()
        card = self._card("出错了", msg)
        retry = CNButton(text="返回重试", size_hint_y=None, height=dp(46), background_color=self.accent, color=self.button_text, bold=True)
        retry.bind(on_press=lambda x: self._build_form())
        card.add_widget(retry)
        self.content.add_widget(card)


if __name__ == "__main__":
    FamilySecretApp().run()
