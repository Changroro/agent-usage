import colorsys
import functools
import math
import signal

import cairo
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
gi.require_version("PangoCairo", "1.0")
gi.require_version("Notify", "0.7")
from gi.repository import AyatanaAppIndicator3, Gdk, GdkPixbuf, GLib, Gtk, Notify, Pango, PangoCairo

from . import accounts, alerts, cache, characters, i18n, providers
from .i18n import t

ASSET_DIR = Path(__file__).resolve().parents[1] / "assets"
AUTOSTART = Path.home() / ".config" / "autostart" / "agent-usage.desktop"
REFRESH_CHOICES = (2, 5, 10, 15, 30)
DEFAULT_SETTINGS = {"refresh_minutes": 5, "display": "used", "agents": ["codex", "claude", "antigravity"], "indicators": True, "language": "system",
                    "alerts": False, "alert_threshold": 90, "all_accounts": False, "character": characters.ORB,
                    "size": 72, "opacity": 100, "always_on_top": True}
TWEEN_SECONDS = 0.5
ORB_FPS = 30
REVEAL_MS = 220
SLIDE_SECONDS = 0.18
FAN_SECONDS = 0.28
BACKOFF_START = 300
BACKOFF_MAX = 1800
NAMES = {"codex": "Codex", "claude": "Claude", "antigravity": "Antigravity"}
ICONS = {"codex": "openai", "claude": "claude-color", "antigravity": "antigravity-color"}
CSS = b"""
.panel { background: #1f1f1f; color: #e8e8e8; border: 1px solid #3a3a3a; border-radius: 10px; font-size: 13px; }
.manager { background: #1c1c1f; color: #e8e8ea; }
.manager stacksidebar, .manager stacksidebar list { background: #202024; border: 0; }
.manager stacksidebar row { padding: 9px 12px; margin: 2px 8px; border-radius: 8px; color: #bdbdc4; }
.manager stacksidebar row:selected { background: #3a3f4b; color: #ffffff; font-weight: 600; }
.manager scrolledwindow, .manager viewport { background: #1c1c1f; border: 0; }
.heading { font-size: 16px; font-weight: 700; }
.setting { background: #26262b; border-radius: 8px; padding: 10px 12px; min-height: 26px; }
.preview { background: #141417; border-radius: 10px; padding: 10px; }
.state { background: #26262b; border: 1px solid #3a3a42; border-radius: 6px; padding: 4px 9px; color: #cccccc; box-shadow: none; font-size: 12px; }
.state.active { background: #3a3f4b; border-color: #4b8cf5; color: #ffffff; }
.card { background: #26262b; border-radius: 10px; border: 2px solid transparent; }
.card.active { border-color: #4b8cf5; }
.card.drop { background: transparent; border: 2px dashed #4a4a54; }
.card-name { font-size: 12px; font-weight: 600; }
.thumb { background: #1a1a1e; border-radius: 6px; }
.badge { font-size: 10px; padding: 1px 6px; border-radius: 8px; background: #2f3a52; color: #9ec1ff; }
.use { font-size: 10px; padding: 1px 6px; border-radius: 8px; background: #4b8cf5; color: #ffffff; font-weight: 700; }
.pill.primary { background: #4b8cf5; border-color: #4b8cf5; color: #ffffff; font-weight: 600; }
.plus { font-size: 22px; color: #4b8cf5; }
.title { font-weight: 700; font-size: 14px; }
.muted { color: #9a9a9a; }
.small { font-size: 12px; }
.tiny { font-size: 11px; }
.percent { font-weight: 600; }
.flat { background: transparent; border: 0; box-shadow: none; color: #d0d0d0; padding: 4px 6px; border-radius: 6px; }
.flat:hover, .row:hover { background: #2c2c2c; }
.row { border-radius: 8px; }
.selected { background: #2c2c2c; }
.card { background: #161616; border-radius: 10px; padding: 12px 14px; }
.pill { background: #2a2a2a; border: 1px solid #444; color: #e8e8e8; border-radius: 8px; padding: 4px 12px; box-shadow: none; }
.separator { background: #333333; min-height: 1px; }
.warning { color: #f5a524; }
entry { background: #161616; color: #e8e8e8; border: 1px solid #3a3a3a; }
.manager combobox button, .manager combobox button label { background: #2a2a2a; color: #e8e8e8; border-color: #444; box-shadow: none; }
"""


SHOW_REMAINING = False
LAST_VALUES = {}


def display_value(used):
    return 100 - used if SHOW_REMAINING else used


def percent_text(used):
    return f"{round(display_value(used))}%"


class Tween:
    """값이 바뀔 때 휙 바뀌지 않고 TWEEN_SECONDS 동안 이어서 바뀌게 한다."""

    def __init__(self, value, on_change):
        self.value = self.target = value
        self.on_change = on_change
        self.generation = 0

    def to(self, target):
        if target == self.target:
            return
        self.generation += 1
        generation, start, started = self.generation, self.value, GLib.get_monotonic_time()
        self.target = target

        def step():
            if generation != self.generation:
                return False
            progress = min(1.0, (GLib.get_monotonic_time() - started) / (TWEEN_SECONDS * 1e6))
            self.value = start + (target - start) * (1 - (1 - progress) ** 3)
            self.on_change(self.value)
            return progress < 1

        GLib.timeout_add(16, step)


def used_color(used):
    return (0.94, 0.27, 0.27) if used >= 90 else (0.96, 0.62, 0.04) if used >= 70 else (0.13, 0.77, 0.37)


def countdown(moment, compact=False):
    if moment is None:
        return ""
    seconds = int((moment - providers.now()).total_seconds())
    if seconds <= 0:
        return t("초기화됨")
    days, hours, minutes = seconds // 86400, seconds % 86400 // 3600, seconds % 3600 // 60
    if compact or i18n.LANGUAGE == "en":
        parts = [f"{days}d", f"{hours}h"] if days else [f"{hours}h", f"{minutes}m"] if hours else [f"{minutes}m"]
    else:
        parts = [f"{days}일", f"{hours}시간"] if days else [f"{hours}시간", f"{minutes}분"] if hours else [f"{minutes}분"]
    return " ".join(parts)


def expiry_text(credit):
    return credit["expires"].astimezone().strftime("%m-%d %H:%M") if credit["expires"] else t("만료 없음")


def plan_label(plan):
    # Codex 는 "self_serve_business_prolite" 같은 소문자 식별자를, Claude 는 이미 표시용 이름을 준다.
    return plan.removeprefix("self_serve_").replace("_", " ").title() if plan and plan.islower() else plan


def status_text(report):
    return {"expired": t("로그인 만료"), "limited": t("대기")}.get(report["status"], t("오류"))


def with_backoff(previous, fetched, backoff, now):
    """429 를 받은 계정은 5분부터 두 배씩(최대 30분) 쉬고, 그동안 마지막 정상값을 보여 준다.
    backoff 는 (다시 조회할 시각, 대기 초) 또는 None 이다. (보여 줄 보고, 새 backoff) 를 돌려준다."""
    if fetched["status"] != "limited":
        return fetched, None
    seconds = min(BACKOFF_MAX, backoff[1] * 2) if backoff else BACKOFF_START
    shown = previous if previous and previous["status"] == "ok" else fetched
    return shown, (now + seconds, seconds)


def headline(report):
    """상단바·부채꼴·패널 줄에 보여 줄 한도. 평소엔 가장 짧은 한도다. 다 쓴 한도가 있으면 그보다 긴 한도 중 가장 짧은 것을,
    더 긴 한도가 없으면 다 쓴 그 한도를 보여 준다. 길이가 같은 모델별 한도는 가장 많이 쓴 것을 쓴다."""
    tiers = {}
    for window in report.get("windows") or []:
        if window["seconds"] not in tiers or window["used"] > tiers[window["seconds"]]["used"]:
            tiers[window["seconds"]] = window
    ordered = [tiers[seconds] for seconds in sorted(tiers)]
    if not ordered:
        return None
    exhausted = [index for index, window in enumerate(ordered) if window["used"] >= 100]
    return ordered[min(exhausted[-1] + 1, len(ordered) - 1)] if exhausted else ordered[0]


def weekly(window):
    return window["seconds"] >= providers.WEEK


def icon(provider, size):
    return Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_size(str(ASSET_DIR / f"{ICONS[provider]}.svg"), size, size))


def label(text, *classes, xalign=0.0, expand=False):
    widget = Gtk.Label(label=text, xalign=xalign)
    widget.set_hexpand(expand)
    widget.set_ellipsize(Pango.EllipsizeMode.END)
    for name in classes:
        widget.get_style_context().add_class(name)
    return widget


class Bar(Gtk.DrawingArea):
    def __init__(self, used, width=-1, height=6, gray=False, key=None, text=None):
        """key 가 있으면 직전 렌더의 값에서 새 값으로 차오른다. text 라벨도 같이 바뀐다."""
        super().__init__()
        self.gray = gray
        self.text = text
        start = LAST_VALUES.get(key, used) if key else used
        if key:
            LAST_VALUES[key] = used
        self.tween = Tween(start, self.changed)
        self.changed(start)
        self.tween.to(used)
        self.set_size_request(width, height)
        self.set_valign(Gtk.Align.CENTER)
        self.set_hexpand(width < 0)
        self.connect("draw", self.draw)

    def changed(self, value):
        if self.text:
            self.text.set_text(percent_text(value))
        self.queue_draw()

    def draw(self, _widget, context):
        used = self.tween.value
        width, height = self.get_allocated_width(), self.get_allocated_height()
        radius = height / 2

        def rounded(length):
            context.new_sub_path()
            context.arc(radius, radius, radius, 1.5708, 4.7124)
            context.arc(max(radius, length - radius), radius, radius, 4.7124, 1.5708)
            context.close_path()

        context.set_source_rgb(0.22, 0.22, 0.22)
        rounded(width)
        context.fill()
        if display_value(used) > 0:
            context.set_source_rgb(*((0.56, 0.56, 0.58) if self.gray else used_color(used)))
            rounded(max(height, width * display_value(used) / 100))
            context.fill()


class Tickets(Gtk.DrawingArea):
    """리셋권 개수만큼(최대 3장) 겹친 티켓 그림."""

    WIDTH, HEIGHT = 30, 18

    def __init__(self, count):
        super().__init__()
        self.count = count
        self.set_size_request(self.WIDTH + 2 * 5 + 2, self.HEIGHT + 2 * 3 + 2)
        self.set_valign(Gtk.Align.CENTER)
        self.connect("draw", self.draw)

    def ticket(self, context, x, y):
        width, height, notch, radius = self.WIDTH, self.HEIGHT, 3.5, 3
        context.new_path()
        context.move_to(x + radius, y)
        context.line_to(x + width - radius, y)
        context.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
        context.arc_negative(x + width, y + height / 2, notch, -math.pi / 2, math.pi / 2)
        context.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
        context.line_to(x + radius, y + height)
        context.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
        context.arc_negative(x, y + height / 2, notch, math.pi / 2, -math.pi / 2)
        context.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
        context.close_path()

    def draw(self, _widget, context):
        shown = max(1, min(3, self.count))
        for index in range(shown):
            # 뒤 티켓일수록 오른쪽 위로 밀리고 어둡다. 맨 앞 티켓이 마지막에 그려진다.
            depth = shown - 1 - index
            x, y = 1 + depth * 5, 1 + (2 - depth) * 3 - (3 - shown) * 3
            self.ticket(context, x, y)
            if self.count == 0:
                context.set_source_rgba(1, 1, 1, 0.15)
            else:
                shade = 1 - depth * 0.22
                context.set_source_rgb(0.98 * shade, 0.74 * shade, 0.18 * shade)
            context.fill_preserve()
            context.set_source_rgba(0, 0, 0, 0.35)
            context.set_line_width(1)
            context.stroke()
            if depth == 0:
                context.set_dash([2, 2])
                context.move_to(x + self.WIDTH * 0.68, y + 3)
                context.line_to(x + self.WIDTH * 0.68, y + self.HEIGHT - 3)
                context.set_source_rgba(0, 0, 0, 0.4 if self.count else 0.2)
                context.stroke()
                context.set_dash([])


def clickable(child, callback, *classes, horizontal=14, vertical=11):
    # EventBox 는 CSS padding 을 그리지 않아서 안쪽 위젯 여백으로 준다.
    child.set_margin_start(horizontal)
    child.set_margin_end(horizontal)
    child.set_margin_top(vertical)
    child.set_margin_bottom(vertical)
    box = Gtk.EventBox()
    box.add(child)
    for name in ("row", *classes):
        box.get_style_context().add_class(name)
    box.connect("button-release-event", lambda *_args: callback())
    return box


def panel_origin(anchor, size, area):
    """패널 왼쪽 위 좌표. anchor 는 동그라미 (x, y, 너비, 높이), 없으면 작업 영역 오른쪽 위다."""
    area_x, area_y, area_width, area_height = area
    width, height = size
    if anchor is None:
        return area_x + area_width - width - 12, area_y + 8
    bubble_x, bubble_y, bubble_width, bubble_height = anchor
    x = bubble_x - width - 8 if bubble_x - width - 8 >= area_x else bubble_x + bubble_width + 8
    y = bubble_y + bubble_height - height if bubble_y + bubble_height / 2 > area_y + area_height / 2 else bubble_y
    return min(max(x, area_x), area_x + area_width - width), max(min(y, area_y + area_height - height - 8), area_y + 8)


# 원본(파랑 기준)에서 색상을 돌릴 양. 물 → 마법 → 불 → 전기 → 풀 순서로 원소처럼 완전히 바뀐다.
ELEMENTS = (0.0, 0.14, -0.58, -0.47, -0.29)
ELEMENT_HOLD = 3.5
ELEMENT_CHANGE = 1.2


def element_mix(seconds):
    """(지금 원소, 다음 원소, 다음 원소 비율 0~1). 한 원소에 머문 뒤 부드럽게 넘어간다."""
    span = ELEMENT_HOLD + ELEMENT_CHANGE
    current = int(seconds // span) % len(ELEMENTS)
    into = seconds % span - ELEMENT_HOLD
    progress = 0.0 if into <= 0 else into / ELEMENT_CHANGE
    return current, (current + 1) % len(ELEMENTS), progress * progress * (3 - 2 * progress)


def shift_hue(surface, delta):
    """ARGB32(premultiplied) 그림의 색상을 delta(0~1 한 바퀴)만큼 돌린 새 그림. 밝기·채도·투명도는 그대로다.
    cairo 의 HSL_HUE 합성은 반투명 가장자리에서 색이 틀어져서 픽셀을 직접 바꾼다."""
    data = bytes(surface.get_data())
    out = bytearray(data)
    for index in range(0, len(data), 4):
        alpha = data[index + 3]
        if alpha == 0:
            continue
        blue, green, red = data[index] / alpha, data[index + 1] / alpha, data[index + 2] / alpha
        hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
        red, green, blue = colorsys.hsv_to_rgb((hue + delta) % 1.0, saturation, value)
        out[index], out[index + 1], out[index + 2] = round(blue * alpha), round(green * alpha), round(red * alpha)
    return cairo.ImageSurface.create_for_data(out, cairo.FORMAT_ARGB32, surface.get_width(), surface.get_height(), surface.get_stride())


def draw_orb(context, size, seconds, variants):
    """Codex 이미지 생성으로 만든 오브 그림을 천천히 돌리고 숨쉬게 하며, 원소별로 색상을 돌린 그림 사이를 넘어간다."""
    context.set_operator(cairo.OPERATOR_SOURCE)
    context.set_source_rgba(0, 0, 0, 0)
    context.paint()
    context.set_operator(cairo.OPERATOR_OVER)
    width = variants[0].get_width()
    center = size / 2
    breathe = 1 + 0.035 * math.sin(seconds * 2 * math.pi / 4.0)
    context.translate(center, center)
    context.rotate(seconds * 2 * math.pi / 40.0)
    context.scale(breathe * size / width, breathe * size / width)
    context.translate(-width / 2, -width / 2)
    current, following, progress = element_mix(seconds)
    context.set_source_surface(variants[current], 0, 0)
    context.paint()
    if progress > 0:
        context.set_source_surface(variants[following], 0, 0)
        context.paint_with_alpha(progress)


def orb_surface(pixels):
    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(ASSET_DIR / "orb.png"), pixels, pixels)
    return Gdk.cairo_surface_create_from_pixbuf(pixbuf, 1, None)


def load_orb(pixels):
    orb = orb_surface(pixels)
    return [shift_hue(orb, delta) for delta in ELEMENTS]


def character_view():
    """캐릭터용 투명 웹뷰. clawd 테마의 CSS 애니메이션 SVG 때문에 웹 엔진으로 그리고, JS 는 끈다."""
    gi.require_version("WebKit2", "4.1")
    from gi.repository import WebKit2
    view = WebKit2.WebView(settings=WebKit2.Settings(enable_javascript=False, allow_file_access_from_file_urls=True))
    view.set_background_color(Gdk.RGBA(red=0, green=0, blue=0, alpha=0))
    return view


def draw_checker(context, width, height, cell=8):
    """미리보기 바탕. 캐릭터의 투명한 부분이 보이게 체크무늬를 깐다."""
    for row in range(math.ceil(height / cell)):
        for column in range(math.ceil(width / cell)):
            shade = 0.165 if (row + column) % 2 else 0.137
            context.set_source_rgb(shade, shade, shade + 0.02)
            context.rectangle(column * cell, row * cell, cell, cell)
            context.fill()


def thumbnail_pixbuf(character, size):
    """평상시 그림의 첫 장면을 size 정사각형 안에 맞춘 GdkPixbuf. 설정 카드용이라 움직이지 않는다."""
    folder = character["folder"]
    if character["kind"] == "pet":
        sheet = GdkPixbuf.Pixbuf.new_from_file(str(folder / character["sheet"]))
        return fit_pixbuf(sheet.new_subpixbuf(0, 0, *characters.PET_CELL), size)
    path = str(folder / character["files"]["normal"])
    if not character["crop"]:
        return GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size, size, True)
    left, top, width, height, ratio = character["crop"]
    image_width = max(1, round(size / max(width, height * ratio)))
    image = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, image_width, max(1, round(image_width * ratio)), False)
    x, y = min(image.get_width() - 1, max(0, round(left * image.get_width()))), min(image.get_height() - 1, max(0, round(top * image.get_height())))
    w = max(1, min(image.get_width() - x, round(width * image.get_width())))
    h = max(1, min(image.get_height() - y, round(height * image.get_height())))
    return fit_pixbuf(image.new_subpixbuf(x, y, w, h), size)


def fit_pixbuf(pixbuf, size):
    scale = size / max(pixbuf.get_width(), pixbuf.get_height())
    return pixbuf.scale_simple(max(1, round(pixbuf.get_width() * scale)), max(1, round(pixbuf.get_height() * scale)), GdkPixbuf.InterpType.BILINEAR)

class Bubble(Gtk.Window):
    def __init__(self, app):
        super().__init__(type=Gtk.WindowType.TOPLEVEL, title="agent-usage-bubble")
        self.app = app
        self.size = app.settings["size"]
        self.orb_job = 0
        self.set_decorated(False)
        self.stick()
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        # 누를 때 포커스를 가져가면 열린 패널이 focus-out 으로 먼저 닫혀서 다시 열려 버린다.
        self.set_accept_focus(False)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_visual(self.get_screen().get_rgba_visual())
        self.set_app_paintable(True)
        self.set_default_size(self.size, self.size)
        self.set_size_request(self.size, self.size)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.pressed = None
        self.connect("draw", self.draw)
        self.connect("button-press-event", self.press)
        self.connect("motion-notify-event", self.motion)
        self.connect("button-release-event", self.release)
        self.connect("configure-event", self.moved)
        self.menu = self.make_menu()
        self.orb = load_orb(self.size * self.get_scale_factor())
        self.view = None
        self.character = None
        self.mood = "normal"
        GLib.timeout_add(1000 // ORB_FPS, self.tick)
        saved = app.state.get("bubble")
        if not saved:
            area = Gdk.Display.get_default().get_primary_monitor().get_workarea()
            saved = (area.x + area.width - self.size - 24, area.y + area.height - self.size - 24)
        # 끄는 중에는 get_position 이 늦게 갱신돼서 configure-event 좌표를 따로 들고 있는다.
        self.position = tuple(saved)
        self.move(*saved)
        self.apply_look()
        self.show_all()

    def draw(self, _widget, context):
        if self.view:
            context.set_operator(cairo.OPERATOR_SOURCE)
            context.set_source_rgba(0, 0, 0, 0)
            context.paint()
            return False
        draw_orb(context, self.size, GLib.get_monotonic_time() / 1e6, self.orb)

    def tick(self):
        if self.get_visible() and not self.view:
            self.queue_draw()
        return True

    def show_character(self, character):
        """character 가 None 이면 오브로 돌아간다. 캐릭터는 투명 웹뷰에 그린다(clawd 테마의 CSS 애니메이션 SVG 때문)."""
        if self.get_child():
            self.remove(self.get_child())
        self.view = None
        self.character = character
        if character:
            self.view = character_view()
            # 웹뷰가 누르기·끌기를 먹지 않게 위에 덮어 창으로 넘긴다.
            cover = Gtk.EventBox(above_child=True, visible_window=False)
            cover.add(self.view)
            self.add(cover)
            cover.show_all()
            self.load_page()
        self.queue_draw()

    def apply_look(self):
        """설정의 크기·투명도·항상 위를 창에 반영한다. 크기는 가운데를 기준으로 바꾸고 작업 영역 안에 둔다."""
        settings = self.app.settings
        self.set_keep_above(settings["always_on_top"])
        Gtk.Widget.set_opacity(self, settings["opacity"] / 100)
        if settings["size"] == self.size:
            return
        center_x, center_y = self.center()
        self.size = settings["size"]
        area = self.app.workarea_at(center_x, center_y)
        x = min(max(round(center_x - self.size / 2), area.x), area.x + area.width - self.size)
        y = min(max(round(center_y - self.size / 2), area.y), area.y + area.height - self.size)
        self.set_size_request(self.size, self.size)
        self.resize(self.size, self.size)
        self.position = (x, y)
        self.move(x, y)
        self.app.state["bubble"] = [x, y]
        self.load_page()
        self.reload_orb()

    def reload_orb(self):
        """크기를 끄는 동안 매번 다시 만들지 않게 잠깐 기다렸다가, 오래 걸리는 색 돌리기는 스레드에서 한다."""
        self.orb_job += 1
        job = self.orb_job

        def start():
            if job != self.orb_job:
                return False
            orb = orb_surface(self.size * self.get_scale_factor())

            def work():
                variants = [shift_hue(orb, delta) for delta in ELEMENTS]
                GLib.idle_add(lambda: job == self.orb_job and setattr(self, "orb", variants) or False)

            threading.Thread(target=work, daemon=True).start()
            return False

        GLib.timeout_add(400, start)

    def set_mood(self, mood):
        if mood != self.mood:
            self.mood = mood
            self.load_page()

    def load_page(self):
        if self.view:
            self.view.load_html(characters.page(self.character, self.mood, self.size), self.character["folder"].as_uri() + "/")

    def press(self, _widget, event):
        if event.button == 1:
            self.pressed = (event.x_root, event.y_root, event.time)
        elif event.button == 3:
            self.menu.popup_at_pointer(event)

    def motion(self, _widget, event):
        if self.pressed and abs(event.x_root - self.pressed[0]) + abs(event.y_root - self.pressed[1]) > 6:
            self.pressed = None
            self.begin_move_drag(1, int(event.x_root), int(event.y_root), event.time)

    def release(self, _widget, event):
        if self.pressed and event.button == 1:
            self.pressed = None
            self.app.toggle_from_bubble()

    def moved(self, _widget, event):
        # 다른 창이 앞으로 올 때도 configure-event 가 와서, 위치가 실제로 바뀐 경우만 처리한다.
        if (event.x, event.y) == self.position:
            return
        self.position = (event.x, event.y)
        # 펼친 부채꼴과 동그라미에 붙여 연 패널이 함께 따라온다.
        if self.app.fan.opened:
            self.app.fan.follow()
        self.app.follow_anchor()
        position = [event.x, event.y]
        if self.app.state.get("bubble") != position:
            self.app.state["bubble"] = position
            GLib.timeout_add(500, lambda: accounts.save_state(self.app.state) or False)

    def anchor(self):
        x, y = self.position
        return x, y, self.size, self.size

    def center(self):
        x, y = self.position
        return x + self.size / 2, y + self.size / 2

    def make_menu(self):
        menu = Gtk.Menu()
        for text, callback in ((t("전체 보기"), lambda: self.app.show_all_agents()), (t("설정"), lambda: self.app.open_settings()),
                               (t("새로고침"), lambda: self.app.refresh(force=True)), (t("종료"), Gtk.main_quit)):
            item = Gtk.MenuItem(label=text)
            item.connect("activate", lambda _item, callback=callback: callback())
            menu.append(item)
        menu.show_all()
        return menu


def items_clear(points, item):
    """부채꼴 항목끼리 겹치지 않는가. 항목은 위쪽 이름표(사각형)와 아래 동그라미(반지름 below)다."""
    half, above, below = item

    def pill(x, y):
        return x - half, y - above, x + half, y - below - 6

    for index, (x1, y1) in enumerate(points):
        for x2, y2 in points[index + 1:]:
            if math.dist((x1, y1), (x2, y2)) < 2 * below:
                return False
            if abs(x1 - x2) < 2 * half and abs(y1 - y2) < above - below - 6:
                return False
            for (px, py), (cx, cy) in (((x1, y1), (x2, y2)), ((x2, y2), (x1, y1))):
                left, top, right, bottom = pill(px, py)
                if math.dist((cx, cy), (min(max(cx, left), right), min(max(cy, top), bottom))) < below:
                    return False
    return True


@functools.lru_cache(maxsize=64)
def fan_layout(bubble_center, area, item, count, radius=80, limit=238, spread=54):
    """(반지름, 각도 목록). 항목이 많으면 간격을 360/count 까지 좁혀 오브를 둘러싼다. 겹치거나 작업 영역을 벗어나면
    먼저 그 모양 그대로 반지름을 limit 까지 키워 보고, 그래도 안 되면(구석 등) 간격을 좁혀 가며 찾는다."""
    preferred = min(spread, 360 / max(count, 1))
    sizes = range(radius, limit + 1, 4)
    candidates = [(size, preferred) for size in sizes] + [(size, angle) for size in sizes for angle in range(int(preferred) - 2, 9, -2)]
    for size, angle in candidates:
        found = fan_angles(bubble_center, area, size, item, count, angle, fallback=False)
        if found:
            return size, found
    return limit, fan_angles(bubble_center, area, limit, item, count, preferred)


def fan_angles(bubble_center, area, radius=80, item=(32, 62, 22), count=3, spread=54, fallback=True):
    """부채꼴 항목 각도(라디안, 수학 좌표). 위(아래쪽이 좁으면 아래)로 펼치고, 항목이 작업 영역 밖으로
    나가면 화면 가운데 쪽으로 필요한 만큼만 돌린다. item 은 (반너비, 위 여유, 아래 여유)다."""
    x, y = bubble_center
    area_x, area_y, area_width, area_height = area
    half_width, above, below = item
    vertical = math.pi / 2 if y - area_y > radius + above else -math.pi / 2
    toward = math.atan2(y - (area_y + area_height / 2), (area_x + area_width / 2) - x)
    turn = math.atan2(math.sin(toward - vertical), math.cos(toward - vertical))

    def spread_from(base):
        return [base + math.radians(((count - 1) / 2 - index) * spread) for index in range(count)]

    def fits(angles):
        points = [(x + radius * math.cos(angle), y - radius * math.sin(angle)) for angle in angles]
        for item_x, item_y in points:
            if item_x - half_width < area_x or item_x + half_width > area_x + area_width:
                return False
            if item_y - above < area_y or item_y + below > area_y + area_height:
                return False
        return items_clear(points, item)

    for step in range(21):
        angles = spread_from(vertical + turn * step / 20)
        if fits(angles):
            return angles
    return spread_from(toward) if fallback else None


class Fan(Gtk.Window):
    GAP = 44  # 오브 가장자리에서 부채꼴 동그라미 중심까지
    DISC = 22
    HALF = 300
    PILL = (64, 34)

    def __init__(self, app):
        # POPUP 은 창 관리자가 위치를 화면 안으로 끌어당기지 않아서 구석에서도 중심이 어긋나지 않는다.
        super().__init__(type=Gtk.WindowType.POPUP)
        self.app = app
        self.set_visual(self.get_screen().get_rgba_visual())
        self.set_app_paintable(True)
        self.set_size_request(2 * self.HALF, 2 * self.HALF)
        self.add_events(Gdk.EventMask.BUTTON_RELEASE_MASK)
        self.progress = 0.0
        self.motion = 0
        self.opened = False
        self.icons = {}
        self.tweens = {}
        self.connect("draw", self.draw)
        self.connect("button-release-event", self.release)

    def positions(self, progress=1.0):
        """(provider, account, 번호, x, y, 나타난 정도) 목록. 번호는 계정이 여럿일 때 배지에 쓰고 아니면 None 이다."""
        center_x, center_y = self.app.bubble.center()
        area = self.app.workarea_at(center_x, center_y)
        items = self.app.fan_items()
        above = self.DISC + self.PILL[1] + 6
        radius, angles = fan_layout((center_x, center_y), (area.x, area.y, area.width, area.height), (self.PILL[0] / 2, above, self.DISC),
                                    len(items), round(self.app.bubble.size / 2 + self.GAP), self.HALF - above)
        result = []
        for index, ((provider, account, number), angle) in enumerate(zip(items, angles)):
            # 항목마다 조금씩 늦게 나오게 한다. 항목이 많아도 전체 시간이 늘지 않게 간격을 줄인다.
            local = min(1.0, max(0.0, progress * 1.3 - index * 0.45 / max(len(items), 3)))
            eased = 1 - (1 - local) ** 3
            result.append((provider, account, number, self.HALF + radius * eased * math.cos(angle), self.HALF - radius * eased * math.sin(angle), eased))
        return result

    def hit_rect(self, x, y):
        width, height = self.PILL
        return int(x - width / 2), int(y - self.DISC - height - 6), width, height + 6 + 2 * self.DISC

    def open(self):
        self.show_all()
        # 닫히는 애니메이션 중에 다시 열면 창이 아직 떠 있어서 저절로 위로 오지 않는다.
        self.get_window().raise_()
        self.follow()
        self.opened = True
        self.animate(True)

    def follow(self):
        center_x, center_y = self.app.bubble.center()
        self.move(int(center_x - self.HALF), int(center_y - self.HALF))
        region = cairo.Region([cairo.RectangleInt(*self.hit_rect(x, y)) for *_item, x, y, _ in self.positions()])
        self.input_shape_combine_region(region)
        self.queue_draw()

    def close(self):
        if self.opened:
            self.opened = False
            self.animate(False)

    def animate(self, opening):
        self.motion += 1
        motion, started, start = self.motion, GLib.get_monotonic_time(), self.progress

        def step():
            if motion != self.motion:
                return False
            elapsed = (GLib.get_monotonic_time() - started) / (FAN_SECONDS * 1e6)
            self.progress = min(1.0, start + elapsed) if opening else max(0.0, start - elapsed)
            self.queue_draw()
            if 0 < self.progress < 1:
                return True
            if not opening:
                self.hide()
            return False

        GLib.timeout_add(16, step)

    def icon(self, provider, scale):
        if (provider, scale) not in self.icons:
            self.icons[(provider, scale)] = GdkPixbuf.Pixbuf.new_from_file_at_size(str(ASSET_DIR / f"{ICONS[provider]}.svg"), 20 * scale, 20 * scale)
        return self.icons[(provider, scale)]

    def text(self, context, x, y, value, font, rgba):
        layout = PangoCairo.create_layout(context)
        # 투명 창에서 서브픽셀 글자 다듬기를 쓰면 글자 가장자리에 색이 번진다.
        options = cairo.FontOptions()
        options.set_antialias(cairo.ANTIALIAS_GRAY)
        PangoCairo.context_set_font_options(layout.get_context(), options)
        layout.context_changed()
        layout.set_font_description(Pango.FontDescription(font))
        layout.set_text(value, -1)
        width, _ = layout.get_pixel_size()
        context.move_to(x - width / 2, y)
        context.set_source_rgba(*rgba)
        PangoCairo.show_layout(context, layout)

    def draw(self, _widget, context):
        context.set_operator(cairo.OPERATOR_SOURCE)
        context.set_source_rgba(0, 0, 0, 0)
        context.paint()
        context.set_operator(cairo.OPERATOR_OVER)
        scale = self.get_scale_factor()
        for provider, account, number, x, y, appear in self.positions(self.progress):
            if appear <= 0:
                continue
            context.push_group()
            used, reset, image = self.app.fan_values(account)
            key = (provider, account and account["id"])
            if used is not None:
                tween = self.tweens.setdefault(key, Tween(used, lambda _value: self.queue_draw()))
                tween.to(used)
                used = tween.value
            # 글자를 그린 뒤 남은 현재 점에서 arc 가 선을 이어 그리지 않게 경로를 비운다.
            context.new_path()
            context.arc(x, y, self.DISC, 0, 2 * math.pi)
            context.set_source_rgb(0.12, 0.12, 0.12)
            context.fill_preserve()
            context.set_source_rgba(1, 1, 1, 0.18)
            context.set_line_width(1.2)
            context.stroke()
            context.set_line_width(3)
            context.arc(x, y, self.DISC - 3, 0, 2 * math.pi)
            context.set_source_rgba(1, 1, 1, 0.1)
            context.stroke()
            if used is not None:
                context.arc(x, y, self.DISC - 3, -math.pi / 2, -math.pi / 2 + 2 * math.pi * display_value(used) / 100)
                context.set_source_rgb(*used_color(used))
                context.stroke()
            if image is not None:
                # Codex 이미지 한도. 아이콘(반지름 10)에 닿지 않게 안쪽에 얇게 그린다.
                context.new_path()
                context.set_line_width(2)
                context.arc(x, y, self.DISC - 8, 0, 2 * math.pi)
                context.set_source_rgba(1, 1, 1, 0.1)
                context.stroke()
                context.arc(x, y, self.DISC - 8, -math.pi / 2, -math.pi / 2 + 2 * math.pi * display_value(image) / 100)
                context.set_source_rgb(*used_color(image))
                context.stroke()
            context.save()
            context.translate(x - 10, y - 10)
            context.scale(1 / scale, 1 / scale)
            Gdk.cairo_set_source_pixbuf(context, self.icon(provider, scale), 0, 0)
            context.paint()
            context.restore()
            if number is not None:
                badge_x, badge_y = x + self.DISC * 0.72, y + self.DISC * 0.72
                context.new_path()
                context.arc(badge_x, badge_y, 7.5, 0, 2 * math.pi)
                context.set_source_rgb(0.25, 0.25, 0.25)
                context.fill_preserve()
                context.set_source_rgba(1, 1, 1, 0.35)
                context.set_line_width(1)
                context.stroke()
                self.text(context, badge_x, badge_y - 7, str(number), "Sans Bold 7.5", (1, 1, 1, 1))
            width, height = self.PILL
            left, top = x - width / 2, y - self.DISC - height - 6
            context.new_sub_path()
            for corner_x, corner_y, angle in ((left + width - 8, top + 8, -math.pi / 2), (left + width - 8, top + height - 8, 0),
                                              (left + 8, top + height - 8, math.pi / 2), (left + 8, top + 8, math.pi)):
                context.arc(corner_x, corner_y, 8, angle, angle + math.pi / 2)
            context.close_path()
            context.set_source_rgba(0.08, 0.08, 0.08, 0.85)
            context.fill()
            self.text(context, x, top + 3, percent_text(used) if used is not None else reset, "Sans Bold 9.5", (1, 1, 1, 1))
            if used is not None:
                self.text(context, x, top + 18, reset, "Sans 7.5", (0.7, 0.7, 0.7, 1))
            context.pop_group_to_source()
            context.paint_with_alpha(appear)

    def anchor(self):
        """펼친 동그라미 전부(이름표 포함)와 오브를 감싸는 사각형. 패널을 이 바깥에 열어 어느 동그라미도 가리지 않는다."""
        # 끄는 중에는 get_position 이 늦어서 동그라미 중심에서 계산한다.
        center_x, center_y = self.app.bubble.center()
        rects = [(center_x - self.HALF + left, center_y - self.HALF + top, width, height)
                 for left, top, width, height in (self.hit_rect(x, y) for *_item, x, y, _ in self.positions())]
        rects.append(self.app.bubble.anchor())
        left, top = min(r[0] for r in rects), min(r[1] for r in rects)
        return left, top, max(r[0] + r[2] for r in rects) - left, max(r[1] + r[3] for r in rects) - top

    def release(self, _widget, event):
        for provider, account, _number, x, y, _ in self.positions():
            left, top, width, height = self.hit_rect(x, y)
            if left <= event.x <= left + width and top <= event.y <= top + height:
                self.app.open_agent(provider, account)


class App:
    def __init__(self):
        self.state = accounts.load_state()
        self.settings = {**DEFAULT_SETTINGS, **self.state.get("settings", {})}
        i18n.set_language(self.settings["language"])
        self.apply_display()
        self.reports, self.backoff, self.sent = cache.load()
        Notify.init("agent-usage")
        try:
            self.accounts = accounts.list_accounts(self.state)
        except Exception:
            self.accounts = []
        self.revealers = {}
        self.revealing = None
        self.settings_window = None
        self.settings_tab = "general"
        self.ticket_lists = set()
        self.loading = False
        self.sort_by_usage = True
        self.expanded = set()
        self.logins = []
        self.focused = False
        self.error = None
        self.indicators = {provider: self.make_indicator(provider) for provider in NAMES}
        self.apply_indicators()
        self.window = self.make_window()
        self.anchor = None
        self.anchor_source = None
        self.target = (0, 0)
        self.closing = False
        self.motion = 0
        self.fan = Fan(self)
        self.bubble = Bubble(self)
        self.apply_character()
        self.timer = None
        self.schedule()
        self.refresh()
        GLib.timeout_add_seconds(60, self.update_indicators, True)

    # 데이터

    def key(self, account):
        return account["provider"], account["id"]

    def provider_accounts(self, provider):
        return [account for account in self.accounts if account["provider"] == provider]

    def selected(self, provider):
        items = self.provider_accounts(provider)
        chosen = self.state["selected"].get(provider)
        return next((account for account in items if account["id"] == chosen), items[0] if items else None)

    def interval(self):
        return self.settings["refresh_minutes"] * 60

    def schedule(self):
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add_seconds(self.interval(), self.refresh)

    def refresh(self, *_args, force=False):
        """force 는 사용자가 누른 새로고침이다. 갱신 주기를 무시하지만 429 대기는 지킨다."""
        if self.loading:
            return True
        self.loading = True
        self.render()
        threading.Thread(target=self.collect, args=(force,), daemon=True).start()
        return True

    def fetch_politely(self, account, now, force):
        key = self.key(account)
        backoff = self.backoff.get(key)
        previous = self.reports.get(key)
        if backoff and now < backoff[0]:
            return previous or {"status": "limited", "error": t("대기"), "windows": []}
        # 자동 갱신 타이머가 주기보다 조금 일찍 울려도 건너뛰지 않게 30초 여유를 둔다.
        if not force and previous and now - previous.get("fetched_at", 0) < self.interval() - 30:
            return previous
        report, self.backoff[key] = with_backoff(previous, {**providers.fetch(account), "fetched_at": now}, backoff, now)
        return report

    def collect(self, force):
        try:
            found = accounts.list_accounts(self.state)
            now = time.time()
            with ThreadPoolExecutor(max_workers=6) as pool:
                reports = dict(zip(map(self.key, found), pool.map(lambda account: self.fetch_politely(account, now, force), found)))
        except Exception as error:
            GLib.idle_add(self.finish, None, None, str(error))
            return
        GLib.idle_add(self.finish, found, reports, None)

    def finish(self, found, reports, error):
        self.loading = False
        if error:
            self.error = error
        else:
            self.error = None
            self.accounts, self.reports = found, reports
            if self.settings["alerts"]:
                self.send_alerts(alerts.check({key: report for key, report in reports.items() if key[0] in self.settings["agents"]},
                                         self.sent, self.settings["alert_threshold"]))
            cache.save(self.reports, self.backoff, self.sent)
        self.render()
        return False

    def send_alerts(self, events):
        for kind, (provider, account_id), window in events:
            if kind == "full":
                body = t("한도를 다 썼습니다")
            elif kind == "reset":
                body = t("한도가 초기화됐습니다")
            else:
                body = (t("남은 양") if SHOW_REMAINING else t("사용률")) + " " + percent_text(window["used"])
            if len(self.provider_accounts(provider)) > 1:
                account = next((item for item in self.accounts if self.key(item) == (provider, account_id)), None)
                body += f" · {account['label']}" if account else ""
            Notify.Notification.new(f"{NAMES[provider]} · {window['label']}", body, str(ASSET_DIR / f"{ICONS[provider]}.svg")).show()

    # 상단바

    def make_indicator(self, provider):
        indicator = AyatanaAppIndicator3.Indicator.new(f"agent-usage-{provider}", ICONS[provider], AyatanaAppIndicator3.IndicatorCategory.APPLICATION_STATUS)
        indicator.set_icon_theme_path(str(ASSET_DIR))
        indicator.set_icon_full(ICONS[provider], NAMES[provider])
        indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)
        self.indicator_menu(indicator)
        return indicator

    def indicator_menu(self, indicator):
        menu = Gtk.Menu()
        for text, callback in ((t("사용량 열기"), lambda: self.show_panel()), (t("설정"), lambda: self.open_settings()),
                               (t("새로고침"), lambda: self.refresh(force=True)), (t("종료"), Gtk.main_quit)):
            item = Gtk.MenuItem(label=text)
            item.connect("activate", lambda _item, callback=callback: callback())
            menu.append(item)
        menu.show_all()
        indicator.set_menu(menu)
        indicator.set_secondary_activate_target(menu.get_children()[0])

    def visible_providers(self):
        return [provider for provider in NAMES if provider in self.settings["agents"]]

    def apply_indicators(self):
        for provider, indicator in self.indicators.items():
            active = self.settings["indicators"] and provider in self.settings["agents"]
            indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE if active else AyatanaAppIndicator3.IndicatorStatus.PASSIVE)

    def apply_display(self):
        global SHOW_REMAINING
        SHOW_REMAINING = self.settings["display"] == "remaining"

    def indicator_text(self, provider):
        account = self.selected(provider)
        report = self.reports.get(self.key(account)) if account else None
        if report is None:
            return "···"
        if report["status"] != "ok":
            return status_text(report)
        # 상단바는 트레이 아이콘이 많으면 라벨을 잘라서 사용률만 둔다. 남은 시간은 패널에서 보인다.
        top = headline(report)
        return t("주") + " " + percent_text(top["used"]) if weekly(top) else percent_text(top["used"])

    # 패널

    def make_window(self):
        window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL, title=t("사용량"))
        window.set_decorated(False)
        window.set_keep_above(True)
        window.set_skip_taskbar_hint(True)
        window.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        window.set_default_size(440, -1)
        visual = window.get_screen().get_rgba_visual()
        if visual:
            window.set_visual(visual)
            window.set_app_paintable(True)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        window.connect("delete-event", lambda *_args: self.close_panel() or True)
        window.connect("key-press-event", lambda _w, event: event.keyval == Gdk.KEY_Escape and self.close_panel())
        # 포커스를 한 번도 받지 못한 채 숨기면 창이 뜨자마자 사라진다.
        window.connect("focus-in-event", lambda *_args: setattr(self, "focused", True))
        # 동그라미로 연 패널은 다른 곳을 눌러도 열어 둔다. 동그라미나 Esc 로 닫는다.
        window.connect("focus-out-event", lambda *_args: self.focused and not self.logins and self.anchor is None and self.close_panel())
        window.connect("hide", lambda *_args: setattr(self, "focused", False))
        window.connect("map-event", self.panel_over_fan)
        window.connect("focus-in-event", self.panel_over_fan)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.body.get_style_context().add_class("panel")
        window.add(self.body)
        return window

    def panel_over_fan(self, *_args):
        # 부채꼴은 POPUP 이라 창 관리자가 패널을 올려도 그 위에 남는다. 나중에 연 패널이 위에 오게 부채꼴을 패널 바로 아래로 내린다.
        if self.window.get_visible() and self.fan.get_visible():
            self.fan.get_window().restack(self.window.get_window(), False)
        return False

    def workarea(self):
        return self.workarea_at(*self.anchor[:2]) if self.anchor else Gdk.Display.get_default().get_primary_monitor().get_workarea()

    def workarea_at(self, x, y):
        return Gdk.Display.get_default().get_monitor_at_point(int(x), int(y)).get_workarea()

    def show_panel(self, *_args, source=None):
        """source 는 패널을 붙일 사각형을 돌려주는 함수다. 없으면 상단바 아래(작업 영역 오른쪽 위)에 연다."""
        if self.window.get_visible() and not self.closing:
            if source:
                self.anchor_source, self.anchor = source, source()
            self.render()
            self.window.present()
            self.panel_over_fan()
            return
        self.anchor_source = source
        self.anchor = source() if source else None
        self.window.set_opacity(0)
        self.window.show_all()
        self.render()
        self.window.present()
        self.panel_over_fan()
        self.slide(opening=True)

    def close_panel(self):
        if self.window.get_visible() and not self.closing:
            self.slide(opening=False)

    def toggle_from_bubble(self):
        if self.fan.opened:
            self.fan.close()
            self.close_panel()
        else:
            self.fan.open()

    def show_all_agents(self):
        self.expanded = set(self.visible_providers())
        self.show_panel(source=self.fan.anchor if self.fan.opened else self.bubble.anchor)

    def fan_items(self):
        """부채꼴 항목 (provider, account, 배지 번호). 모든 계정 표시를 켜면 계정마다 하나씩 나온다."""
        if not self.settings["all_accounts"]:
            return [(provider, self.selected(provider), None) for provider in self.visible_providers()]
        items = []
        for provider in self.visible_providers():
            found = self.provider_accounts(provider)
            items += [(provider, account, index if len(found) > 1 else None) for index, account in enumerate(found, 1)] or [(provider, None, None)]
        return items

    def open_agent(self, provider, account=None):
        if account and account["id"] != self.selected(provider)["id"]:
            self.state["selected"][provider] = account["id"]
            accounts.save_state(self.state)
        elif self.window.get_visible() and not self.closing and self.expanded == {provider}:
            self.close_panel()
            return
        self.expanded = {provider}
        self.show_panel(source=self.fan.anchor)

    def follow_anchor(self):
        if self.anchor_source and self.window.get_visible() and not self.closing:
            self.anchor = self.anchor_source()
            self.place()

    def fan_values(self, account):
        """(헤드라인 사용률, 이름표 아랫줄, 이미지 한도 사용률)."""
        report = self.reports.get(self.key(account)) if account else None
        if report is None:
            return None, "···", None
        if report["status"] != "ok":
            return None, status_text(report), None
        top = headline(report)
        reset = countdown(top["reset_at"], compact=True)
        image = report["image"]["used"] if report.get("image") else None
        # 이름표는 64px 라 영어는 "Weekly" 대신 "W" 로 줄인다.
        return top["used"], t("주간 {v0}", v0=reset) if weekly(top) else reset, image

    def slide(self, opening):
        # 투명도와 위치를 함께 바꿔 동그라미(또는 상단바) 쪽에서 밀려 나오는 것처럼 보이게 한다.
        self.closing = not opening
        self.motion += 1
        motion, started = self.motion, GLib.get_monotonic_time()
        x, y = self.target
        if self.anchor is None:
            offset_x, offset_y = 0, -14
        else:
            offset_x, offset_y = (18 if self.anchor[0] > x else -18), 0

        def step():
            if motion != self.motion:
                return False
            progress = min(1.0, (GLib.get_monotonic_time() - started) / (SLIDE_SECONDS * 1e6))
            eased = 1 - (1 - progress) ** 3
            shown = eased if opening else 1 - eased
            self.window.set_opacity(shown)
            self.window.move(round(x + offset_x * (1 - shown)), round(y + offset_y * (1 - shown)))
            if progress < 1:
                return True
            if not opening:
                self.window.hide()
                self.window.set_opacity(1)
                self.closing = False
            return False

        step()
        GLib.timeout_add(16, step)

    def place(self):
        area = self.workarea()
        size = (self.window.get_size()[0], self.body.get_preferred_height()[1])
        self.target = panel_origin(self.anchor, size, (area.x, area.y, area.width, area.height))
        if not self.closing:
            self.window.move(*self.target)

    def update_indicators(self, resend=False):
        self.fan.queue_draw()
        for provider in NAMES:
            if resend:
                # GNOME AppIndicator 확장은 처음 받은 라벨을 그리지 않고 바뀔 때만 그린다. 매분 비웠다 다시 넣어 바뀐 것으로 보낸다.
                self.indicators[provider].set_label("", "")
            self.indicators[provider].set_label(self.indicator_text(provider), "")
        return True

    def render(self, *_args):
        # GLib.idle_add 로도 불린다. True 를 돌려주면 끝없이 다시 그려 클릭이 먹지 않는다.
        self.update_indicators()
        self.bubble.set_mood(self.mood())
        if not self.window.get_visible():
            return False
        for child in self.body.get_children():
            self.body.remove(child)
        self.revealers = {}
        header = self.header()
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        if self.error:
            message = label(self.error, "warning", "small")
            message.set_margin_start(14)
            content.pack_start(message, False, False, 4)
        for session in self.logins:
            content.pack_start(self.login_block(session), False, False, 0)
        for provider in self.ordered_providers():
            content.pack_start(self.provider_section(provider), False, False, 0)
        footer = Gtk.Box(margin_bottom=8)
        # 작업 영역보다 긴 창은 GNOME 이 다른 모니터로 밀어내서, 넘치는 목록은 스크롤로 넣는다.
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        scroller.add(content)
        self.body.pack_start(header, False, False, 0)
        self.body.pack_start(scroller, True, True, 0)
        self.body.pack_start(footer, False, False, 0)
        self.body.show_all()
        # 창에 붙은 뒤에 재야 CSS 글꼴·여백이 반영된 높이가 나온다.
        fixed = sum(part.get_preferred_height()[1] for part in (header, footer))
        limit = max(200, self.workarea().height - 16 - fixed - 2)
        # 창은 최소 높이로 줄어들어서, 내용 높이(화면 한도까지)를 최소값으로 준다.
        scroller.set_max_content_height(limit)
        self.scroller, self.content, self.limit = scroller, content, limit
        self.fit()
        if self.revealing in self.revealers:
            self.reveal(self.revealing, True)
        self.revealing = None
        return False

    def fit(self):
        # 창은 최소 높이로 줄어들어서, 내용 높이(화면 한도까지)를 최소값으로 준다.
        self.scroller.set_min_content_height(min(self.content.get_preferred_height()[1], self.limit))
        self.window.resize(440, 1)
        self.place()

    def reveal(self, provider, opening, done=None):
        """행 펼침·접힘. Revealer 가 높이를 바꾸는 동안 매 프레임 창 크기를 맞춘다."""
        self.revealers[provider].set_reveal_child(opening)
        started = GLib.get_monotonic_time()

        def step():
            if not self.window.get_visible():
                return False
            self.fit()
            if GLib.get_monotonic_time() - started < (REVEAL_MS + 40) * 1000:
                return True
            if done:
                done()
            return False

        GLib.timeout_add(16, step)

    def ordered_providers(self):
        providers_list = self.visible_providers()
        if not self.sort_by_usage:
            return sorted(providers_list, key=lambda provider: NAMES[provider])

        def used(provider):
            account = self.selected(provider)
            report = self.reports.get(self.key(account)) if account else None
            top = headline(report) if report and report["status"] == "ok" else None
            return top["used"] if top else -1

        return sorted(providers_list, key=used, reverse=True)

    def separator(self):
        line = Gtk.Box()
        line.get_style_context().add_class("separator")
        return line

    def icon_button(self, name, tooltip, callback):
        button = Gtk.Button.new_from_icon_name(name, Gtk.IconSize.BUTTON)
        button.get_style_context().add_class("flat")
        button.set_tooltip_text(tooltip)
        button.connect("clicked", lambda *_args: callback())
        return button

    def header(self):
        top = Gtk.Box(spacing=4, margin=14)
        top.pack_start(label(t("사용량"), "title"), False, False, 0)
        top.pack_start(label("· " + t("모든 에이전트"), "muted"), False, False, 0)
        refresh = self.icon_button("view-refresh-symbolic", t("새로고침"), lambda: self.refresh(force=True))
        refresh.set_sensitive(not self.loading)
        top.pack_start(refresh, False, False, 0)
        top.pack_start(self.icon_button("emblem-system-symbolic", t("설정"), self.open_settings), False, False, 0)
        sort = Gtk.Button(label=(t("사용량") if self.sort_by_usage else t("이름")) + "  ⇅")
        sort.get_style_context().add_class("flat")
        sort.connect("clicked", lambda *_args: self.toggle("sort_by_usage"))
        top.pack_end(sort, False, False, 0)
        all_open = self.expanded >= set(self.visible_providers())
        top.pack_end(self.icon_button("pan-up-symbolic" if all_open else "pan-down-symbolic", t("모두 접기") if all_open else t("모두 펼치기"),
                                      lambda: self.set_detailed(not all_open)), False, False, 0)
        return top

    def set_detailed(self, detailed):
        self.expanded = set(self.visible_providers()) if detailed else set()
        GLib.idle_add(self.render)

    def toggle(self, name):
        setattr(self, name, not getattr(self, name))
        GLib.idle_add(self.render)

    def provider_section(self, provider):
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        account = self.selected(provider)
        report = self.reports.get(self.key(account)) if account else None
        expanded = provider in self.expanded
        row = Gtk.Box(spacing=10)
        row.pack_start(icon(provider, 22), False, False, 0)
        name = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        name.pack_start(label(NAMES[provider]), False, False, 0)
        if report and report.get("plan"):
            name.pack_start(label(plan_label(report["plan"]), "muted", "tiny"), False, False, 0)
        row.pack_start(name, True, True, 0)
        if report is None:
            row.pack_start(label("···", "muted"), False, False, 0)
        elif report["status"] != "ok":
            row.pack_start(label(status_text(report), "muted"), False, False, 0)
        else:
            top = headline(report)
            reset = countdown(top["reset_at"])
            row.pack_start(label(f"{t('주간')} · {reset}" if weekly(top) else reset, "muted", "small", xalign=1.0), False, False, 0)
            percent = label("", "percent", xalign=1.0)
            percent.set_width_chars(5)
            row.pack_start(Bar(top["used"], width=46, height=5, gray=True, key=(*self.key(account), "row"), text=percent), False, False, 0)
            row.pack_start(percent, False, False, 0)
        row.pack_end(Gtk.Image.new_from_icon_name("pan-down-symbolic" if expanded else "pan-end-symbolic", Gtk.IconSize.MENU), False, False, 0)
        section.pack_start(clickable(row, lambda: self.toggle_provider(provider), *(["selected"] if expanded else [])), False, False, 0)
        section.set_margin_start(6)
        section.set_margin_end(6)
        if expanded and account:
            revealer = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN, transition_duration=REVEAL_MS)
            revealer.add(self.detail(provider, account, report))
            # 방금 누른 행만 접힌 채로 만들어 두고 render 끝에서 펼친다. 나머지는 바로 펼친 채로 둔다.
            revealer.set_reveal_child(provider != self.revealing)
            self.revealers[provider] = revealer
            section.pack_start(revealer, False, False, 0)
        return section

    def toggle_provider(self, provider):
        if provider in self.expanded and provider in self.revealers:
            def collapsed():
                self.expanded.discard(provider)
                self.render()
            self.reveal(provider, False, collapsed)
            return
        self.expanded.add(provider)
        self.revealing = provider
        GLib.idle_add(self.render)

    def detail(self, provider, account, report):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=14, margin_end=14, margin_top=6, margin_bottom=8)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("card")
        card.pack_start(label(account["label"], "title"), False, False, 0)
        if report is None:
            card.pack_start(label(t("불러오는 중…"), "muted"), False, False, 0)
        elif report["status"] != "ok":
            card.pack_start(label(report["error"], "warning"), False, False, 0)
            again = Gtk.Button(label=t("다시 로그인"))
            again.get_style_context().add_class("pill")
            again.set_halign(Gtk.Align.START)
            again.connect("clicked", lambda *_args: self.login(lambda: accounts.relogin(account)))
            card.pack_start(again, False, False, 0)
        else:
            for window in [*report["windows"], *([report["image"]] if report.get("image") else [])]:
                card.pack_start(self.window_meter(window, (*self.key(account), window["label"])), False, False, 0)
            if report.get("image_error"):
                card.pack_start(label(t("이미지 한도: {v0}", v0=report["image_error"]), "muted", "small"), False, False, 0)
            if provider == "codex":
                card.pack_start(self.reset_credits(account, report["reset_credits"]), False, False, 0)
        box.pack_start(card, False, False, 0)
        box.pack_start(self.account_list(provider, account), False, False, 0)
        return box

    def window_meter(self, window, key):
        meter = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        line = Gtk.Box(spacing=6)
        reset = countdown(window["reset_at"])
        line.pack_start(label(window["label"], "percent"), False, False, 0)
        if reset:
            line.pack_start(label("· " + (reset if reset == t("초기화됨") else t("{v0} 후 초기화", v0=reset)), "muted", "small"), False, False, 0)
        percent = label("", "percent")
        line.pack_end(percent, False, False, 0)
        meter.pack_start(line, False, False, 0)
        meter.pack_start(Bar(window["used"], key=key, text=percent), False, False, 0)
        return meter

    def reset_credits(self, account, credits):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        row = Gtk.Box(spacing=8)
        tickets = Gtk.Box(spacing=6)
        tickets.set_tooltip_text(t("속도 제한 재설정 {v0}회 사용 가능", v0=credits["count"]))
        tickets.pack_start(Tickets(credits["count"]), False, False, 0)
        tickets.pack_start(label(f"×{credits['count']}", "title" if credits["count"] else "muted"), False, False, 0)
        opened = self.key(account) in self.ticket_lists
        if credits["credits"]:
            tickets.pack_start(Gtk.Image.new_from_icon_name("pan-up-symbolic" if opened else "pan-down-symbolic", Gtk.IconSize.MENU), False, False, 0)
            text = clickable(tickets, lambda: self.toggle_tickets(account), horizontal=4, vertical=2)
            text.set_halign(Gtk.Align.START)
        else:
            text = tickets
        row.pack_start(text, True, True, 0)
        box.pack_start(row, False, False, 0)
        if opened:
            for index, credit in enumerate(credits["credits"], 1):
                line = Gtk.Box(spacing=8, margin_start=6)
                line.pack_start(label(f"{index}", "muted", "tiny"), False, False, 0)
                line.pack_start(label(expiry_text(credit), "small"), False, False, 0)
                use = Gtk.Button(label=t("사용"))
                use.get_style_context().add_class("pill")
                use.set_valign(Gtk.Align.CENTER)
                use.connect("clicked", lambda *_args, credit=credit: self.consume(account, credit))
                line.pack_end(use, False, False, 0)
                if credit["expires"]:
                    line.pack_end(label(t("{v0} 후 만료됨", v0=countdown(credit["expires"], compact=True)), "muted", "tiny"), False, False, 0)
                box.pack_start(line, False, False, 0)
        return box

    def toggle_tickets(self, account):
        self.ticket_lists ^= {self.key(account)}
        GLib.idle_add(self.render)

    def consume(self, account, credit):
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True, message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
                                   text=t("리셋권 1회를 사용해 Codex 사용량을 초기화할까요?"))
        dialog.format_secondary_text(t("{v0} · 되돌릴 수 없습니다.", v0=f"{account['label']} · {expiry_text(credit)}"))
        dialog.add_button(t("취소"), Gtk.ResponseType.CANCEL)
        dialog.add_button(t("리셋권 사용"), Gtk.ResponseType.ACCEPT).get_style_context().add_class("destructive-action")
        # 엔터·스페이스로 바로 통과되지 않게 기본 선택은 취소다.
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        dialog.get_widget_for_response(Gtk.ResponseType.CANCEL).grab_focus()
        answer = dialog.run()
        dialog.destroy()
        if answer != Gtk.ResponseType.ACCEPT:
            return

        def work():
            try:
                code = providers.consume_reset_credit(account, credit["id"])
            except Exception as error:
                code = str(error)
            GLib.idle_add(self.notify, t("재설정 결과: {v0}", v0=code))
            GLib.idle_add(lambda: self.refresh(force=True) and False)

        threading.Thread(target=work, daemon=True).start()

    def notify(self, text):
        self.error = text
        self.render()
        return False

    def account_list(self, provider, chosen):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        head = Gtk.Box(margin_start=4, margin_end=4)
        head.pack_start(label(t("계정"), "muted", "small"), True, True, 0)
        head.pack_end(label(t("사용량"), "muted", "small"), False, False, 0)
        box.pack_start(head, False, False, 0)
        for account in self.provider_accounts(provider):
            report = self.reports.get(self.key(account))
            row = Gtk.Box(spacing=10)
            mark = Gtk.Image.new_from_icon_name("object-select-symbolic", Gtk.IconSize.MENU)
            mark.set_opacity(1 if account is chosen else 0)
            row.pack_start(mark, False, False, 0)
            row.pack_start(label(account["label"], expand=True), True, True, 0)
            if report and report["status"] == "ok":
                top = headline(report)
                percent = label("", xalign=1.0)
                row.pack_start(Bar(top["used"], width=48, height=5, key=(*self.key(account), "account"), text=percent), False, False, 0)
                row.pack_start(percent, False, False, 0)
            elif report:
                row.pack_start(label(status_text(report), "muted", "small"), False, False, 0)
            box.pack_start(clickable(row, lambda account=account: self.select(provider, account), *(["selected"] if account is chosen else []), horizontal=8, vertical=7), False, False, 0)
        return box

    def select(self, provider, account):
        self.state["selected"][provider] = account["id"]
        accounts.save_state(self.state)
        GLib.idle_add(self.render)

    # 계정 관리

    def login(self, start):
        try:
            session = start()
        except Exception as error:
            self.notify(str(error))
            return
        self.logins.append(session)
        threading.Thread(target=self.watch_login, args=(session,), daemon=True).start()
        self.show_panel()

    def watch_login(self, session):
        session.read(lambda: GLib.idle_add(self.render))  # read 는 로그인 주소를 처음 찾았을 때만 부른다
        GLib.idle_add(self.login_finished, session)

    def login_finished(self, session):
        self.logins.remove(session)
        done, last = session.result()
        self.error = None if done else t("{v0} 로그인 실패: {v1}", v0=NAMES[session.provider], v1=last)
        self.refresh(force=True)
        return False

    def login_block(self, session):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=14, margin_end=14, margin_bottom=8)
        box.get_style_context().add_class("card")
        head = Gtk.Box(spacing=8)
        head.pack_start(icon(session.provider, 18), False, False, 0)
        head.pack_start(label(t("{v0} 로그인 중 · {v1}", v0=NAMES[session.provider], v1=session.label), "percent", expand=True), True, True, 0)
        box.pack_start(head, False, False, 0)
        code_row = Gtk.Box(spacing=6)
        code = Gtk.Entry(placeholder_text=t("인증 코드"))
        code_row.pack_start(code, True, True, 0)
        send = Gtk.Button(label=t("보내기"))
        send.get_style_context().add_class("pill")
        send.connect("clicked", lambda *_args: code.get_text().strip() and session.send_code(code.get_text().strip()))
        code.connect("activate", lambda *_args: send.clicked())
        code_row.pack_start(send, False, False, 0)
        box.pack_start(code_row, False, False, 0)
        actions = Gtk.Box(spacing=6)
        if session.url:
            again = Gtk.Button(label=t("로그인 페이지 다시 열기"))
            again.get_style_context().add_class("pill")
            again.connect("clicked", lambda *_args: Gtk.show_uri_on_window(self.window, session.url, Gdk.CURRENT_TIME))
            actions.pack_start(again, False, False, 0)
        cancel = Gtk.Button(label=t("취소"))
        cancel.get_style_context().add_class("pill")
        cancel.connect("clicked", lambda *_args: session.cancel())
        actions.pack_end(cancel, False, False, 0)
        box.pack_start(actions, False, False, 0)
        return box

    def open_settings(self, tab=None):
        """설정 창. 이미 열려 있으면 그 자리에서 내용만 다시 만들어 창이 움직이지 않는다."""
        self.close_panel()
        self.settings_tab = tab or self.settings_tab
        manager = self.settings_window
        fresh = manager is None
        if fresh:
            manager = self.settings_window = Gtk.Window(title=t("agent-usage 설정"))
            manager.connect("destroy", lambda window: self.settings_window is window and setattr(self, "settings_window", None))
            manager.set_default_size(720, 520)
        elif manager.get_child():
            manager.remove(manager.get_child())
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        for name, title, build in (("general", "⚙  " + t("일반"), self.general_page), ("character", "🐾  " + t("캐릭터"), self.character_page),
                                   ("usage", "📊  " + t("사용량·알림"), self.usage_page), ("agents", "👤  " + t("에이전트와 계정"), self.agents_page)):
            scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
            scroller.add(build(manager))
            stack.add_titled(scroller, name, title)
        sidebar = Gtk.StackSidebar(stack=stack)
        sidebar.set_size_request(170, -1)
        frame = Gtk.Box()
        frame.get_style_context().add_class("manager")
        frame.pack_start(sidebar, False, False, 0)
        frame.pack_start(stack, True, True, 0)
        manager.add(frame)
        frame.show_all()
        # 보이는 자식만 고를 수 있어서 show_all 뒤에 탭을 고른다.
        stack.set_visible_child_name(self.settings_tab)
        stack.connect("notify::visible-child-name", lambda stack, _param: setattr(self, "settings_tab", stack.get_visible_child_name()))
        if fresh:
            # 상세 패널처럼 펼친 동그라미 전체(접혀 있으면 오브) 바깥에 연다. 지정하지 않으면 GNOME 이 빈자리를 골라 좌상단에 놓는다.
            anchor = self.fan.anchor() if self.fan.opened else self.bubble.anchor()
            area = self.workarea_at(*anchor[:2])
            manager.move(*panel_origin(anchor, manager.get_default_size(), (area.x, area.y, area.width, area.height)))
        manager.show_all()

    def settings_page(self, title):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=18, margin_bottom=18, margin_start=22, margin_end=22)
        if title:
            page.pack_start(label(title, "heading"), False, False, 0)
        return page

    def setting_row(self, text, control, hint=None, side_hint=None):
        row = Gtk.Box(spacing=12)
        row.get_style_context().add_class("setting")
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        words.pack_start(label(text), False, False, 0)
        if hint:
            words.pack_start(label(hint, "muted", "tiny"), False, False, 0)
        row.pack_start(words, True, True, 0)
        row.pack_end(control, False, False, 0)
        if side_hint:
            row.pack_end(label(side_hint, "muted", "tiny"), False, False, 0)
        return row

    def switch(self, active, callback):
        switch = Gtk.Switch(active=active, valign=Gtk.Align.CENTER)
        switch.connect("notify::active", lambda switch, _param: callback(switch.get_active()))
        return switch

    def combo(self, name, choices):
        combo = Gtk.ComboBoxText(valign=Gtk.Align.CENTER)
        for value, title in choices:
            combo.append(str(value), title)
        combo.set_active_id(str(self.settings[name]))
        values = {str(value): value for value, _title in choices}
        combo.connect("changed", lambda combo: self.change(name, values[combo.get_active_id()]))
        return combo

    def slider(self, name, low, high, step, text, inverted=False):
        box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
        scale.set_draw_value(False)
        scale.set_inverted(inverted)
        scale.set_size_request(130, -1)
        scale.set_value(self.settings[name])
        value = label(text(self.settings[name]), "muted", "small")

        def moved(scale):
            # 끌기는 단위에 맞춰 멈추지 않아서 step 단위로 반올림해 저장한다.
            number = low + round((scale.get_value() - low) / step) * step
            value.set_text(text(number))
            if number != self.settings[name]:
                self.change(name, number)

        scale.connect("value-changed", moved)
        box.pack_start(scale, False, False, 0)
        box.pack_start(value, False, False, 0)
        return box

    def button(self, text, callback, *classes):
        button = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
        for name in ("pill", *classes):
            button.get_style_context().add_class(name)
        button.connect("clicked", lambda *_args: callback())
        return button

    def general_page(self, _manager):
        page = self.settings_page(t("일반"))
        page.pack_start(self.setting_row(t("언어"), self.combo("language", (("system", t("시스템 설정")), ("ko", "한국어"), ("en", "English")))), False, False, 0)
        page.pack_start(self.setting_row(t("로그인 시 자동 실행"), self.switch(AUTOSTART.exists(), self.set_autostart),
                                         t("컴퓨터를 켜면 위젯이 함께 뜹니다")), False, False, 0)
        page.pack_start(self.setting_row(t("상단바 아이콘"), self.switch(self.settings["indicators"], lambda on: self.change("indicators", on)),
                                         t("상단바에 사용률 숫자를 표시합니다 (리눅스)")), False, False, 0)
        page.pack_start(self.setting_row(t("갱신 주기"), self.combo("refresh_minutes", tuple((minutes, t("{v0}분", v0=minutes)) for minutes in REFRESH_CHOICES))),
                        False, False, 0)
        return page

    def usage_page(self, _manager):
        page = self.settings_page(t("사용량·알림"))
        page.pack_start(self.setting_row(t("표시 방식"), self.combo("display", (("used", t("사용한 양")), ("remaining", t("남은 양"))))), False, False, 0)
        page.pack_start(self.setting_row(t("모든 계정 표시"), self.switch(self.settings["all_accounts"], lambda on: self.change("all_accounts", on)),
                                         t("부채꼴에 에이전트별 모든 계정을 펼칩니다")), False, False, 0)
        page.pack_start(self.setting_row(t("알림"), self.switch(self.settings["alerts"], lambda on: self.change("alerts", on)),
                                         t("한도가 기준선을 넘으면 알려 줍니다")), False, False, 0)
        threshold = self.slider("alert_threshold", 50, 100, 5, lambda value: t("남은 양 {v0}% 이하", v0=100 - value) if SHOW_REMAINING else f"{value}%",
                                inverted=SHOW_REMAINING)
        page.pack_start(self.setting_row(t("기준선"), threshold, t("캐릭터의 '한도 임박' 모습도 이 값을 씁니다")), False, False, 0)
        return page

    def agents_page(self, manager):
        page = self.settings_page(t("에이전트와 계정"))
        for provider in NAMES:
            row = Gtk.Box(spacing=10)
            row.get_style_context().add_class("setting")
            row.pack_start(icon(provider, 20), False, False, 0)
            row.pack_start(label(NAMES[provider]), True, True, 0)
            row.pack_end(self.switch(provider in self.settings["agents"], lambda on, provider=provider: self.show_agent(provider, on)), False, False, 0)
            page.pack_start(row, False, False, 0)
            accounts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=30)
            for account in self.provider_accounts(provider):
                accounts_box.pack_start(self.manager_row(manager, account), False, False, 0)
            add = Gtk.Box(spacing=8)
            name = Gtk.Entry(placeholder_text=t("새 계정 이름(선택)"))
            add.pack_start(name, True, True, 0)
            add.pack_start(self.button(t("계정 추가"), lambda provider=provider, name=name: self.add_account(manager, provider, name.get_text().strip())),
                           False, False, 0)
            accounts_box.pack_start(add, False, False, 0)
            page.pack_start(accounts_box, False, False, 4)
        return page

    def change(self, name, value):
        self.settings[name] = value
        self.state["settings"] = self.settings
        accounts.save_state(self.state)
        if name == "language":
            i18n.set_language(value)
            self.bubble.menu = self.bubble.make_menu()
            for indicator in self.indicators.values():
                self.indicator_menu(indicator)
            GLib.idle_add(lambda: self.open_settings() or False)
        elif name == "refresh_minutes":
            self.schedule()
        elif name == "character":
            self.apply_character()
            GLib.idle_add(lambda: self.settings_window and self.open_settings() or False)
        elif name in ("size", "opacity", "always_on_top"):
            self.bubble.apply_look()
        elif name == "display":
            GLib.idle_add(lambda: self.settings_window and self.open_settings() or False)
        self.apply_display()
        self.apply_indicators()
        if self.fan.opened:
            self.fan.follow()
        self.render()

    def show_agent(self, provider, visible):
        agents = [name for name in NAMES if name in self.settings["agents"] or (visible and name == provider)]
        self.change("agents", [name for name in agents if visible or name != provider])

    def set_autostart(self, enabled):
        if enabled:
            AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
            AUTOSTART.write_text(f"[Desktop Entry]\nType=Application\nName=agent-usage\nExec={ASSET_DIR.parent / 'bin' / 'agent-usage'}\n")
        elif AUTOSTART.exists():
            AUTOSTART.unlink()

    def manager_row(self, manager, account):
        row = Gtk.Box(spacing=8)
        if account["source"] == "own":
            name = Gtk.Entry(text=account["label"])
            row.pack_start(name, True, True, 0)
            save = Gtk.Button(label=t("이름 저장"))
            save.get_style_context().add_class("pill")
            save.connect("clicked", lambda *_args: (accounts.rename_account(self.state, account["id"], name.get_text().strip()), self.refresh()))
            row.pack_start(save, False, False, 0)
        else:
            row.pack_start(label(account["label"] + "  ·  " + t("시스템"), expand=True), True, True, 0)
        again = Gtk.Button(label=t("다시 로그인"))
        again.get_style_context().add_class("pill")
        again.connect("clicked", lambda *_args: self.login(lambda: accounts.relogin(account)))
        row.pack_start(again, False, False, 0)
        if account["source"] == "own":
            remove = Gtk.Button(label=t("삭제"))
            remove.get_style_context().add_class("pill")
            remove.connect("clicked", lambda *_args: self.remove_account(manager, account))
            row.pack_start(remove, False, False, 0)
        return row

    def add_account(self, manager, provider, name):
        manager.destroy()
        self.login(lambda: accounts.add_account(self.state, provider, name))

    def remove_account(self, manager, account):
        dialog = Gtk.MessageDialog(transient_for=manager, modal=True, message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
                                   text=t("이 계정과 로그인 정보를 지울까요?"))
        dialog.format_secondary_text(account["label"])
        answer = dialog.run()
        dialog.destroy()
        if answer == Gtk.ResponseType.OK:
            accounts.remove_account(self.state, account["id"])
            manager.destroy()
            self.refresh()

    # 캐릭터

    def mood(self):
        items = []
        for _provider, account, _badge in self.fan_items():
            report = account and self.reports.get(self.key(account))
            if report:
                top = headline(report) if report["status"] == "ok" else None
                items.append((report["status"], top["used"] if top else None))
        return characters.mood(items, self.loading, self.settings["alert_threshold"])

    def apply_character(self):
        name = self.settings["character"]
        try:
            self.bubble.show_character(None if name == characters.ORB else characters.load(characters.CHARACTERS_DIR / name))
        except (ValueError, ImportError, OSError) as error:
            self.bubble.show_character(None)
            Notify.Notification.new("agent-usage", t("캐릭터를 불러오지 못해 오브로 표시합니다: {v0}", v0=error), None).show()

    def character_page(self, manager):
        page = self.settings_page(None)
        good, broken = characters.installed()
        current = self.settings["character"] if self.settings["character"] in good else characters.ORB
        page.pack_start(self.preview(good.get(current)), False, False, 0)
        head = Gtk.Box(spacing=6)
        head.pack_start(label(t("캐릭터"), "title"), True, True, 0)
        head.pack_end(self.button(t("zip 가져오기"), lambda: self.import_character(manager), "primary"), False, False, 0)
        head.pack_end(self.button(t("폴더 열기"), lambda: self.open_character_folder(manager)), False, False, 0)
        page.pack_start(head, False, False, 4)
        cards = Gtk.FlowBox(min_children_per_line=4, max_children_per_line=4, homogeneous=True, selection_mode=Gtk.SelectionMode.NONE,
                            column_spacing=10, row_spacing=10)
        cards.add(self.character_card(manager, characters.ORB, None, current))
        for name, character in good.items():
            cards.add(self.character_card(manager, name, character, current))
        cards.add(self.drop_card(manager))
        page.pack_start(cards, False, False, 0)
        for name, reason in broken.items():
            page.pack_start(label(t("캐릭터 {v0} 를 쓸 수 없습니다: {v1}", v0=name, v1=reason), "warning", "small"), False, False, 0)
        sliders = Gtk.Box(spacing=8, homogeneous=True)
        sliders.pack_start(self.setting_row(t("크기"), self.slider("size", 48, 200, 4, lambda value: f"{value}pt")), True, True, 0)
        sliders.pack_start(self.setting_row(t("투명도"), self.slider("opacity", 30, 100, 5, lambda value: f"{value}%")), True, True, 0)
        page.pack_start(sliders, False, False, 0)
        page.pack_start(self.setting_row(t("항상 위에 표시"), self.switch(self.settings["always_on_top"], lambda on: self.change("always_on_top", on)),
                                         side_hint=t("끄면 다른 창 뒤로 갈 수 있습니다")), False, False, 0)
        return page

    def kind_badge(self, character):
        text = t("기본") if not character else t("clawd 테마") if character["kind"] == "theme" else "Codex Pet"
        badge = label(text, "badge", xalign=0.5)
        badge.set_halign(Gtk.Align.CENTER)
        return badge

    def preview(self, character):
        """선택한 캐릭터를 움직이는 그림으로 보여 주고, 상태 버튼으로 상태별 모습을 바꿔 본다."""
        box = Gtk.Box(spacing=14)
        box.get_style_context().add_class("preview")
        stage = Gtk.Overlay()
        board = Gtk.DrawingArea()
        board.set_size_request(150, 120)
        stage.add(board)
        if character:
            view = character_view()
            view.set_size_request(120, 120)
            view.set_halign(Gtk.Align.CENTER)
            view.set_valign(Gtk.Align.CENTER)
            stage.add_overlay(view)
            board.connect("draw", lambda _board, context: draw_checker(context, 150, 120))
            show = lambda mood: view.load_html(characters.page(character, mood, 120), character["folder"].as_uri() + "/")
        else:
            def draw(_board, context):
                draw_checker(context, 150, 120)
                context.translate(27, 12)
                context.push_group()
                draw_orb(context, 96, GLib.get_monotonic_time() / 1e6, self.bubble.orb)
                context.pop_group_to_source()
                context.paint()

            board.connect("draw", draw)
            GLib.timeout_add(1000 // ORB_FPS, lambda: board.queue_draw() or board.get_parent() is not None)
            show = lambda _mood: None
        box.pack_start(stage, False, False, 0)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER)
        title = Gtk.Box(spacing=8)
        title.pack_start(label(character["name"] if character else t("오브"), "title"), False, False, 0)
        title.pack_start(self.kind_badge(character), False, False, 0)
        side.pack_start(title, False, False, 0)
        side.pack_start(label(t("상태를 눌러 모습을 미리 봅니다") if character else t("오브는 사용량과 상관없이 같은 모습입니다"), "muted", "tiny"), False, False, 0)
        grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        buttons = {}

        def pick(mood):
            for name, button in buttons.items():
                (button.get_style_context().add_class if name == mood else button.get_style_context().remove_class)("active")
            show(mood)

        moods = (("normal", t("평상시")), ("refreshing", t("새로고침 중")), ("low", t("한도 임박")),
                 ("exhausted", t("한도 소진")), ("login", t("로그인 필요")), ("error", t("오류")))
        for index, (mood, text) in enumerate(moods):
            button = buttons[mood] = Gtk.Button(label=text, sensitive=bool(character))
            button.get_style_context().add_class("state")
            button.connect("clicked", lambda _button, mood=mood: pick(mood))
            grid.attach(button, index % 3, index // 3, 1, 1)
        side.pack_start(grid, False, False, 0)
        box.pack_start(side, True, True, 0)
        pick(self.bubble.mood)
        return box

    def character_card(self, manager, name, character, current):
        card = Gtk.EventBox()
        card.get_style_context().add_class("card")
        if name == current:
            card.get_style_context().add_class("active")
        overlay = Gtk.Overlay()
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, margin=8)
        thumb = Gtk.Box()
        thumb.get_style_context().add_class("thumb")
        thumb.set_size_request(-1, 62)
        thumb.pack_start(self.thumbnail(character, 52), True, True, 0)
        body.pack_start(thumb, False, False, 0)
        body.pack_start(label(character["name"] if character else t("오브"), "card-name", xalign=0.5), False, False, 0)
        body.pack_start(self.kind_badge(character), False, False, 0)
        overlay.add(body)
        if name == current:
            using = label(t("사용 중"), "use")
            using.set_halign(Gtk.Align.START)
            using.set_valign(Gtk.Align.START)
            using.set_margin_start(6)
            using.set_margin_top(6)
            overlay.add_overlay(using)
        if character:
            delete = Gtk.Button(label="🗑", relief=Gtk.ReliefStyle.NONE, halign=Gtk.Align.END, valign=Gtk.Align.START, tooltip_text=t("삭제"))
            delete.get_style_context().add_class("flat")
            delete.connect("clicked", lambda *_args: self.remove_character(manager, name))
            overlay.add_overlay(delete)
        card.add(overlay)
        card.connect("button-release-event", lambda *_args: name != current and self.change("character", name))
        return card

    def thumbnail(self, character, size):
        scale = self.bubble.get_scale_factor()
        try:
            pixbuf = (thumbnail_pixbuf(character, size * scale) if character
                      else GdkPixbuf.Pixbuf.new_from_file_at_size(str(ASSET_DIR / "orb.png"), size * scale, size * scale))
        except GLib.Error as error:
            broken = label("?", "warning", xalign=0.5)
            broken.set_tooltip_text(str(error))
            return broken
        return Gtk.Image.new_from_surface(Gdk.cairo_surface_create_from_pixbuf(pixbuf, scale, None))

    def drop_card(self, manager):
        card = Gtk.EventBox()
        for name in ("card", "drop"):
            card.get_style_context().add_class(name)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER, margin=8)
        body.pack_start(label("+", "plus", xalign=0.5), False, False, 0)
        body.pack_start(label(t("zip 끌어 놓기"), "muted", "small", xalign=0.5), False, False, 0)
        card.add(body)
        card.drag_dest_set(Gtk.DestDefaults.ALL, [Gtk.TargetEntry.new("text/uri-list", 0, 0)], Gdk.DragAction.COPY)
        # 끌어 놓기 처리 중에 대화상자를 띄우면 끌기가 끝나지 않아서 한 박자 뒤에 가져온다.
        card.connect("drag-data-received", lambda _card, _context, _x, _y, data, _info, _time:
                     GLib.idle_add(lambda: self.import_uris(manager, data.get_uris()) or False))
        card.connect("button-release-event", lambda *_args: self.import_character(manager))
        return card

    def open_character_folder(self, manager):
        characters.CHARACTERS_DIR.mkdir(parents=True, exist_ok=True)
        Gtk.show_uri_on_window(manager, characters.CHARACTERS_DIR.as_uri(), Gtk.get_current_event_time())

    def import_character(self, manager):
        dialog = Gtk.FileChooserDialog(title=t("캐릭터 zip 가져오기"), transient_for=manager, action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons(t("취소"), Gtk.ResponseType.CANCEL, t("가져오기"), Gtk.ResponseType.OK)
        zips = Gtk.FileFilter()
        zips.set_name("zip")
        zips.add_pattern("*.zip")
        dialog.add_filter(zips)
        answer, path = dialog.run(), dialog.get_filename()
        dialog.destroy()
        if answer == Gtk.ResponseType.OK and path:
            self.import_paths(manager, [path])

    def import_uris(self, manager, uris):
        paths, errors = [], []
        for uri in uris or ():
            try:
                paths.append(GLib.filename_from_uri(uri)[0])
            except GLib.Error as error:
                errors.append(f"{uri}: {error.message}")
        self.import_paths(manager, paths, errors)

    def import_paths(self, manager, paths, errors=None):
        errors, imported = list(errors or ()), None
        for path in paths:
            try:
                # shortcut: 메인 스레드에서 푼다. 최대 160MB 라 잠깐 멈출 수 있고, 느리다는 말이 나오면 스레드로 옮긴다.
                imported = characters.import_zip(path)
            except (ValueError, OSError) as error:
                errors.append(f"{Path(path).name}: {error}")
        if errors:
            self.show_error(manager, t("캐릭터를 가져오지 못했습니다"), "\n".join(errors))
        if imported:
            self.change("character", imported)

    def remove_character(self, manager, name):
        dialog = Gtk.MessageDialog(transient_for=manager, modal=True, message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
                                   text=t("이 캐릭터를 지울까요?"))
        dialog.format_secondary_text(name)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        answer = dialog.run()
        dialog.destroy()
        if answer != Gtk.ResponseType.OK:
            return
        try:
            characters.remove(name)
        except (ValueError, OSError) as error:
            self.show_error(manager, t("캐릭터를 지우지 못했습니다"), str(error))
            return
        if self.settings["character"] == name:
            self.change("character", characters.ORB)
        else:
            self.open_settings()

    def show_error(self, parent, title, detail):
        dialog = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.OK, text=title)
        dialog.format_secondary_text(detail)
        dialog.run()
        dialog.destroy()

def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = App()
    if "--open" in __import__("sys").argv:
        app.show_panel()
    Gtk.main()
