"""Arabic-first responsive Flet client. No simulated users or fake delivery."""

import asyncio
import base64
import json
import math
import os
import mimetypes
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import flet as ft

from nanochat import __version__, backup, lock, storage, theme, ui, updater
from nanochat.cloud import CloudError, SupabaseAPI
from nanochat.config import Settings, data_directory
from nanochat.countries import country_flag, country_label, country_name, country_options
from nanochat.crypto import Identity, generate_identity
from nanochat.local import LOCAL_DECRYPT_FAILED, LocalStore, database_has_encrypted_data
from nanochat.media import MAX_MEDIA_BYTES, decrypt_media, encrypt_media
from nanochat.push import NanoPush
from nanochat.realtime import RealtimeClient

INTERESTS = ["", "سفر", "تقنية", "رياضة", "موسيقى", "قراءة", "ألعاب", "لغات", "فن", "طبخ"]
STORY_BACKGROUNDS = [
    ["#3B82F6", "#8B5CF6"],
    ["#1D4ED8", "#38BDF8"],
    ["#060B1F", "#3B82F6"],
    ["#6D28D9", "#EC4899"],
    ["#0284C7", "#8B5CF6"],
]
LANGUAGES = ["العربية", "الإنجليزية", "الفرنسية", "التركية", "الإسبانية", "الألمانية"]
ICEBREAKERS = [
    "لو استطعت السفر الآن، إلى أي بلد ستذهب؟",
    "ما الشيء الذي تتمنى أن يعرفه العالم عن بلدك؟",
    "ما آخر شيء جعلك تضحك؟",
    "ما الوجبة التي تنصحني بتجربتها؟",
    "ما أفضل مكان زرته في حياتك؟",
    "ما الكتاب أو الفيلم الذي غيّر نظرتك للحياة؟",
]


def smart_replies(body: str) -> list[str]:
    """Local, privacy-preserving quick reply suggestions."""
    text = str(body or "").strip().lower()
    if "?" in text or "؟" in text:
        return ["نعم", "لا", "سأفكر في الأمر"]
    if any(word in text for word in ("شكر", "thanks", "thank")):
        return ["العفو", "على الرحب", "سعيد بذلك"]
    if any(word in text for word in ("مبروك", "congrat")):
        return ["شكراً لك", "لطف منك", "أقدّر ذلك"]
    return ["شكراً", "رائع", "كيف حالك؟"]
SESSION_FILE = "session.json"
AUDIO_EXTENSIONS = {
    ".m4a": "audio/mp4", ".aac": "audio/aac", ".mp3": "audio/mpeg",
    ".wav": "audio/wav", ".ogg": "audio/ogg", ".opus": "audio/opus",
    ".webm": "audio/webm", ".3gp": "audio/3gpp", ".flac": "audio/flac",
}
MAP_WIDTH = 360
MAP_HEIGHT = 220
DEFAULT_FLY_CITY = "آسيا"
DEFAULT_FLY_DESTINATION = "أوروبا"
ONBOARDING_PAGES = [
    {
        "title": "أهلاً بك في NanoChat",
        "body": "مساحتك الخاصة للكتابة تعمل محلياً دون حساب، ثم تفتح لك عالماً من الأصدقاء حين تسجّل الدخول.",
        "icon": ft.Icons.CHAT_BUBBLE_OUTLINE,
        "accent": theme.PRIMARY,
    },
    {
        "title": "رسائل خاصة فعلاً",
        "body": "الرسائل النصية مشفرة من طرف إلى طرف بمفتاح جهازك؛ الخادم يمرر نصاً مشفراً ولا يقرأ محتواه.",
        "icon": ft.Icons.SHIELD_OUTLINED,
        "accent": theme.BLUE,
    },
    {
        "title": "اكتشف العالم",
        "body": "Nano Fly يرسم رحلتك على الخريطة ويطير بك نحو رفيق يتحدث لغتك واهتماماتك، وNano Ocean يرسل رسائلك مع العبوات.",
        "icon": ft.Icons.PUBLIC,
        "accent": theme.PURPLE,
    },
    {
        "title": "ابدأ الآن",
        "body": "سجّل الدخول برمز البريد أو بكلمة مرور، ثم ابحث بمعرّف Nano ID وابنِ صداقاتك الأولى.",
        "icon": ft.Icons.FLIGHT_TAKEOFF,
        "accent": theme.PRIMARY,
    },
]
FLY_CONTINENTS = [
    {"name": "أفريقيا", "x": 0.53, "y": 0.58},
    {"name": "أوروبا", "x": 0.50, "y": 0.35},
    {"name": "آسيا", "x": 0.69, "y": 0.43},
    {"name": "أمريكا الشمالية", "x": 0.26, "y": 0.36},
    {"name": "أمريكا الجنوبية", "x": 0.33, "y": 0.68},
    {"name": "أوقيانوسيا", "x": 0.84, "y": 0.75},
]
FLY_CITIES = FLY_CONTINENTS
_LEGACY_CONTINENTS = {
    "الرياض": "آسيا", "القاهرة": "أفريقيا", "دبي": "آسيا", "الدار البيضاء": "أفريقيا",
    "لندن": "أوروبا", "نيويورك": "أمريكا الشمالية", "سيدني": "أوقيانوسيا",
    "باريس": "أوروبا", "مونتريال": "أمريكا الشمالية", "إسطنبول": "آسيا",
    "مدريد": "أوروبا", "برلين": "أوروبا",
}

def city_by_name(name: str) -> dict:
    name = _LEGACY_CONTINENTS.get(name, name)
    for city in FLY_CONTINENTS:
        if city["name"] == name:
            return city
    return FLY_CONTINENTS[0]


def route_point(start: dict, end: dict, progress: float) -> tuple[float, float]:
    progress = max(0.0, min(1.0, progress))
    x = start["x"] + (end["x"] - start["x"]) * progress
    y = start["y"] + (end["y"] - start["y"]) * progress
    y -= 0.10 * math.sin(math.pi * progress)
    return x, y


def bottle_position(bottle_id: str, index: int = 0) -> tuple[float, float]:
    seed = sum(ord(char) for char in str(bottle_id)) + index * 17
    x = 0.12 + ((seed * 37) % 76) / 100
    y = 0.30 + ((seed * 53) % 42) / 100
    return x, y


COUNTRY_COORDS = {
    "SA": (24.0, 45.0), "AE": (24.0, 54.0), "EG": (27.0, 30.0), "KW": (29.3, 47.9),
    "QA": (25.3, 51.2), "BH": (26.0, 50.5), "OM": (21.0, 57.0), "YE": (15.5, 48.0),
    "JO": (31.0, 36.0), "LB": (33.9, 35.5), "SY": (35.0, 38.0), "IQ": (33.0, 44.0),
    "PS": (31.9, 35.2), "MA": (31.8, -7.1), "DZ": (28.0, 3.0), "TN": (34.0, 9.5),
    "LY": (27.0, 17.0), "SD": (15.0, 30.0), "MR": (20.0, -12.0), "SO": (5.0, 46.0),
    "TR": (39.0, 35.0), "IR": (32.0, 53.0), "PK": (30.0, 69.0), "IN": (21.0, 78.0),
    "ID": (-2.0, 118.0), "MY": (4.0, 102.0), "CN": (35.0, 105.0), "JP": (36.0, 138.0),
    "KR": (36.5, 127.5), "TH": (15.0, 101.0), "VN": (16.0, 106.0), "SG": (1.35, 103.8),
    "RU": (61.5, 100.0), "UA": (49.0, 31.0), "DE": (51.0, 10.5), "FR": (46.5, 2.5),
    "GB": (54.0, -2.0), "IT": (42.8, 12.5), "ES": (40.0, -3.7), "PT": (39.5, -8.0),
    "NL": (52.2, 5.3), "BE": (50.8, 4.5), "CH": (46.8, 8.2), "AT": (47.5, 14.5),
    "SE": (62.0, 15.0), "NO": (61.0, 9.0), "DK": (56.0, 10.0), "FI": (64.0, 26.0),
    "PL": (52.0, 19.0), "RO": (45.9, 25.0), "GR": (39.0, 22.0), "US": (39.0, -98.0),
    "CA": (56.0, -106.0), "MX": (23.0, -102.0), "BR": (-10.0, -53.0), "AR": (-34.0, -64.0),
    "CL": (-33.0, -71.0), "CO": (4.0, -73.0), "PE": (-10.0, -76.0), "AU": (-25.0, 134.0),
    "NZ": (-41.0, 174.0), "ZA": (-29.0, 25.0), "NG": (9.0, 8.0), "KE": (0.0, 37.0),
    "ET": (9.0, 40.0), "GH": (7.9, -1.0), "TZ": (-6.0, 35.0), "SN": (14.5, -14.5),
}
CONTINENT_COORDS = {
    "أفريقيا": (5.0, 20.0), "أوروبا": (50.0, 15.0), "آسيا": (35.0, 90.0),
    "أمريكا الشمالية": (40.0, -100.0), "أمريكا الجنوبية": (-15.0, -60.0),
    "أوقيانوسيا": (-25.0, 140.0),
}


def leaflet_url(markers: list[dict], route: list[tuple[float, float]] | None = None,
                center: tuple[float, float] | None = None, zoom: int = 2) -> str:
    points = route or [(float(m.get("lat", 20)), float(m.get("lon", 0))) for m in markers]
    if center is None:
        if points:
            center = (sum(p[0] for p in points) / len(points),
                      sum(p[1] for p in points) / len(points))
        else:
            center = (20.0, 0.0)
    marker_js = "\n".join(
        f"L.circleMarker([{float(m.get('lat', 20))},{float(m.get('lon', 0))}],"
        f"{{radius:9,color:'{m.get('color', '#F59E0B')}',fillColor:'{m.get('color', '#F59E0B')}',"
        f"fillOpacity:0.95,weight:2}}).addTo(map).bindPopup({json.dumps(str(m.get('label', '')), ensure_ascii=False)})"
        for m in markers
    )
    route_js = ""
    if route and len(route) > 1:
        coords = ",".join(f"[{lat},{lon}]" for lat, lon in route)
        route_js = f"L.polyline([{coords}],{{color:'#FBBF24',weight:3,dashArray:'8 8'}}).addTo(map);"
    html = f"""<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>
<link rel='stylesheet' href='https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'>
<script src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'></script>
<style>html,body,#m{{margin:0;height:100%;background:#0C4A6E}} .leaflet-control-attribution{{font-size:9px}}</style>
</head><body><div id='m'></div><script>
const map=L.map('m',{{zoomControl:true,attributionControl:true}}).setView([{center[0]},{center[1]}],{zoom});
L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:18,attribution:'© OpenStreetMap'}}).addTo(map);
{marker_js}
{route_js}
</script></body></html>"""
    return "data:text/html;base64," + base64.b64encode(html.encode("utf-8")).decode("ascii")


def bottle_media_descriptor(body: str) -> dict | None:
    try:
        data = json.loads(body)
    except (TypeError, ValueError):
        return None
    if (
        isinstance(data, dict) and data.get("kind") == "bottle_media"
        and data.get("id") and data.get("key") and data.get("path")
    ):
        return data
    return None


def bottle_text(body: str) -> str:
    media = bottle_media_descriptor(body)
    if media:
        caption = str(media.get("text") or "").strip()
        if caption:
            return caption
        return "🎙️ رسالة صوتية" if str(media.get("mime", "")).startswith("audio/") else "🖼️ صورة"
    return str(body or "")


def bottle_time_left(created_at: str) -> str:
    try:
        created = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        left = created.timestamp() + 7 * 86400 - datetime.now(timezone.utc).timestamp()
    except (TypeError, ValueError):
        return ""
    if left <= 0:
        return "انتهت صلاحيتها"
    days = int(left // 86400)
    hours = int((left % 86400) // 3600)
    if days:
        return f"متبقي {days} يوم و{hours} ساعة"
    minutes = max(1, int(left // 60))
    return f"متبقي {hours} ساعة و{minutes} دقيقة" if hours else f"متبقي {minutes} دقيقة"


def capsule_time_left(release_at: str) -> str:
    try:
        release = datetime.fromisoformat(str(release_at).replace("Z", "+00:00"))
        if release.tzinfo is None:
            release = release.replace(tzinfo=timezone.utc)
        left = release.timestamp() - datetime.now(timezone.utc).timestamp()
    except (TypeError, ValueError):
        return ""
    if left <= 0:
        return ""
    hours = max(1, int(left // 3600))
    if hours >= 24:
        return f"تُفتح بعد {hours // 24} يوم"
    return f"تُفتح بعد {hours} ساعة"


class NanoChat:
    def __init__(self, page: ft.Page):
        self.page = page
        self.settings = Settings.from_env()
        self.api = SupabaseAPI(self.settings)
        self.store = LocalStore(data_directory() / "nanochat.db")
        self.identity = Identity(data_directory() / "identity.key")
        self.api.crypto = self.identity
        self.tab = 0
        self.peer: dict | None = None
        self.contacts: list[dict] = []
        self.profile: dict = {}
        self.stories: list[dict] = []
        self.search_results: list[dict] = []
        self.blocked: list[dict] = []
        self.bottle: dict | None = None
        self._bottle_loaded = False
        self.bottle_replies: list[dict] = []
        self._replies_bottle_id = ""
        self.my_bottles_remote: list[dict] = []
        self.trip_history: list[dict] = []
        self.bottle_language = ""
        self.bottle_region = ""
        self.bottle_topic = ""
        self.bottle_delay_hours = 0
        self.bottle_image_path: str = ""
        self.bottle_image_name: str = ""
        self.bottle_recording = False
        self.bottle_recording_path = ""
        self._map_states = {
            "fly": {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0},
            "ocean": {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0},
        }
        self.trip_waiting = False
        self.trip_mode = "session"
        self._trip_had_session = False
        self.trip_language = "العربية"
        self.trip_interest = ""
        self.passport = {"trips": 0, "partners": 0}
        self.icebreaker = ""
        self.confirm_delete = False
        self.onboarding_step = None if self.store.get_setting("onboarding_done") == "1" else 0
        self.key_error = False
        self.login_mode = "otp"
        self.login_recovery = False
        self.login_recovery_verified = False
        self.login_email = ""
        self.login_code_sent = False
        self.fly_departure = DEFAULT_FLY_CITY
        self.fly_destination = DEFAULT_FLY_DESTINATION
        self._load_fly_prefs()
        self.fly_progress = 0.0
        self.ocean_selected: dict | None = None
        self.ocean_phase = 0
        self.is_admin = False
        self.show_admin = False
        self.show_notifications = False
        self.show_search = False
        self.global_search_query = ""
        self._background_since = 0.0
        self.admin_reports: list[dict] = []
        self.admin_usage: dict = {}
        self.media_files: dict[str, Path] = {}
        self.report_mode = False
        self._near_bottom = True
        self.message_list: ft.ListView | None = None
        self.jump_button: ft.Control | None = None
        self.reply_to: dict | None = None
        self.selected_message_id: str | None = None
        self.search_mode = False
        self.search_query = ""
        self.media_downloading: set[str] = set()
        self.playing_media_id: str | None = None
        self.chat_filter = "all"
        self.chat_search = ""
        self.recording = False
        self.recorder = None
        self.recording_path: Path | None = None
        self.recording_started = 0.0
        self.recording_elapsed = 0
        self.recording_label: ft.Text | None = None
        self._recording_token = 0
        self.push = NanoPush(
            on_token=self._on_push_token,
            on_opened=self._on_push_opened,
            on_message=self._on_push_message,
        )
        self.push_token = ""
        self._push_registered_token = ""
        self.update_info = None
        self.update_busy = False
        self.update_status = f"الإصدار الحالي: {__version__}"
        self.update_detail = "اضغط «فحص التحديثات» للتحقق من وجود إصدار أحدث."
        self.update_progress = 0.0
        self.update_downloaded: Path | None = None
        self.update_status_text = None
        self.update_detail_text = None
        self.update_progress_bar = None
        self.update_install_button = None
        self.update_check_button = None
        self.story_composer_open = False
        self.story_bg = 0
        self.story_draft = ""
        self.story_author_id = ""
        self.story_index = 0
        self.story_stats: dict[str, dict] = {}
        self.notification_prefs = {
            "messages_enabled": True, "stories_enabled": True, "story_replies_enabled": True,
            "quiet_hours_enabled": False, "quiet_start": 22, "quiet_end": 8,
            "timezone_offset_minutes": 0,
        }
        self.wide = (getattr(self.page, "width", 0) or 0) >= 900
        self._fly_plane: ft.Control | None = None
        self._wave_controls: list[ft.Control] = []
        self._sync_wakeup = asyncio.Event()
        self.realtime = RealtimeClient(
            self.settings, self.api, self._on_realtime_event, self._on_typing_event
        )
        self.typing_peer_id = ""
        self._typing_token = 0
        self._last_typing_sent = 0.0
        self.api.on_session_changed = self._save_session
        self.draft = ""
        self.busy = False
        self.connected = True
        self.status = ft.Text("", size=12)
        self.content = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO)
        self._splash_overlay: ft.Container | None = None
        self._splash_logo: ft.Image | None = None
        self._splash_active = False
        self.locked = bool(self.store.key_valid and self.store.get_secret("app_lock_hash"))
        self._lock_overlay: ft.Container | None = None
        self._lock_input: ft.TextField | None = None
        self._lock_error_text: ft.Text | None = None
        self.lock_setup_open = False
        self.lock_remove = False
        self.media_gallery_open = False
        self.timer_panel_open = False

    def _load_fly_prefs(self):
        self.fly_departure = self.store.get_setting("fly_departure", DEFAULT_FLY_CITY)
        self.fly_destination = self.store.get_setting("fly_destination", DEFAULT_FLY_DESTINATION)
        names = {item["name"] for item in FLY_CONTINENTS}
        self.fly_departure = _LEGACY_CONTINENTS.get(self.fly_departure, self.fly_departure)
        self.fly_destination = _LEGACY_CONTINENTS.get(self.fly_destination, self.fly_destination)
        if self.fly_departure not in names:
            self.fly_departure = DEFAULT_FLY_CITY
        if self.fly_destination not in names or self.fly_destination == self.fly_departure:
            self.fly_destination = DEFAULT_FLY_DESTINATION

    async def _init_local_state(self):
        folder = data_directory()
        db_path = folder / "nanochat.db"
        id_status, id_value = await self.push.secure_get_checked("identity_private")
        key_status, key_value = await self.push.secure_get_checked("local_key")
        file_identity = ""
        identity_path = folder / "identity.key"
        try:
            file_identity = json.loads(identity_path.read_text(encoding="utf-8"))["private"]
        except (OSError, ValueError, KeyError):
            pass
        file_key = None
        key_path = folder / "nanochat.db.key"
        try:
            raw = base64.b64decode(key_path.read_text(encoding="ascii").strip(), validate=True)
            if len(raw) == 32:
                file_key = raw
        except Exception:
            pass

        candidates: list[tuple[str, bytes]] = []
        if key_status == "ok" and key_value:
            try:
                raw = base64.b64decode(key_value, validate=True)
                if len(raw) == 32:
                    candidates.append(("keystore", raw))
            except Exception:
                pass
        if file_key is not None:
            candidates.append(("file", file_key))

        chosen = None
        for source, candidate in candidates:
            trial = LocalStore(db_path, key_bytes=candidate)
            if trial.key_valid:
                chosen = (source, candidate, trial)
                break
            trial.close()

        has_encrypted = database_has_encrypted_data(db_path)
        if chosen is None:
            if has_encrypted:
                self.key_error = True
                if self.store is not None:
                    self.store.close()
                self.store = LocalStore(db_path, key_bytes=os.urandom(32))
                if file_identity:
                    self.identity = Identity(identity_path, private_key=file_identity)
                else:
                    self.identity = Identity(identity_path)
                self.api.crypto = self.identity
                self.onboarding_step = None if self.store.get_setting("onboarding_done") == "1" else 0
                self._load_fly_prefs()
                return
            key = os.urandom(32)
            chosen = ("new", key, LocalStore(db_path, key_bytes=key))

        source, key, trial = chosen
        if self.store is not None:
            self.store.close()
        self.store = trial
        self.key_error = False
        identity_source = "keystore"
        if id_status == "ok" and id_value:
            identity_private = id_value
        elif file_identity:
            identity_source = "file"
            identity_private = file_identity
        else:
            identity_source = "new"
            identity_private, _ = generate_identity()
        self.identity = Identity(identity_path, private_key=identity_private)
        self.api.crypto = self.identity

        key_b64 = base64.b64encode(self.store.raw_key).decode("ascii")
        for name, value, status, value_ok, file_name in (
            ("local_key", key_b64, key_status, source == "keystore", "nanochat.db.key"),
            ("identity_private", self.identity.private_key, id_status, identity_source == "keystore", "identity.key"),
        ):
            if status == "error":
                continue
            try:
                if not value_ok:
                    await self.push.secure_put(name, value)
                check_status, check_value = await self.push.secure_get_checked(name)
                if check_status == "ok" and check_value == value:
                    (folder / file_name).unlink(missing_ok=True)
            except Exception:
                pass

        self.onboarding_step = None if self.store.get_setting("onboarding_done") == "1" else 0
        self.locked = bool(self.store.key_valid and self.store.get_secret("app_lock_hash"))
        self._load_fly_prefs()

    async def _secure_startup(self):
        started = time.monotonic()
        try:
            await self._init_local_state()
            self.render()
            try:
                await asyncio.wait_for(self.restore_session(), timeout=8)
            except asyncio.TimeoutError:
                if hasattr(self.page, "run_task"):
                    self.page.run_task(self.restore_session)
            except Exception:
                pass
            remaining = 0.9 - (time.monotonic() - started)
            if remaining > 0:
                await asyncio.sleep(remaining)
        finally:
            await self._hide_splash()
            if self.locked:
                self._show_lock()
        self.page.run_task(self.sync_loop)
        self.page.run_task(self.ocean_loop)
        self.page.run_task(self.realtime.run)

    def _show_splash(self):
        if not hasattr(self.page, "overlay"):
            return
        self._splash_logo = ft.Image(
            src="splash_logo.png", width=300, height=300, fit=ft.ImageFit.CONTAIN,
            scale=0.96, animate_scale=ft.Animation(900, ft.AnimationCurve.EASE_IN_OUT),
        )
        self._splash_overlay = ft.Container(
            content=ft.Stack([
                ft.Container(
                    self._splash_logo, alignment=ft.alignment.center,
                    left=0, top=0, right=0, bottom=0,
                ),
                ft.Container(
                    ft.Column([
                        ft.Text("NanoChat", size=32, weight=ft.FontWeight.BOLD, color="white"),
                        ft.Text("العالم أقرب مما تتخيل", size=14, color="#CBD5E1"),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=2),
                    left=0, right=0, bottom=42,
                ),
            ], expand=True),
            alignment=ft.alignment.center,
            gradient=ft.LinearGradient(colors=[theme.DARK, theme.NAVY, theme.DARK]),
            left=0, top=0, right=0, bottom=0,
        )
        self._splash_active = True
        self.page.overlay.append(self._splash_overlay)
        self.page.update()
        if hasattr(self.page, "run_task"):
            self.page.run_task(self._splash_pulse)

    async def _splash_pulse(self):
        grown = False
        while self._splash_active and self._splash_logo is not None:
            grown = not grown
            self._splash_logo.scale = 1.05 if grown else 0.96
            try:
                self.page.update()
            except Exception:
                return
            await asyncio.sleep(0.95)

    async def _hide_splash(self):
        self._splash_active = False
        overlay = self._splash_overlay
        if overlay is None:
            return
        self._splash_overlay = None
        if hasattr(self.page, "overlay"):
            try:
                self.page.overlay.remove(overlay)
                self.page.update()
            except Exception:
                pass

    def _show_lock(self):
        if not hasattr(self.page, "overlay") or self._lock_overlay is not None:
            return
        self._lock_input = ft.TextField(
            label="رمز القفل", password=True, keyboard_type=ft.KeyboardType.NUMBER,
            max_length=8, width=240, text_align=ft.TextAlign.CENTER,
            border_radius=18, filled=True, autofocus=True, on_submit=self._unlock,
        )
        self._lock_error_text = ft.Text("", size=12, color="#FCA5A5")
        overlay = ft.Container(
            ft.Column([
                ft.Container(
                    ft.Image(src="logo_mark.png", width=96, height=72, fit=ft.ImageFit.CONTAIN),
                    padding=12, border_radius=24,
                    bgcolor=ft.Colors.with_opacity(0.14, "white"),
                ),
                ft.Text("التطبيق مقفل", size=24, weight=ft.FontWeight.BOLD, color="white"),
                ft.Text("أدخل رمز القفل لمتابعة محادثاتك", size=12, color="#CBD5E1"),
                self._lock_input,
                self._lock_error_text,
                ft.FilledButton(
                    "فتح التطبيق", icon=ft.Icons.LOCK_OPEN_OUTLINED,
                    on_click=self._unlock, width=200,
                ),
                *([
                    ft.FilledTonalButton(
                        "فتح بالبصمة", icon=ft.Icons.FINGERPRINT,
                        on_click=self._biometric_unlock, width=200,
                    ),
                ] if self.store.get_setting("app_lock_biometric") == "1" else []),
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=12),
            alignment=ft.alignment.center,
            gradient=ft.LinearGradient(colors=[theme.DARK, theme.NAVY, theme.DARK]),
            left=0, top=0, right=0, bottom=0,
        )
        self._lock_overlay = overlay
        self.page.overlay.append(overlay)
        self.page.update()

    def _unlock(self, _=None):
        stored = self.store.get_secret("app_lock_hash")
        pin = (self._lock_input.value or "").strip() if self._lock_input is not None else ""
        if stored and not lock.verify_pin(pin, stored):
            if self._lock_error_text is not None:
                self._lock_error_text.value = "رمز القفل غير صحيح، حاول مرة أخرى"
            if self._lock_input is not None:
                self._lock_input.value = ""
            self.page.update()
            return
        self._finish_unlock()

    def _finish_unlock(self):
        self.locked = False
        overlay = self._lock_overlay
        self._lock_overlay = None
        if overlay is not None and hasattr(self.page, "overlay"):
            try:
                self.page.overlay.remove(overlay)
                self.page.update()
            except Exception:
                pass
        self.notice("مرحباً بعودتك إلى NanoChat")

    async def _biometric_unlock(self, _=None):
        try:
            available = await self.push.biometric_available()
            if not available:
                if self._lock_error_text is not None:
                    self._lock_error_text.value = "البصمة غير متاحة على هذا الجهاز؛ استخدم رمز القفل"
                    self.page.update()
                return
            result = await self.push.biometric_authenticate()
            if result == "ok":
                self._finish_unlock()
                return
            if self._lock_error_text is not None:
                self._lock_error_text.value = (
                    "البصمة غير متاحة؛ استخدم رمز القفل" if result == "unavailable"
                    else "لم يكتمل التحقق بالبصمة"
                )
                self.page.update()
        except Exception:
            if self._lock_error_text is not None:
                self._lock_error_text.value = "تعذر تشغيل البصمة؛ استخدم رمز القفل"
                self.page.update()

    def _set_auto_lock(self, value: bool):
        self.store.set_setting("app_lock_auto", "1" if value else "0")

    async def _toggle_biometric(self, _=None):
        if self.store.get_setting("app_lock_biometric") == "1":
            self.store.delete_setting("app_lock_biometric")
            self.notice("عُطّل فتح التطبيق بالبصمة")
            self.render()
            return
        try:
            available = await self.push.biometric_available()
        except Exception:
            available = False
        if not available:
            self.notice("البصمة غير متاحة على هذا الجهاز")
            return
        self.store.set_setting("app_lock_biometric", "1")
        self.notice("فُعّل فتح التطبيق بالبصمة")
        self.render()

    def _lock_now(self, _=None):
        if not self.store.get_secret("app_lock_hash"):
            return
        self.locked = True
        self._show_lock()

    def start(self):
        p = self.page
        p.title = "NanoChat | نانو شات"
        p.rtl = True
        p.padding = 0
        p.theme = ft.Theme(color_scheme_seed=theme.PRIMARY, use_material3=True)
        p.dark_theme = ft.Theme(color_scheme_seed=theme.PRIMARY, use_material3=True)
        p.theme_mode = ft.ThemeMode.DARK
        p.on_disconnect = self.disconnected
        p.on_connect = self.reconnected
        p.on_resized = self.on_resized
        p.on_app_lifecycle_state_change = self.on_lifecycle
        self.nav = ft.NavigationBar(
            selected_index=0,
            on_change=self.navigate,
            bgcolor=ft.Colors.SURFACE,
            indicator_color=ft.Colors.with_opacity(0.16, theme.PRIMARY),
            elevation=0,
            height=68,
            destinations=[
                ft.NavigationBarDestination(
                    icon=ft.Icons.CHAT_BUBBLE_OUTLINE, selected_icon=ft.Icons.CHAT_BUBBLE,
                    label="المحادثات",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.AUTO_AWESOME_OUTLINED, selected_icon=ft.Icons.AUTO_AWESOME,
                    label="الحالات",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.FLIGHT_TAKEOFF_OUTLINED, selected_icon=ft.Icons.FLIGHT_TAKEOFF,
                    label="Fly",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.WAVES_OUTLINED, selected_icon=ft.Icons.WAVES,
                    label="Ocean",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.PERSON_OUTLINE, selected_icon=ft.Icons.PERSON,
                    label="حسابي",
                ),
            ],
        )
        self.unread_badge = ft.Container(
            ft.Text("", color="white", size=12, weight=ft.FontWeight.BOLD),
            bgcolor="#DC2626", border_radius=14,
            padding=ft.padding.symmetric(horizontal=9, vertical=4),
            visible=False,
        )
        header = ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Container(
                        ft.Image(src="logo_mark.png", width=50, height=38, fit=ft.ImageFit.CONTAIN),
                        padding=6, border_radius=16,
                        bgcolor=ft.Colors.with_opacity(0.14, "white"),
                    ),
                    ft.Column([
                        ft.Text("NanoChat", size=24, weight=ft.FontWeight.BOLD, color="white"),
                        ft.Text("العالم أقرب مما تتخيل", color="#DDE7FF", size=11),
                    ], expand=True, spacing=0),
                    ft.IconButton(ft.Icons.SEARCH, icon_color="white",
                                  tooltip="البحث الشامل", on_click=self.open_global_search),
                    ft.IconButton(ft.Icons.ADD_CIRCLE_OUTLINE, icon_color="white",
                                  tooltip="إجراء سريع", on_click=self.open_quick_actions),
                    ft.IconButton(ft.Icons.NOTIFICATIONS_OUTLINED, icon_color="white",
                                  tooltip="الإشعارات", on_click=self.open_notifications),
                    self.unread_badge,
                    ft.IconButton(ft.Icons.DARK_MODE_OUTLINED, icon_color="white", on_click=self.toggle_theme),
                ], spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([
                    ui.status_chip("مشفّر E2EE", "#86EFAC", ft.Icons.LOCK_OUTLINE),
                    ui.status_chip("محلي أولاً", "#BAE6FD", ft.Icons.OFFLINE_BOLT_OUTLINED),
                    ui.status_chip("Nano Fly + Ocean", "#DDD6FE", ft.Icons.PUBLIC),
                ], spacing=8, scroll=ft.ScrollMode.AUTO),
            ], spacing=8),
            gradient=ft.LinearGradient(
                colors=[theme.NAVY, theme.PRIMARY, theme.PURPLE],
                begin=ft.alignment.top_right, end=ft.alignment.bottom_left,
            ),
            padding=ft.padding.only(left=18, right=14, top=14, bottom=16),
            border_radius=ft.border_radius.only(bottom_left=28, bottom_right=28),
            shadow=ft.BoxShadow(blur_radius=24, color="#22000000", offset=ft.Offset(0, 6)),
        )
        if hasattr(p, "overlay"):
            p.overlay.append(self.push)
            p.update()
        self.header = header
        self.content_container = ft.Container(self.content, padding=16, expand=True)
        p.add(ft.SafeArea(ft.Column([
            header,
            ft.Container(self.status, padding=ft.padding.symmetric(horizontal=20, vertical=6)),
            self.content_container, self.nav,
        ], spacing=0, expand=True), expand=True))
        self._show_splash()
        self.render()
        if hasattr(p, "run_task"):
            p.run_task(self._secure_startup)

    def disconnected(self, _):
        self.connected = False

    def reconnected(self, _):
        self.connected = True
        self._sync_wakeup.set()

    def on_lifecycle(self, event):
        state = getattr(event, "state", None)
        if state in (ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.HIDE):
            self._background_since = time.time()
            return
        if state != ft.AppLifecycleState.RESUME:
            return
        since = self._background_since
        self._background_since = 0.0
        if since <= 0 or time.time() - since < 30:
            return
        if self.store.get_setting("app_lock_auto", "1") != "1":
            return
        if not self.store.get_secret("app_lock_hash"):
            return
        self.locked = True
        self._show_lock()

    def on_resized(self, event):
        width = getattr(event, "width", None)
        if width is None:
            width = getattr(self.page, "width", 0) or 0
        wide = width >= 900
        if wide != self.wide:
            self.wide = wide
            self.render()

    def notice(self, text: str):
        self.status.value = text
        self.page.update()

    def _refresh_unread_badge(self):
        if not hasattr(self, "unread_badge"):
            return
        account = self.api.user_id
        count = self.store.total_unread(account) if account else 0
        self.unread_badge.visible = count > 0
        self.unread_badge.content.value = "99+" if count > 99 else str(count)

    def _on_realtime_event(self, payload: dict):
        self._sync_wakeup.set()

    async def _sync_mute(self, peer_id: str, muted: bool):
        if not self.api.user_id:
            return
        try:
            await self.api.rpc("set_conversation_muted", peer_id=peer_id, muted=muted)
        except CloudError:
            pass

    def _on_push_token(self, token: str):
        self.push_token = token
        if self.api.user_id and hasattr(self.page, "run_task"):
            self.page.run_task(self._register_push_token, token)

    def _on_push_message(self, payload: dict):
        kind = str(payload.get("kind") or "message")
        titles = {
            "bottle_pick": "التقط أحدهم عبوتك",
            "bottle_reply": "رد جديد على عبوة",
            "trip_match": "وجدنا لك رفيق رحلة",
            "story_reply": "رد على حالتك",
            "contact": "طلب تواصل جديد",
        }
        account = self.api.user_id
        if account:
            try:
                self.store.add_notification(account, kind, titles.get(kind, "إشعار جديد"), "افتح NanoChat لعرض التفاصيل")
            except Exception:
                pass
        self._sync_wakeup.set()

    async def _open_trip_push(self, peer_id: str):
        try:
            await self.refresh_data()
        except CloudError:
            pass
        contact = next((c for c in self.contacts if c["id"] == peer_id), None)
        if contact:
            self._open_conversation(contact)
        else:
            self.tab = 0
            if hasattr(self, "nav"):
                self.nav.selected_index = 0
            self.render()

    def _on_push_opened(self, payload: dict):
        peer_id = str(payload.get("peer_id") or payload.get("actor_id") or "")
        kind = str(payload.get("kind") or "")
        if kind == "trip_match" and peer_id and hasattr(self.page, "run_task"):
            self.page.run_task(self._open_trip_push, peer_id)
            return
        if kind in ("bottle_pick", "bottle_reply"):
            self.tab = 3
            if hasattr(self, "nav"):
                self.nav.selected_index = 3
            self.render()
            return
        if not peer_id:
            return
        contact = next((c for c in self.contacts if c["id"] == peer_id), None)
        if contact:
            self._open_conversation(contact)
        else:
            self.notice("وصل إشعار لمحادثة غير محمّلة")

    async def _register_push_token(self, token: str):
        if not self.api.user_id or not token or token == self._push_registered_token:
            return
        try:
            await self.api.rpc("register_device_token", new_token=token, new_platform="android")
            self._push_registered_token = token
        except CloudError:
            pass

    def _on_typing_event(self, payload: dict):
        peer_id = str(payload.get("from") or "")
        if not peer_id:
            return
        self.typing_peer_id = peer_id
        self._typing_token += 1
        token = self._typing_token
        if self.peer and self.peer.get("id") == peer_id:
            self.render()
        if hasattr(self.page, "run_task"):
            self.page.run_task(self._expire_typing, peer_id, token)

    async def _expire_typing(self, peer_id: str, token: int):
        await asyncio.sleep(4)
        if token == self._typing_token and self.typing_peer_id == peer_id:
            self.typing_peer_id = ""
            if self.peer and self.peer.get("id") == peer_id:
                self.render()

    async def _send_typing(self, peer_id: str):
        if not self.api.user_id:
            return
        try:
            await self.api.rpc("send_typing", peer_id=peer_id)
        except CloudError:
            pass

    def _notify_new_messages(self, count: int):
        account = self.api.user_id
        if account:
            try:
                self.store.add_notification(account, "message", "رسالة جديدة", f"وصلت {count} رسالة جديدة")
            except Exception:
                pass
        text = f"📩 وصلت {count} رسالة جديدة"
        if hasattr(self.page, "open"):
            self.page.open(ft.SnackBar(ft.Text(text), duration=3500))
        self.notice(text)

    def _session_path(self):
        return data_directory() / SESSION_FILE

    @staticmethod
    def _session_payload(token: str) -> str:
        return json.dumps({"refresh_token": token, "updated_at": time.time()})

    @staticmethod
    def _parse_session_value(value) -> tuple[str, float]:
        if not isinstance(value, str) or not value:
            return "", 0.0
        try:
            data = json.loads(value)
            if isinstance(data, dict):
                token = data.get("refresh_token") or ""
                return (str(token), float(data.get("updated_at") or 0)) if token else ("", 0.0)
        except (TypeError, ValueError):
            pass
        return value, 0.0

    def _save_session(self, session: dict):
        token = session.get("refresh_token")
        if not token:
            return
        payload = self._session_payload(token)
        try:
            path = self._session_path()
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temp = path.with_suffix(".tmp")
            temp.write_text(payload, encoding="utf-8")
            temp.chmod(0o600)
            temp.replace(path)
        except OSError:
            pass
        try:
            self.store.set_secret(SESSION_FILE, payload)
        except Exception:
            pass
        storage = getattr(self.page, "client_storage", None)
        if storage is not None:
            try:
                storage.set(SESSION_FILE, payload)
            except Exception:
                pass

    def _load_refresh_tokens(self) -> list[str]:
        candidates: list[tuple[float, str]] = []
        storage = getattr(self.page, "client_storage", None)
        if storage is not None:
            try:
                token, updated = self._parse_session_value(storage.get(SESSION_FILE))
                if token:
                    candidates.append((updated, token))
            except Exception:
                pass
        try:
            token, updated = self._parse_session_value(self.store.get_secret(SESSION_FILE))
            if token:
                candidates.append((updated, token))
        except Exception:
            pass
        try:
            token, updated = self._parse_session_value(
                self._session_path().read_text(encoding="utf-8")
            )
            if token:
                candidates.append((updated, token))
        except (OSError, ValueError):
            pass
        if not candidates:
            return []
        newest = max(candidates, key=lambda item: item[0])
        if newest[0] > 0:
            return [newest[1]]
        return [candidates[0][1]]

    def _load_refresh_token(self) -> str:
        tokens = self._load_refresh_tokens()
        return tokens[0] if tokens else ""

    def _forget_session(self):
        try:
            self._session_path().unlink()
        except OSError:
            pass
        try:
            self.store.delete_setting(SESSION_FILE)
        except Exception:
            pass
        storage = getattr(self.page, "client_storage", None)
        if storage is not None:
            try:
                storage.remove(SESSION_FILE)
            except Exception:
                pass

    async def restore_session(self):
        if not self.settings.configured:
            return
        tokens = self._load_refresh_tokens()
        if not tokens:
            return
        restored = False
        auth_failed = False
        for token in tokens:
            try:
                await self.api.restore_session(token)
                restored = True
                break
            except CloudError as exc:
                if exc.auth_invalid:
                    auth_failed = True
                    continue
                return
        if not restored:
            if auth_failed:
                self._forget_session()
            return
        self.render()
        try:
            await self.refresh_data()
            self.notice("مرحباً بعودتك إلى NanoChat")
        except CloudError:
            self.notice("استُعيدت جلستك، لكن تعذر تحديث البيانات الآن؛ سنعيد المحاولة لاحقاً")

    def toggle_theme(self, _):
        self.page.theme_mode = (
            ft.ThemeMode.LIGHT if self.page.theme_mode == ft.ThemeMode.DARK else ft.ThemeMode.DARK
        )
        self.page.update()

    def navigate(self, event):
        self.tab = int(event.control.selected_index)
        self.show_search = False
        self.show_notifications = False
        self.peer = None
        self.draft = ""
        self.report_mode = False
        self._near_bottom = True
        self.reply_to = None
        self.selected_message_id = None
        self.search_mode = False
        self.search_query = ""
        self.render()

    @staticmethod
    def card(title, subtitle, icon=ft.Icons.INFO_OUTLINE, controls=None):
        return ui.card(title, subtitle, icon, controls)

    @staticmethod
    def _short_time(value: str) -> str:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
        except (TypeError, ValueError):
            return ""

    @staticmethod
    def _avatar(name: str) -> ft.Container:
        letter = (name or "؟").strip()[:1] or "؟"
        return ft.Container(
            ft.Text(letter, color="white", weight=ft.FontWeight.BOLD, size=18),
            width=42, height=42, alignment=ft.alignment.center,
            gradient=ft.LinearGradient(colors=[theme.PRIMARY, theme.PURPLE]),
            border_radius=21,
        )

    def render(self):
        self.content.controls.clear()
        self.content.scroll = ft.ScrollMode.AUTO
        self.content.spacing = 10
        self.message_list = None
        self.jump_button = None
        if hasattr(self, "content_container"):
            self.content_container.padding = 16
        if self.onboarding_step is not None:
            self._onboarding_view()
        elif self.show_search:
            self._search_view()
        elif self.show_notifications:
            self._notifications_view()
        elif self.tab == 0:
            self.chat_view()
        elif self.tab == 1:
            self.story_view()
        elif self.tab == 2:
            self.fly_view()
        elif self.tab == 3:
            self.ocean_view()
        else:
            self.account_view()
        if self.onboarding_step is not None or self.tab != 3:
            self._wave_controls = []
        if self.onboarding_step is not None or self.tab != 2:
            self._fly_plane = None
        if hasattr(self, "nav"):
            self.nav.visible = self.onboarding_step is None
        if hasattr(self, "header"):
            self.header.visible = self.onboarding_step is None
        self._refresh_unread_badge()
        self.page.update()

    def open_quick_actions(self, _=None):
        if not hasattr(self.page, "overlay"):
            return
        holder = {}

        def close_sheet():
            sheet = holder.get("sheet")
            if sheet is None:
                return
            try:
                if hasattr(self.page, "close"):
                    self.page.close(sheet)
                else:
                    sheet.open = False
                    self.page.update()
            except Exception:
                pass

        def go(tab, extra=None):
            def handler(_):
                self.tab = tab
                if hasattr(self, "nav"):
                    self.nav.selected_index = tab
                if extra is not None:
                    extra()
                self.render()
            return handler

        def compose_story():
            self.story_author_id = ""
            self.story_composer_open = True

        actions = [
            (ft.Icons.CHAT_BUBBLE_OUTLINE, "محادثة جديدة", "ابحث عن صديق أو ابدأ دردشة", go(0), theme.PRIMARY),
            (ft.Icons.AUTO_AWESOME, "حالة جديدة", "شارك لحظة تنتهي بعد 24 ساعة", go(1, compose_story), theme.PURPLE),
            (ft.Icons.FLIGHT_TAKEOFF, "رحلة Nano Fly", "اختر وجهة وابحث عن رفيق", go(2), theme.BLUE),
            (ft.Icons.WAVES, "عبوة Nano Ocean", "ارمِ رسالة أو التقط عبوة", go(3), "#0EA5E9"),
        ]
        sheet = ui.quick_action_sheet(actions, on_close=close_sheet)
        holder["sheet"] = sheet
        if hasattr(self.page, "open"):
            self.page.open(sheet)
        else:
            self.page.overlay.append(sheet)
            self.page.update()

    def open_global_search(self, _=None):
        self.show_search = True
        self.show_notifications = False
        self.render()

    def open_notifications(self, _):
        self.show_search = False
        self.show_notifications = True
        account = self.api.user_id
        if account:
            self.store.mark_notifications_read(account)
        self.render()

    def _notifications_view(self):
        def back(_):
            self.show_notifications = False
            self.render()

        def clear(_):
            account = self.api.user_id
            if account:
                self.store.clear_notifications(account)
            self.render()

        self.content.controls.append(ui.page_header(
            "الإشعارات", "آخر التحديثات والتفاعلات",
            actions=[
                ft.TextButton("حذف الكل", icon=ft.Icons.DELETE_SWEEP_OUTLINED, on_click=clear),
                ft.IconButton(ft.Icons.ARROW_BACK, on_click=back, tooltip="العودة"),
            ],
        ))
        account = self.api.user_id
        items = self.store.notifications(account) if account else []
        if not items:
            self.content.controls.append(ui.empty_state(
                ft.Icons.NOTIFICATIONS_NONE, "لا توجد إشعارات بعد",
                "ستظهر هنا الرسائل الجديدة وطلبات التواصل وتفاعلات الحالات والعبوات.",
            ))
            return
        for item in items:
            self.content.controls.append(self.card(
                item["title"], item["body"], ft.Icons.NOTIFICATIONS_OUTLINED,
                [ft.Text(item["created_at"][:16], size=10)],
            ))

    def _search_view(self):
        def back(_):
            self.show_search = False
            self.render()

        field = ft.TextField(
            value=self.global_search_query,
            hint_text="ابحث في المحادثات والرسائل والملاحظات والعبوات والحالات",
            prefix_icon=ft.Icons.SEARCH, expand=True, dense=True, filled=True,
            fill_color=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            border=ft.InputBorder.NONE, border_radius=22,
            content_padding=ft.padding.symmetric(horizontal=14, vertical=10),
        )

        def apply(_):
            self.global_search_query = field.value or ""
            self.render()

        def clear(_):
            self.global_search_query = ""
            self.render()

        self.content.controls.append(ui.page_header(
            "البحث الشامل", "كل بياناتك المحلية في مكان واحد",
            actions=[ft.TextButton("إغلاق", icon=ft.Icons.CLOSE, on_click=back)],
        ))
        self.content.controls.append(ft.Container(
            ft.Row([
                field,
                ft.IconButton(ft.Icons.SEARCH, on_click=apply, tooltip="بحث"),
                *([ft.IconButton(ft.Icons.CLOSE, on_click=clear, tooltip="مسح")] if self.global_search_query else []),
            ], spacing=4),
            padding=ft.padding.only(left=12, right=12, bottom=6),
            bgcolor=ft.Colors.SURFACE,
        ))
        query = self.global_search_query.strip()
        if not query:
            self.content.controls.append(ui.empty_state(
                ft.Icons.TRAVEL_EXPLORE_OUTLINED, "ابحث في كل مكان",
                "اكتب كلمة للبحث في محادثاتك ورسائلك وملاحظاتك وعبواتك وحالاتك دون مغادرة جهازك.",
            ))
            return
        lowered = query.lower()
        results: list[ft.Control] = []
        account = self.api.user_id
        contacts_by_id = {contact["id"]: contact for contact in self.contacts}

        for contact in self.contacts[:60]:
            haystack = " ".join([
                str(contact.get("display_name") or ""), str(contact.get("username") or ""),
                str(contact.get("nano_id") or ""),
            ]).lower()
            if lowered in haystack:
                results.append(self.card(
                    contact.get("display_name") or "مستخدم",
                    f"شخص • Nano ID: {contact.get('nano_id', '')}",
                    ft.Icons.PERSON_SEARCH_OUTLINED,
                    [ft.TextButton(
                        "فتح المحادثة",
                        on_click=lambda _, person=contact: self._open_conversation(person),
                    )],
                ))
        if account:
            for message in self.store.search_messages(account, query, limit=12):
                person = contacts_by_id.get(message["peer"])
                preview = self._message_preview(message["body"]).replace("\n", " ")
                if len(preview) > 90:
                    preview = preview[:89] + "…"
                results.append(self.card(
                    person.get("display_name") if person else "رسالة",
                    preview,
                    ft.Icons.CHAT_BUBBLE_OUTLINE,
                    [ft.TextButton(
                        "فتح المحادثة",
                        on_click=lambda _, item=person: self._open_conversation(item) if item else None,
                    )],
                ))
            for bottle in self.store.bottles(account):
                body = bottle_text(bottle.get("body", ""))
                if lowered not in body.lower():
                    continue
                if len(body) > 90:
                    body = body[:89] + "…"

                def open_bottle(_, item=bottle):
                    self.show_search = False
                    self.tab = 3
                    if hasattr(self, "nav"):
                        self.nav.selected_index = 3
                    self.ocean_selected = item
                    self.render()

                results.append(self.card(
                    "عبوة", body, ft.Icons.WAVES,
                    [ft.TextButton("عرض في Ocean", on_click=open_bottle)],
                ))
        for note in self.store.notes():
            body = str(note.get("body") or "")
            if lowered not in body.lower():
                continue
            preview = body.replace("\n", " ")
            if len(preview) > 90:
                preview = preview[:89] + "…"
            results.append(self.card(
                "ملاحظة محفوظة", preview, ft.Icons.BOOKMARK_OUTLINE,
                [ft.TextButton(
                    "فتح الملاحظات",
                    on_click=lambda _: (setattr(self, "show_search", False), self.show_notes(None)),
                )],
            ))
        for story in self.stories:
            text, _ = self._story_parsed(story)
            if lowered not in text.lower():
                continue
            author_id = str(story.get("author_id") or "")
            results.append(self.card(
                str(story.get("display_name") or "حالة"), text[:140], ft.Icons.AUTO_AWESOME,
                [ft.TextButton(
                    "عرض الحالة",
                    on_click=lambda _, author=author_id: (
                        setattr(self, "show_search", False), self._open_story_viewer(author)
                    ),
                )],
            ))
            if len(results) >= 50:
                break
        if not results:
            self.content.controls.append(ui.empty_state(
                ft.Icons.SEARCH_OFF, "لا نتائج",
                "جرّب كلمة أقصر أو تحقق من الإملاء.",
            ))
        else:
            self.content.controls.extend(results[:50])

    def _onboarding_view(self):
        index = max(0, min(self.onboarding_step or 0, len(ONBOARDING_PAGES) - 1))
        page = ONBOARDING_PAGES[index]
        last = index == len(ONBOARDING_PAGES) - 1
        accent = page["accent"]
        dots = [
            ft.Container(
                width=26 if position == index else 8,
                height=8,
                border_radius=4,
                bgcolor=accent if position == index else ft.Colors.OUTLINE_VARIANT,
                animate_size=ft.Animation(ui.DURATION_BASE, ft.AnimationCurve.EASE_OUT),
            )
            for position in range(len(ONBOARDING_PAGES))
        ]
        actions = []
        if not last:
            actions.append(ft.TextButton("تخطي", on_click=self.skip_onboarding))
        actions.append(ft.FilledButton(
            "ابدأ الآن" if last else "التالي",
            icon=ft.Icons.CHECK if last else ft.Icons.ARROW_FORWARD,
            on_click=self.next_onboarding,
        ))
        hero = ft.Container(
            ft.Stack([
                ft.Container(
                    width=150, height=150, border_radius=75,
                    border=ft.border.all(1, ft.Colors.with_opacity(0.35, accent)),
                ),
                ft.Container(
                    ft.Container(
                        ft.Icon(page["icon"], size=54, color="white"),
                        width=112, height=112, alignment=ft.alignment.center,
                        border_radius=56,
                        gradient=ft.LinearGradient(colors=[accent, theme.BLUE, theme.PURPLE]),
                    ),
                    width=126, height=126, alignment=ft.alignment.center, border_radius=63,
                    bgcolor=ft.Colors.with_opacity(0.16, accent),
                ),
            ], width=150, height=150, alignment=ft.alignment.center),
            alignment=ft.alignment.center,
        )
        self.content.controls.extend([
            ft.Container(
                ft.Column([
                    ft.Row([
                        ft.Image(src="logo_mark.png", width=34, height=26, fit=ft.ImageFit.CONTAIN),
                        ft.Text("NanoChat", size=13, weight=ft.FontWeight.W_600,
                                color=ft.Colors.ON_SURFACE_VARIANT),
                    ], alignment=ft.MainAxisAlignment.CENTER, spacing=6),
                    hero,
                    ft.Container(
                        ft.Text(f"الخطوة {index + 1} من {len(ONBOARDING_PAGES)}", size=11,
                                color=accent, weight=ft.FontWeight.W_600),
                        padding=ft.padding.symmetric(horizontal=10, vertical=4),
                        border_radius=12, bgcolor=ft.Colors.with_opacity(0.12, accent),
                    ),
                    ft.Text(page["title"], size=26, weight=ft.FontWeight.BOLD,
                            text_align=ft.TextAlign.CENTER),
                    ft.Text(page["body"], size=14, color=ft.Colors.ON_SURFACE_VARIANT,
                            text_align=ft.TextAlign.CENTER),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=12),
                padding=ft.padding.symmetric(horizontal=24, vertical=20),
                border_radius=28,
                bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                border=ft.border.all(1, ft.Colors.with_opacity(0.28, ft.Colors.OUTLINE_VARIANT)),
                shadow=ft.BoxShadow(blur_radius=24, color="#18000000", offset=ft.Offset(0, 8)),
            ),
            ft.Row(dots, alignment=ft.MainAxisAlignment.CENTER, spacing=8),
            ft.Row(actions, alignment=ft.MainAxisAlignment.CENTER, spacing=12),
        ])

    def next_onboarding(self, _):
        if self.onboarding_step is None:
            return
        if self.onboarding_step >= len(ONBOARDING_PAGES) - 1:
            self.finish_onboarding(_)
            return
        self.onboarding_step += 1
        self.render()

    def skip_onboarding(self, _):
        self.finish_onboarding(_)

    def finish_onboarding(self, _=None):
        self.store.set_setting("onboarding_done", "1")
        self.onboarding_step = None
        if not self.api.user_id:
            self.tab = 4
            if hasattr(self, "nav"):
                self.nav.selected_index = 4
        self.render()

    def restart_onboarding(self, _):
        self.onboarding_step = 0
        self.render()

    def _chat_filter_chip(self, key: str, label: str) -> ft.Control:
        active = self.chat_filter == key

        def select(_):
            self.chat_filter = key
            self.render()

        return ui.pill(label, active=active, on_click=select)

    def _chat_list_panel(self) -> ft.Control:
        header = ui.page_header(
            "المحادثات",
            "رسائل مشفرة وصداقات من كل العالم",
            actions=[
                ft.IconButton(ft.Icons.BOOKMARK_OUTLINE, on_click=self.show_notes,
                              tooltip="الرسائل المحفوظة"),
                ft.IconButton(ft.Icons.REFRESH, on_click=self.refresh_click, tooltip="تحديث"),
            ],
        )
        search_field = ft.TextField(
            value=self.chat_search, hint_text="ابحث في المحادثات، الرسائل أو Nano ID",
            expand=True, dense=True, border_radius=22, prefix_icon=ft.Icons.SEARCH,
            filled=True, fill_color=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            border=ft.InputBorder.NONE,
            content_padding=ft.padding.symmetric(horizontal=14, vertical=10),
        )

        async def apply_search(_):
            async def action():
                self.chat_search = search_field.value or ""
                self.render()
                query = self.chat_search.strip()
                if query and self.api.user_id:
                    self.search_results = await self.api.rpc("search_users", query=query)
                    self.render()
                elif not query:
                    self.search_results = []
                    self.render()
            await self.perform(action)

        def clear_search(_):
            self.chat_search = ""
            self.search_results = []
            self.render()

        search_row = ft.Container(
            ft.Row([
                search_field,
                ft.IconButton(ft.Icons.SEARCH, on_click=apply_search, tooltip="بحث"),
                *([ft.IconButton(ft.Icons.CLOSE, on_click=clear_search, tooltip="مسح")] if self.chat_search else []),
            ], spacing=4),
            padding=ft.padding.only(left=12, right=12, top=6, bottom=6),
            bgcolor=ft.Colors.SURFACE,
        )
        filters = ft.Container(
            ft.Row([
                self._chat_filter_chip("all", "الكل"),
                self._chat_filter_chip("unread", "غير مقروء"),
                self._chat_filter_chip("pinned", "مثبتة"),
                self._chat_filter_chip("muted", "مكتومة"),
                self._chat_filter_chip("archived", "أرشيف"),
            ], spacing=8, scroll=ft.ScrollMode.AUTO),
            padding=ft.padding.only(left=12, right=12, top=4, bottom=8),
            bgcolor=ft.Colors.SURFACE,
            border=ft.border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
        )
        body = ft.ListView(
            controls=self._chat_list_body_controls(), expand=True,
            spacing=8, padding=ft.padding.symmetric(horizontal=12, vertical=10),
        )
        return ft.Column([header, search_row, filters, body], expand=True, spacing=0)

    def _chat_list_body_controls(self) -> list[ft.Control]:
        controls: list[ft.Control] = []
        account = self.api.user_id
        if not account:
            controls.append(ui.empty_state(
                ft.Icons.CHAT_BUBBLE_OUTLINE, "ابدأ محادثتك الأولى",
                "سجّل الدخول ثم ابحث بمعرّف Nano ID أو اسم المستخدم لبدء محادثة مشفرة.",
                ft.FilledButton("تسجيل الدخول", icon=ft.Icons.LOGIN, on_click=self.go_account),
            ))
            return controls
        query = self.chat_search.strip()
        if not query and self.chat_filter == "all":
            friends = sum(1 for contact in self.contacts if contact["status"] == "accepted")
            unread = self.store.total_unread(account)
            stories = len({story.get("author_id") for story in self.stories})
            own_bottles = len([
                item for item in self.store.bottles(account)
                if item.get("body") != LOCAL_DECRYPT_FAILED
            ]) if not self.key_error else 0
            controls.append(ui.brief_card([
                ("غير مقروء", unread, ft.Icons.MARK_EMAIL_UNREAD_OUTLINED, theme.PRIMARY),
                ("أصدقاء", friends, ft.Icons.PEOPLE_OUTLINE, theme.BLUE),
                ("حالات", stories, ft.Icons.AUTO_AWESOME, theme.PURPLE),
                ("عبوات", own_bottles, ft.Icons.WAVES, "#14B8A6"),
            ]))
        contacts_by_id = {contact["id"]: contact for contact in self.contacts}
        for result in self.search_results:
            async def request(_, person=result):
                async def action():
                    await self.api.rpc("request_contact", peer_id=person["id"])
                    await self.refresh_data()
                    self.notice("أُرسل طلب التواصل")
                await self.perform(action)
            controls.append(self.card(
                result["display_name"], f"Nano ID: {result['nano_id']}", ft.Icons.PERSON_ADD,
                [ft.TextButton("طلب تواصل", on_click=request)],
            ))
        if query:
            matches = self.store.search_messages(account, query, limit=30)
            if matches:
                controls.append(ft.Text("نتائج البحث في الرسائل", size=13,
                                        weight=ft.FontWeight.BOLD, color=ft.Colors.GREY_400))
                for message in matches:
                    person = contacts_by_id.get(message["peer"])
                    if not person:
                        continue
                    preview = self._message_preview(message["body"])
                    if len(preview) > 90:
                        preview = preview[:89] + "…"
                    controls.append(self.card(
                        person["display_name"],
                        f"{preview} • {self._short_time(message['created_at'])}",
                        ft.Icons.SEARCH,
                        [ft.TextButton("فتح المحادثة", on_click=lambda _, p=person: self._open_conversation(p))],
                    ))
        pending = [contact for contact in self.contacts if contact["status"] != "accepted"]
        for contact in pending:
            if self.chat_filter in ("archived", "pinned", "muted"):
                continue
            buttons = []
            if contact["status"] == "pending" and contact["incoming"]:
                for label, accepted in [("قبول", True), ("رفض", False)]:
                    async def respond(_, person=contact, choice=accepted):
                        async def action():
                            await self.api.rpc("respond_contact", peer_id=person["id"], accept=choice)
                            await self.refresh_data()
                        await self.perform(action)
                    buttons.append(ft.TextButton(label, on_click=respond))
            controls.append(self.card(
                contact["display_name"],
                {"accepted": "صديق", "pending": "طلب تواصل معلق", "rejected": "طلب مرفوض"}[contact["status"]],
                ft.Icons.PERSON_OUTLINE, [ft.Row(buttons)],
            ))
        flags = self.store.conversation_flags(account)
        entries = []
        for contact in self.contacts:
            if contact["status"] != "accepted":
                continue
            flag = flags.get(contact["id"], {"pinned": False, "muted": False, "archived": False})
            if flag.get("archived") and self.chat_filter != "archived":
                continue
            if self.chat_filter == "archived" and not flag.get("archived"):
                continue
            if self.chat_filter == "pinned" and not flag.get("pinned"):
                continue
            if self.chat_filter == "muted" and not flag.get("muted"):
                continue
            last = self.store.last_message(account, contact["id"])
            unread = self.store.unread_count(account, contact["id"])
            if self.chat_filter == "unread" and unread == 0:
                continue
            if query:
                haystack = f"{contact['display_name']} {contact.get('nano_id', '')}".lower()
                if query.lower() not in haystack:
                    continue
            entries.append((contact, last, unread, flag))
        entries.sort(key=lambda item: item[1]["created_at"] if item[1] else "", reverse=True)
        entries.sort(key=lambda item: (0 if item[3].get("pinned") else 1, 0 if item[2] else 1))
        for contact, last, unread, flag in entries:
            controls.append(self._accepted_contact_tile(account, contact, last, unread, flag))
        if not entries and not pending and not query:
            if self.chat_filter == "all":
                controls.append(ui.empty_state(
                    ft.Icons.FORUM_OUTLINED, "لا توجد محادثات بعد",
                    "ابحث عن صديق بمعرّف Nano ID أو اسم المستخدم وابدأ أول محادثة مشفرة.",
                ))
            else:
                controls.append(ui.empty_state(
                    ft.Icons.FILTER_ALT_OFF_OUTLINED, "لا شيء في هذا الفلتر",
                    "جرّب فلتراً آخر أو ارجع إلى كل المحادثات.",
                ))
        elif not entries and query and not self.search_results:
            controls.append(ui.empty_state(
                ft.Icons.MANAGE_SEARCH_OUTLINED, "لا نتائج مطابقة",
                "جرّب كلمة أخرى أو تحقق من معرّف Nano ID.",
            ))
        return controls

    def _open_conversation(self, contact: dict):
        account = self.api.user_id
        self.show_search = False
        self.show_notifications = False
        self.peer = contact
        self.draft = self.store.draft(account, contact["id"]) if account else ""
        self.icebreaker = ""
        self._near_bottom = True
        self.report_mode = False
        self.reply_to = None
        self.selected_message_id = None
        self.search_mode = False
        self.search_query = ""
        self.media_gallery_open = False
        self.timer_panel_open = False
        self.render()
        if hasattr(self.page, "run_task"):
            self.page.run_task(self._mark_read, contact["id"])

    def chat_view(self):
        if self.peer:
            if self.wide:
                self._split_view()
            else:
                self.conversation_view()
            return
        self.content.scroll = None
        self.content.spacing = 0
        if hasattr(self, "content_container"):
            self.content_container.padding = 0
        self.content.controls.append(self._chat_list_panel())

    def _split_view(self):
        self.content.scroll = None
        self.content.spacing = 0
        if hasattr(self, "content_container"):
            self.content_container.padding = 0
        left = ft.Container(
            self._chat_list_panel(),
            width=340, bgcolor=ft.Colors.SURFACE,
            border=ft.border.only(right=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
        )
        right = ft.Container(self._conversation_layout(self.peer), expand=True)
        self.content.controls.append(ft.Row([left, right], expand=True, spacing=0))

    def _accepted_contact_tile(self, account: str, contact: dict,
                               last: dict | None = None, unread: int | None = None,
                               flags: dict | None = None):
        if last is None:
            last = self.store.last_message(account, contact["id"])
        if unread is None:
            unread = self.store.unread_count(account, contact["id"])
        if flags is None:
            flags = self.store.conversation_flags(account).get(
                contact["id"], {"pinned": False, "muted": False, "archived": False}
            )
        draft = self.store.draft(account, contact["id"])
        if draft:
            preview = "مسودة: " + draft.replace("\n", " ")
            subtitle_color = ft.Colors.TERTIARY
        elif last:
            preview = ("أنت: " if last["outgoing"] else "") + self._message_preview(last["body"]).replace("\n", " ")
            subtitle_color = None
        else:
            preview = "ابدأ المحادثة"
            subtitle_color = ft.Colors.GREY_500
        if len(preview) > 48:
            preview = preview[:47] + "…"
        subtitle = preview

        def set_flag(flag: str, value: bool):
            def handler(_):
                self.store.set_conversation_flag(account, contact["id"], flag, value)
                if flag == "muted" and hasattr(self.page, "run_task"):
                    self.page.run_task(self._sync_mute, contact["id"], value)
                self.render()
            return handler

        def mark_read(_):
            self.store.mark_seen(account, contact["id"])
            self.render()

        menu_items = [
            ft.PopupMenuItem(
                text="إلغاء التثبيت" if flags.get("pinned") else "تثبيت",
                icon=ft.Icons.PUSH_PIN, on_click=set_flag("pinned", not flags.get("pinned")),
            ),
            ft.PopupMenuItem(
                text="إلغاء الكتم" if flags.get("muted") else "كتم الإشعارات",
                icon=ft.Icons.NOTIFICATIONS_OFF, on_click=set_flag("muted", not flags.get("muted")),
            ),
            ft.PopupMenuItem(
                text="إلغاء الأرشفة" if flags.get("archived") else "أرشفة",
                icon=ft.Icons.ARCHIVE, on_click=set_flag("archived", not flags.get("archived")),
            ),
        ]
        if unread:
            menu_items.append(ft.PopupMenuItem(text="تحديد كمقروء", icon=ft.Icons.DONE_ALL, on_click=mark_read))
        badge = ft.Container(
            ft.Text(str(unread), color="white", size=11, weight=ft.FontWeight.BOLD),
            bgcolor=theme.PRIMARY, border_radius=10,
            padding=ft.padding.symmetric(horizontal=7, vertical=2),
        )
        indicator_row = ft.Row([
            *([ft.Icon(ft.Icons.PUSH_PIN, size=13, color=theme.PRIMARY)] if flags.get("pinned") else []),
            *([ft.Icon(ft.Icons.NOTIFICATIONS_OFF, size=13, color=ft.Colors.GREY_400)] if flags.get("muted") else []),
        ], spacing=4, alignment=ft.MainAxisAlignment.END)
        tile = ft.Container(
            ft.Row([
                ft.Container(self._avatar(contact["display_name"]), width=46, height=46),
                ft.Column([
                    ft.Text(
                        contact["display_name"], weight=ft.FontWeight.BOLD, size=15, max_lines=1,
                    ),
                    ft.Text(subtitle, size=12, max_lines=1, color=subtitle_color),
                ], expand=True, spacing=2),
                ft.Column([
                    ft.Row([
                        ft.Text(self._short_time(last["created_at"]) if last else "", size=10,
                                color=ft.Colors.ON_SURFACE_VARIANT),
                        ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, items=menu_items, icon_size=18),
                    ], spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    indicator_row,
                    badge if unread else ft.Container(),
                ], horizontal_alignment=ft.CrossAxisAlignment.END, spacing=2),
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=12,
            border_radius=20,
            bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            border=ft.border.all(
                1, ft.Colors.with_opacity(0.55, theme.PRIMARY) if unread
                else ft.Colors.with_opacity(0.22, ft.Colors.OUTLINE_VARIANT)
            ),
            shadow=ft.BoxShadow(blur_radius=12, color="#10000000", offset=ft.Offset(0, 4)),
            animate_scale=ft.Animation(ui.DURATION_FAST, ft.AnimationCurve.EASE_OUT),
            on_click=lambda _: self._open_conversation(contact),
        )
        return tile

    @staticmethod
    def _media_descriptor(body: str) -> dict | None:
        try:
            data = json.loads(body)
        except (TypeError, ValueError):
            return None
        if (
            isinstance(data, dict)
            and data.get("kind") == "media"
            and data.get("id")
            and data.get("key")
            and data.get("path")
        ):
            return data
        return None

    @staticmethod
    def _reply_descriptor(body: str) -> dict | None:
        try:
            data = json.loads(body)
        except (TypeError, ValueError):
            return None
        if (
            isinstance(data, dict)
            and data.get("kind") == "reply"
            and isinstance(data.get("text"), str)
            and (data.get("reply_to") or data.get("story_id"))
        ):
            return data
        return None

    @staticmethod
    def _reaction_descriptor(body: str) -> dict | None:
        try:
            data = json.loads(body)
        except (TypeError, ValueError):
            return None
        if (
            isinstance(data, dict)
            and data.get("kind") == "reaction"
            and data.get("target")
            and isinstance(data.get("emoji"), str)
            and data["emoji"].strip()
        ):
            return data
        return None

    @staticmethod
    def _timer_descriptor(body: str) -> dict | None:
        try:
            data = json.loads(body)
        except (TypeError, ValueError):
            return None
        if isinstance(data, dict) and data.get("kind") == "timer":
            try:
                seconds = int(data.get("seconds", 0))
            except (TypeError, ValueError):
                return None
            if 0 <= seconds <= 604800:
                return {"kind": "timer", "seconds": seconds}
        return None

    @staticmethod
    def _timer_label(seconds: int) -> str:
        return {
            0: "متوقف",
            60: "دقيقة",
            3600: "ساعة",
            86400: "يوم",
            604800: "أسبوع",
        }.get(int(seconds), "مخصص")

    @staticmethod
    def _media_mime(name: str) -> str:
        guessed = mimetypes.guess_type(name)[0]
        if guessed and guessed != "application/octet-stream":
            return guessed
        return AUDIO_EXTENSIONS.get(Path(name).suffix.lower(), guessed or "application/octet-stream")

    @staticmethod
    def _is_audio_media(media: dict) -> bool:
        return (
            str(media.get("mime") or "").startswith("audio/")
            or Path(str(media.get("name") or "")).suffix.lower() in AUDIO_EXTENSIONS
        )

    @staticmethod
    def _message_text(body: str) -> str:
        reaction = NanoChat._reaction_descriptor(body)
        if reaction:
            return f"تفاعل {reaction['emoji']}"
        timer = NanoChat._timer_descriptor(body)
        if timer:
            return f"مؤقت الاختفاء: {NanoChat._timer_label(timer['seconds'])}"
        media = NanoChat._media_descriptor(body)
        if media:
            if NanoChat._is_audio_media(media):
                return "🎙️ رسالة صوتية"
            return f"📎 {media.get('name') or 'ملف'}"
        reply = NanoChat._reply_descriptor(body)
        if reply:
            return reply["text"]
        return body

    @staticmethod
    def _message_preview(body: str) -> str:
        reply = NanoChat._reply_descriptor(body)
        if reply:
            return f"↩ {reply['text']}"
        reaction = NanoChat._reaction_descriptor(body)
        if reaction:
            return f"تفاعل {reaction['emoji']}"
        timer = NanoChat._timer_descriptor(body)
        if timer:
            return f"مؤقت الاختفاء: {NanoChat._timer_label(timer['seconds'])}"
        return NanoChat._message_text(body)

    @staticmethod
    def _media_cache_path(media: dict) -> Path:
        folder = data_directory() / "media"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        original = Path(str(media.get("name") or "file.bin")).name
        safe = "".join(ch for ch in original if ch.isalnum() or ch in "._- ").strip()[:80] or "file.bin"
        return folder / f"{media['id']}_{safe}"

    async def _download_media(self, media: dict):
        media_id = str(media["id"])

        async def action():
            self.media_downloading.add(media_id)
            self.render()
            try:
                blob = await self.api.download_media(str(media["path"]))
                plain = decrypt_media(blob, str(media["key"]))
                target = self._media_cache_path(media)
                target.write_bytes(plain)
                target.chmod(0o600)
                self.media_files[media_id] = target
                self.notice("فُك تشفير الملف وحُفظ محلياً")
            finally:
                self.media_downloading.discard(media_id)
                self.render()
        await self.perform(action)

    @staticmethod
    def _format_duration(value) -> str:
        try:
            total = max(0, int(value) // 1000)
        except (TypeError, ValueError):
            return ""
        return f"{total // 60}:{total % 60:02d}"

    def _cached_media_path(self, media: dict) -> Path | None:
        media_id = str(media["id"])
        cached = self.media_files.get(media_id)
        if cached and cached.exists():
            return cached
        candidate = self._media_cache_path(media)
        if candidate.exists():
            self.media_files[media_id] = candidate
            return candidate
        return None

    async def _play_audio(self, media_id: str, path: Path):
        try:
            result = await self.push.play_audio(str(path))
            if result != "ok":
                raise ValueError("تعذر تشغيل الصوت")
            self.playing_media_id = media_id
            self.notice("جارٍ تشغيل الرسالة الصوتية")
            self.render()
        except Exception:
            self.notice("تعذر تشغيل الرسالة الصوتية")

    async def _stop_audio(self, _=None):
        try:
            await self.push.stop_audio()
        except Exception:
            pass
        self.playing_media_id = None
        self.render()

    async def _start_recording(self, peer: dict):
        async def action():
            if not self.api.user_id:
                raise ValueError("سجّل الدخول أولاً")
            if not hasattr(self.page, "overlay"):
                raise ValueError("التسجيل غير متاح في هذه البيئة")
            folder = data_directory() / "voice"
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = folder / f"{uuid4()}.m4a"
            started = await self.push.start_recording(str(path))
            if started != "true":
                if started == "denied":
                    raise ValueError("يلزم منح إذن الميكروفون للتسجيل")
                raise ValueError("تعذر بدء التسجيل")
            self.recorder = self.push
            self.recording_path = path
            self.recording = True
            self.recording_started = time.time()
            self.recording_elapsed = 0
            self._recording_token += 1
            token = self._recording_token
            self.render()
            if hasattr(self.page, "run_task"):
                self.page.run_task(self._recording_timer, token)
        await self.perform(action)

    async def _stop_recording(self, peer: dict):
        async def action():
            if not self.recording or self.recorder is None:
                return
            duration_ms = max(0, int((time.time() - self.recording_started) * 1000))
            result_path = await self.recorder.stop_recording()
            candidate = Path(result_path) if result_path else self.recording_path
            self.recording = False
            self.recorder = None
            self.recording_path = None
            self.recording_label = None
            self._recording_token += 1
            if not candidate or not candidate.exists() or candidate.stat().st_size == 0:
                self.render()
                raise ValueError("التسجيل فارغ")
            self.render()
            await self._upload_and_send_media(
                str(candidate), "voice.m4a", peer,
                duration_ms=duration_ms, cleanup_source=True,
            )
        await self.perform(action)

    async def _cancel_recording(self, _):
        async def action():
            if self.recorder is not None:
                try:
                    await self.recorder.cancel_recording()
                except Exception:
                    pass
            if self.recording_path is not None:
                self.recording_path.unlink(missing_ok=True)
            self.recording = False
            self.recorder = None
            self.recording_path = None
            self.recording_label = None
            self._recording_token += 1
            self.render()
        await self.perform(action)

    async def _recording_timer(self, token: int):
        while self.recording and token == self._recording_token:
            await asyncio.sleep(1)
            if not self.recording or token != self._recording_token:
                break
            self.recording_elapsed += 1
            if self.recording_label is not None:
                self.recording_label.value = (
                    f"جارٍ التسجيل… {self._format_duration(self.recording_elapsed * 1000)}"
                )
                self.page.update()

    def _media_controls(self, media: dict) -> list[ft.Control]:
        name = str(media.get("name") or "ملف")
        try:
            size = int(media.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        mime = str(media.get("mime") or "")
        cached = self._cached_media_path(media)
        if self._is_audio_media(media):
            duration = self._format_duration(media.get("duration_ms"))
            audio_label = f"رسالة صوتية • {duration}" if duration else "رسالة صوتية"
            controls: list[ft.Control] = [ft.Row([
                ft.Icon(ft.Icons.GRAPHIC_EQ, size=20),
                ft.Text(audio_label, size=13, weight=ft.FontWeight.BOLD, expand=True),
                ft.Text(f"{max(1, round(size / 1024))} KB", size=10, color="#CBD5E1"),
            ], spacing=6)]
            if cached and cached.exists():
                if self.playing_media_id == str(media["id"]):
                    def stop_audio(_):
                        if hasattr(self.page, "run_task"):
                            self.page.run_task(self._stop_audio)
                    controls.append(ft.Row([
                        ft.TextButton("إيقاف", icon=ft.Icons.STOP, on_click=stop_audio),
                        ft.Text("قيد التشغيل", size=10, color="#CBD5E1"),
                    ], spacing=6))
                else:
                    def play(_):
                        if hasattr(self.page, "run_task"):
                            self.page.run_task(self._play_audio, str(media["id"]), cached)
                        else:
                            self.notice("تشغيل الصوت غير متاح في هذه البيئة")
                    controls.append(ft.Row([
                        ft.TextButton("تشغيل", icon=ft.Icons.PLAY_ARROW, on_click=play),
                        ft.Text("محفوظ محلياً", size=10, color="#CBD5E1"),
                    ], spacing=6))
            elif str(media["id"]) in self.media_downloading:
                controls.append(ft.Row([
                    ft.ProgressRing(width=16, height=16, stroke_width=2),
                    ft.Text("جارٍ فك التشفير…", size=11),
                ], spacing=6))
            else:
                def download_audio(_):
                    if hasattr(self.page, "run_task"):
                        self.page.run_task(self._download_media, media)
                    else:
                        self.notice("التنزيل غير متاح في هذه البيئة")
                controls.append(ft.TextButton(
                    "تنزيل لتشغيل الرسالة الصوتية", icon=ft.Icons.DOWNLOAD, on_click=download_audio,
                ))
            controls.append(ft.Text("مشفّر • يُحذف تلقائياً بعد 7 أيام", size=9, color="#CBD5E1"))
            return controls
        label = f"{name} • {max(1, round(size / 1024))} KB"
        controls: list[ft.Control] = [ft.Row([
            ft.Icon(ft.Icons.ATTACH_FILE, size=18),
            ft.Text(label, size=13, weight=ft.FontWeight.BOLD),
        ], spacing=6)]
        if cached and cached.exists():
            if mime.startswith("image/"):
                controls.append(ft.Image(
                    src=str(cached), width=220, height=220, fit=ft.ImageFit.COVER, border_radius=12,
                ))
            controls.append(ft.Text(f"محفوظ محلياً: {cached.name}", size=10))
        elif str(media["id"]) in self.media_downloading:
            controls.append(ft.Row([
                ft.ProgressRing(width=16, height=16, stroke_width=2),
                ft.Text("جارٍ فك التشفير…", size=11),
            ], spacing=6))
        else:
            def download(_):
                if hasattr(self.page, "run_task"):
                    self.page.run_task(self._download_media, media)
                else:
                    self.notice("التنزيل غير متاح في هذه البيئة")
            controls.append(ft.TextButton(
                "تنزيل وفك التشفير", icon=ft.Icons.DOWNLOAD, on_click=download,
            ))
        controls.append(ft.Text("مشفّر • يُحذف تلقائياً بعد 7 أيام", size=9, color="#CBD5E1"))
        return controls

    def _media_picked(self, event, peer: dict):
        files = getattr(event, "files", None) or []
        if not files:
            return

        async def action():
            sent = 0
            errors: list[str] = []
            for selected in files:
                path = getattr(selected, "path", "") or ""
                name = getattr(selected, "name", "") or Path(path).name or "file"
                if not path:
                    errors.append(f"{name}: تعذر قراءة المسار")
                    continue
                try:
                    await self._upload_and_send_media(path, name, peer)
                except Exception as exc:
                    errors.append(f"{name}: {exc}")
                else:
                    sent += 1
            if sent:
                self.notice(f"أُرسل {sent} ملف مشفر")
            if errors:
                self.notice("تعذر إرسال: " + "، ".join(errors)[:220])

        if hasattr(self.page, "run_task"):
            self.page.run_task(self.perform, action)
        else:
            self.notice("إرسال الملفات غير متاح في هذه البيئة")

    async def _upload_and_send_media(
        self, file_path: str, name: str, peer: dict,
        duration_ms: int | None = None, cleanup_source: bool = False,
    ):
        account = self.api.user_id
        if not account:
            raise ValueError("سجّل الدخول أولاً")
        try:
            data = Path(file_path).read_bytes()
            if not data:
                raise ValueError("الملف فارغ")
            if len(data) > MAX_MEDIA_BYTES:
                raise ValueError("حجم الملف أكبر من 10 ميغابايت")
            media_id = str(uuid4())
            blob, key = encrypt_media(data)
            storage_path = f"{account}/{media_id}.bin"
            mime = self._media_mime(name)
            await self.api.upload_media(storage_path, blob)
            await self.api.rpc(
                "create_media", media_id=media_id, recipient_id=peer["id"],
                storage_path=storage_path, size_bytes=len(data), content_type=mime,
                duration_ms=duration_ms,
            )
            media_info = {
                "kind": "media", "id": media_id, "key": key, "path": storage_path,
                "name": name, "mime": mime, "size": len(data), "duration_ms": duration_ms,
            }
            descriptor = json.dumps(media_info, ensure_ascii=False)
            if mime.startswith("audio/"):
                target = self._media_cache_path(media_info)
                target.write_bytes(data)
                target.chmod(0o600)
                self.media_files[media_id] = target
            self.store.queue(account, peer["id"], descriptor)
            self.render()
            await self.api.sync(self.store)
            self.render()
            self.notice("أُرسلت الرسالة الصوتية" if mime.startswith("audio/") else "أُرسل الملف مشفراً")
        finally:
            if cleanup_source:
                Path(file_path).unlink(missing_ok=True)

    @staticmethod
    def _message_state(message: dict) -> str:
        if not message["outgoing"]:
            return "محفوظة محلياً"
        if message.get("read_at"):
            return "قُرئت"
        if message.get("delivered_at"):
            return "وصلت إلى الجهاز"
        return {"pending": "بانتظار الإرسال", "sent": "وصلت إلى خادم التسليم"}.get(
            message["state"], message["state"]
        )

    async def _mark_read(self, peer_id: str):
        if not self.api.user_id:
            return
        try:
            await self.api.rpc("mark_read", peer_id=peer_id)
        except CloudError:
            pass

    @staticmethod
    def _date_label(value: str) -> str:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone()
        except (TypeError, ValueError):
            return ""
        if parsed.date() == datetime.now().astimezone().date():
            return "اليوم"
        return parsed.strftime("%Y-%m-%d")

    @staticmethod
    def _same_group(first: dict, second: dict) -> bool:
        if first["outgoing"] != second["outgoing"]:
            return False
        try:
            a = datetime.fromisoformat(first["created_at"].replace("Z", "+00:00"))
            b = datetime.fromisoformat(second["created_at"].replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return False
        return a.date() == b.date() and abs((b - a).total_seconds()) <= 300

    def _message_meta(self, message: dict) -> ft.Row:
        controls = []
        if message["outgoing"]:
            if message.get("read_at"):
                icon, color = ft.Icons.DONE_ALL, "#38BDF8"
            elif message.get("delivered_at"):
                icon, color = ft.Icons.DONE_ALL, "#CBD5E1"
            elif message["state"] == "sent":
                icon, color = ft.Icons.CHECK, "#CBD5E1"
            else:
                icon, color = ft.Icons.SCHEDULE, "#CBD5E1"
            controls.append(ft.Icon(icon, size=13, color=color))
        controls.append(ft.Text(self._short_time(message["created_at"]), size=10, color="#E2E8F0"))
        return ft.Row(controls, spacing=4, alignment=ft.MainAxisAlignment.END)

    def _select_message(self, message: dict):
        self.selected_message_id = message["id"]
        self.render()

    def _toggle_search(self, _):
        self.search_mode = not self.search_mode
        if not self.search_mode:
            self.search_query = ""
        self.render()

    @staticmethod
    def _separator(label: str) -> ft.Row:
        return ft.Row([
            ft.Container(ft.Divider(color=ft.Colors.OUTLINE_VARIANT), expand=True),
            ft.Container(
                ft.Text(label, size=10, color=ft.Colors.GREY_400),
                bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                padding=ft.padding.symmetric(horizontal=10, vertical=4),
                border_radius=12,
            ),
            ft.Container(ft.Divider(color=ft.Colors.OUTLINE_VARIANT), expand=True),
        ], spacing=8)

    def _message_bubbles(self, messages: list[dict], all_messages: list[dict],
                         unread: int = 0, query: str = "") -> list[ft.Control]:
        reply_lookup = {message["id"]: message for message in all_messages}
        reaction_map: dict[str, dict[str, int]] = {}
        for candidate in all_messages:
            reaction = self._reaction_descriptor(candidate["body"])
            if not reaction:
                continue
            target = str(reaction["target"])
            emoji = str(reaction["emoji"])
            counts = reaction_map.setdefault(target, {})
            counts[emoji] = counts.get(emoji, 0) + 1
        messages = [
            message for message in messages
            if not self._reaction_descriptor(message["body"])
            and not self._timer_descriptor(message["body"])
        ]
        bubbles: list[ft.Control] = []
        if self.icebreaker:
            bubbles.append(self.card("كسر الجليد", self.icebreaker, ft.Icons.LIGHTBULB_OUTLINE))
        if not messages and not self.icebreaker:
            if query:
                bubbles.append(ui.empty_state(
                    ft.Icons.MANAGE_SEARCH_OUTLINED, "لا نتائج في المحادثة",
                    "جرّب كلمة بحث أخرى داخل هذه المحادثة.",
                ))
            else:
                def suggest_icebreaker(_):
                    self.icebreaker = random.choice(ICEBREAKERS)
                    self.render()

                bubbles.append(ui.empty_state(
                    ft.Icons.LOCK_OUTLINE, "محادثة مشفرة من طرف إلى طرف",
                    "اكتب أول رسالة، أو دع NanoChat يقترح عليك سؤالاً محلياً لكسر الجليد.",
                    ft.FilledTonalButton(
                        "اقترح كسر الجليد", icon=ft.Icons.LIGHTBULB_OUTLINE,
                        on_click=suggest_icebreaker,
                    ),
                ))
        unread_index = (
            len(messages) - unread
            if unread and not query and unread <= len(messages) else -1
        )
        previous = None
        for index, message in enumerate(messages):
            current_date = self._date_label(message["created_at"])
            prev_date = self._date_label(previous["created_at"]) if previous else ""
            if current_date and current_date != prev_date:
                bubbles.append(self._separator(current_date))
            if index == unread_index:
                bubbles.append(self._separator("رسائل جديدة"))
            media = self._media_descriptor(message["body"])
            reply = self._reply_descriptor(message["body"])
            if media:
                body_controls = self._media_controls(media)
            elif reply:
                if reply.get("reply_to"):
                    original = reply_lookup.get(str(reply["reply_to"]))
                    preview = self._message_text(original["body"]) if original else "رسالة سابقة"
                    quote_label = "رداً على"
                else:
                    preview = str(reply.get("story_preview") or "حالة")
                    quote_label = "رداً على حالة"
                if len(preview) > 120:
                    preview = preview[:119] + "…"
                body_controls = [
                    ft.Container(
                        ft.Column([
                            ft.Text(quote_label, size=9, color="#CBD5E1"),
                            ft.Text(preview, size=11, max_lines=2, color="white"),
                        ], spacing=2, tight=True),
                        padding=ft.padding.only(left=8, right=8, top=6, bottom=6),
                        border=ft.border.only(left=ft.BorderSide(3, "#67E8F9")),
                        bgcolor="#33000000", border_radius=8,
                    ),
                    ft.Text(reply["text"], selectable=True, color="white"),
                ]
            else:
                body_controls = [ft.Text(message["body"], selectable=True, color="white")]
            next_message = messages[index + 1] if index + 1 < len(messages) else None
            show_meta = not (next_message and self._same_group(message, next_message))
            content = [*body_controls]
            reaction_counts = reaction_map.get(message["id"])
            if reaction_counts:
                content.append(ft.Row([
                    ft.Container(
                        ft.Text(f"{emoji} {count}", size=11, color="white",
                                weight=ft.FontWeight.W_600),
                        padding=ft.padding.symmetric(horizontal=8, vertical=3),
                        border_radius=12,
                        bgcolor=ft.Colors.with_opacity(0.22, "white"),
                        border=ft.border.all(1, ft.Colors.with_opacity(0.25, "white")),
                    )
                    for emoji, count in reaction_counts.items()
                ], spacing=4, wrap=True))
            if show_meta:
                content.append(self._message_meta(message))
            outgoing = bool(message["outgoing"])
            bubble = ft.Container(
                ft.Column(content, spacing=4, tight=True),
                bgcolor=None if outgoing else "#334155",
                gradient=ft.LinearGradient(colors=[theme.PRIMARY, theme.BLUE]) if outgoing else None,
                padding=ft.padding.symmetric(horizontal=14, vertical=10),
                border_radius=ft.border_radius.only(
                    top_left=20, top_right=20,
                    bottom_left=6 if outgoing else 20,
                    bottom_right=20 if outgoing else 6,
                ),
                margin=ft.margin.only(left=52 if outgoing else 0, right=0 if outgoing else 52),
                shadow=ft.BoxShadow(blur_radius=8, color="#22000000"),
                border=ft.border.all(2, "#67E8F9") if self.selected_message_id == message["id"] else None,
                on_long_press=lambda _, item=message: self._select_message(item),
            )
            bubbles.append(bubble)
            previous = message

        return bubbles

    def conversation_view(self):
        self.content.scroll = None
        self.content.spacing = 0
        if hasattr(self, "content_container"):
            self.content_container.padding = 0
        self.content.controls.append(self._conversation_layout(self.peer))

    def _disappearing_key(self, account: str, peer: str) -> str:
        return f"disappear_{account}_{peer}"

    def _sync_disappearing(self, account: str, peer: str, messages: list[dict]) -> tuple[list[dict], int]:
        key = self._disappearing_key(account, peer)
        try:
            seconds = int(self.store.get_setting(key, "0") or 0)
        except ValueError:
            seconds = 0
        latest = None
        visible: list[dict] = []
        for message in messages:
            timer = self._timer_descriptor(message["body"])
            if timer:
                latest = int(timer["seconds"])
                if str(message.get("state")) in ("sent", "received"):
                    self.store.delete_message(account, message["id"])
                continue
            visible.append(message)
        if latest is not None:
            seconds = latest
            if seconds > 0:
                self.store.set_setting(key, str(seconds))
            else:
                self.store.delete_setting(key)
        if seconds > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(seconds=seconds)
            kept: list[dict] = []
            for message in visible:
                try:
                    created = datetime.fromisoformat(str(message["created_at"]).replace("Z", "+00:00"))
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                except (TypeError, ValueError):
                    kept.append(message)
                    continue
                if created < cutoff:
                    self.store.delete_message(account, message["id"])
                else:
                    kept.append(message)
            visible = kept
        return visible, seconds

    async def _send_reaction(self, peer: dict, target_id: str, emoji: str):
        account = self.api.user_id
        if not account:
            raise ValueError("سجّل الدخول أولاً")
        body = json.dumps({
            "kind": "reaction", "target": str(target_id), "emoji": str(emoji),
        }, ensure_ascii=False)
        self.store.queue(account, peer["id"], body)
        self.selected_message_id = None
        if not self._refresh_conversation_messages():
            self.render()
        await self.api.sync(self.store)
        if not self._refresh_conversation_messages():
            self.render()

    async def _set_disappearing(self, peer: dict, seconds: int):
        async def action():
            account = self.api.user_id
            if not account:
                raise ValueError("سجّل الدخول أولاً")
            key = self._disappearing_key(account, peer["id"])
            if seconds > 0:
                self.store.set_setting(key, str(seconds))
            else:
                self.store.delete_setting(key)
            body = json.dumps({"kind": "timer", "seconds": int(seconds)}, ensure_ascii=False)
            self.store.queue(account, peer["id"], body)
            self.timer_panel_open = False
            self.render()
            await self.api.sync(self.store)
            if not self._refresh_conversation_messages():
                self.render()
        await self.perform(action)

    def _refresh_conversation_messages(self) -> bool:
        if not self.peer or self.message_list is None:
            return False
        account = self.api.user_id
        if account:
            self.store.mark_seen(account, self.peer["id"])
        all_messages = self.store.conversation(account, self.peer["id"]) if account else []
        if account:
            all_messages, _ = self._sync_disappearing(account, self.peer["id"], all_messages)
        query = self.search_query.strip().lower()
        messages = all_messages
        if query:
            messages = [
                message for message in all_messages
                if query in self._message_text(message["body"]).lower()
            ]
        self.message_list.controls = self._message_bubbles(messages, all_messages, 0, query)
        self.message_list.auto_scroll = self._near_bottom
        if self.jump_button is not None:
            self.jump_button.visible = not self._near_bottom
        self.page.update()
        return True

    def _conversation_layout(self, peer):
        account = self.api.user_id
        unread = self.store.unread_count(account, peer["id"]) if account else 0
        if account:
            self.store.mark_seen(account, peer["id"])
        all_messages = self.store.conversation(account, peer["id"]) if account else []
        disappear_seconds = 0
        if account:
            all_messages, disappear_seconds = self._sync_disappearing(account, peer["id"], all_messages)
        query = self.search_query.strip().lower()
        messages = all_messages
        if query:
            messages = [
                message for message in all_messages
                if query in self._message_text(message["body"]).lower()
            ]
        pinned_ids = self.store.pinned_message_ids(account, peer["id"]) if account else set()
        pinned_messages = [message for message in all_messages if message["id"] in pinned_ids]

        def messages_scrolled(event):
            self._near_bottom = (event.max_scroll_extent - event.pixels) < 140
            if self.message_list is not None:
                self.message_list.auto_scroll = self._near_bottom
            if self.jump_button is not None:
                self.jump_button.visible = not self._near_bottom
                self.page.update()

        def jump_latest(_):
            self._near_bottom = True
            if self.message_list is not None:
                self.message_list.auto_scroll = True
                self.message_list.scroll_to(offset=10**9, duration=250)
            if self.jump_button is not None:
                self.jump_button.visible = False
            self.page.update()

        bubbles = self._message_bubbles(messages, all_messages, unread, query)
        composer = ft.TextField(
            label="اكتب رسالة مشفرة…", multiline=True, min_lines=1, max_lines=5,
            max_length=4000, expand=True, value=self.draft, filled=True,
            border_radius=24,
        )

        def keep_draft(_):
            self.draft = composer.value or ""
            if account:
                self.store.save_draft(account, peer["id"], self.draft)
            now = time.time()
            if self.draft and now - self._last_typing_sent >= 3:
                self._last_typing_sent = now
                if hasattr(self.page, "run_task"):
                    self.page.run_task(self._send_typing, peer["id"])

        composer.on_change = keep_draft

        async def send(_):
            async def action():
                body = (composer.value or "").strip()
                if not body:
                    raise ValueError("اكتب رسالة أولاً")
                if self.reply_to:
                    body = json.dumps({
                        "kind": "reply", "text": body, "reply_to": self.reply_to["id"],
                    }, ensure_ascii=False)
                self.store.queue(account, peer["id"], body)
                if account:
                    self.store.save_draft(account, peer["id"], "")
                self.draft = ""
                composer.value = ""
                self.reply_to = None
                self.selected_message_id = None
                self._near_bottom = True
                if not self._refresh_conversation_messages():
                    self.render()
                await self.api.sync(self.store)
                if not self._refresh_conversation_messages():
                    self.render()
            await self.perform(action)

        async def unfriend(_):
            async def action():
                await self.api.rpc("remove_contact", peer_id=peer["id"])
                self.peer = None
                self.draft = ""
                self.report_mode = False
                await self.refresh_data()
                self.notice("أُزيلت الصداقة")
            await self.perform(action)

        async def block(_):
            async def action():
                await self.api.rpc("block_user", peer_id=peer["id"])
                self.peer = None
                self.draft = ""
                self.report_mode = False
                await self.refresh_data()
                self.notice("تم الحظر")
            await self.perform(action)

        reason = ft.TextField(label="سبب الإبلاغ", max_length=1000, multiline=True, min_lines=2)

        async def report(_):
            async def action():
                await self.api.rpc("report_user", peer_id=peer["id"], report_reason=reason.value or "")
                self.report_mode = False
                self.render()
                self.notice("تم إرسال البلاغ للمراجعة")
            await self.perform(action)

        def toggle_report(_):
            self.report_mode = not self.report_mode
            self.render()

        def open_picker(file_type=ft.FilePickerFileType.ANY, title="اختر ملفات"):
            picker = ft.FilePicker(on_result=lambda event: self._media_picked(event, peer))
            if hasattr(self.page, "overlay"):
                self.page.overlay.append(picker)
                self.page.update()
                picker.pick_files(dialog_title=title, allow_multiple=True, file_type=file_type)
            else:
                self.notice("اختيار الملفات غير متاح في هذه البيئة")

        def pick_media(_):
            open_picker()

        def toggle_gallery(_):
            self.media_gallery_open = not self.media_gallery_open
            self.render()

        def toggle_timer(_):
            self.timer_panel_open = not self.timer_panel_open
            self.render()

        typing = self.typing_peer_id == peer["id"]
        timer_note = f" • تختفي بعد {self._timer_label(disappear_seconds)}" if disappear_seconds else ""
        subtitle = "يكتب الآن…" if typing else f"مشفرة من طرف إلى طرف{timer_note}"
        header = ft.Container(
            ft.Row([
                ft.IconButton(ft.Icons.ARROW_BACK, on_click=self.back_chats, tooltip="العودة"),
                self._avatar(peer["display_name"]),
                ft.Column([
                    ft.Text(
                        (country_flag(peer.get("country_code", "")) + " " if peer.get("country_code") else "")
                        + peer["display_name"],
                        weight=ft.FontWeight.BOLD, size=16, max_lines=1,
                    ),
                    ft.Row([
                        ft.Icon(
                            ft.Icons.CIRCLE, size=8,
                            color=theme.BLUE if typing else "#22C55E",
                        ),
                        ft.Text(subtitle, size=11,
                                color=theme.BLUE if typing else ft.Colors.ON_SURFACE_VARIANT),
                    ], spacing=4, tight=True),
                ], expand=True, spacing=1),
                ft.IconButton(ft.Icons.SEARCH, on_click=self._toggle_search, tooltip="بحث في المحادثة"),
                ft.IconButton(
                    ft.Icons.TIMER_OUTLINED, on_click=toggle_timer,
                    icon_color=ui.WARNING if disappear_seconds else None,
                    tooltip="مؤقت الاختفاء",
                ),
                ft.PopupMenuButton(
                    icon=ft.Icons.MORE_VERT,
                    items=[
                        ft.PopupMenuItem(
                            text="معرض الوسائط", icon=ft.Icons.PHOTO_LIBRARY_OUTLINED,
                            on_click=toggle_gallery,
                        ),
                        ft.PopupMenuItem(text="إبلاغ عن المستخدم", icon=ft.Icons.FLAG, on_click=toggle_report),
                        ft.PopupMenuItem(text="إزالة الصديق", icon=ft.Icons.PERSON_REMOVE, on_click=unfriend),
                        ft.PopupMenuItem(text="حظر المستخدم", icon=ft.Icons.BLOCK, on_click=block),
                    ],
                ),
            ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.padding.symmetric(horizontal=6, vertical=8),
            bgcolor=ft.Colors.SURFACE,
            border=ft.border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
        )

        pinned_bar = None
        if pinned_messages and account:
            latest_pinned = pinned_messages[-1]
            pinned_preview = self._message_text(latest_pinned["body"]).replace("\n", " ")
            if len(pinned_preview) > 70:
                pinned_preview = pinned_preview[:69] + "…"

            def unpin_latest(_):
                self.store.unpin_message(account, peer["id"], latest_pinned["id"])
                self.render()

            pinned_bar = ft.Container(
                ft.Row([
                    ft.Icon(ft.Icons.PUSH_PIN, size=16, color=theme.PRIMARY),
                    ft.Text(f"مثبتة: {pinned_preview}", size=11, expand=True, max_lines=1),
                    ft.IconButton(
                        ft.Icons.CLOSE, icon_size=16, tooltip="إلغاء تثبيت الرسالة",
                        on_click=unpin_latest,
                    ),
                ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.padding.only(left=12, right=4, top=2, bottom=2),
                bgcolor=ft.Colors.with_opacity(0.1, theme.PRIMARY),
                border=ft.border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
            )

        timer_bar = None
        if self.timer_panel_open:
            def timer_choice(value):
                async def handler(_):
                    await self._set_disappearing(peer, value)
                return handler

            timer_bar = ft.Container(
                ft.Column([
                    ft.Row([
                        ft.Icon(ft.Icons.TIMER_OUTLINED, size=18, color=ui.WARNING),
                        ft.Text("مؤقت الاختفاء", size=13, weight=ft.FontWeight.BOLD, expand=True),
                        ft.TextButton("إغلاق", on_click=toggle_timer),
                    ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ft.Text("تُحذف الرسائل الجديدة تلقائياً بعد المدة المختارة لدى الطرفين.",
                            size=11, color=ft.Colors.ON_SURFACE_VARIANT),
                    ft.Row([
                        ui.pill(
                            label, active=disappear_seconds == seconds,
                            icon=ft.Icons.TIMER_OUTLINED if seconds else ft.Icons.TIMER_OFF_OUTLINED,
                            on_click=timer_choice(seconds), accent=ui.WARNING,
                        )
                        for seconds, label in [
                            (0, "إيقاف"), (60, "دقيقة"), (3600, "ساعة"),
                            (86400, "يوم"), (604800, "أسبوع"),
                        ]
                    ], spacing=6, scroll=ft.ScrollMode.AUTO),
                ], spacing=8),
                padding=ft.padding.symmetric(horizontal=12, vertical=10),
                bgcolor=ft.Colors.SURFACE,
                border=ft.border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
            )

        self.message_list = ft.ListView(
            controls=bubbles, expand=True, spacing=8,
            padding=ft.padding.symmetric(horizontal=12, vertical=12),
            auto_scroll=self._near_bottom, on_scroll=messages_scrolled, on_scroll_interval=100,
        )
        self.jump_button = ft.FloatingActionButton(
            icon=ft.Icons.KEYBOARD_DOUBLE_ARROW_DOWN, mini=True,
            visible=not self._near_bottom, on_click=jump_latest,
            bgcolor=theme.PRIMARY, foreground_color="white",
        )
        messages_area = ft.Stack([
            self.message_list,
            ft.Container(self.jump_button, right=16, bottom=16),
        ], expand=True)

        search_bar = None
        if self.search_mode:
            search_field = ft.TextField(
                value=self.search_query, label="ابحث في المحادثة", expand=True, dense=True,
            )

            def apply_search(_):
                self.search_query = search_field.value or ""
                self.render()

            search_bar = ft.Container(
                ft.Row([
                    search_field,
                    ft.IconButton(ft.Icons.SEARCH, on_click=apply_search, tooltip="بحث"),
                    ft.IconButton(ft.Icons.CLOSE, on_click=self._toggle_search, tooltip="إغلاق البحث"),
                ], spacing=4),
                padding=ft.padding.symmetric(horizontal=8, vertical=6),
                bgcolor=ft.Colors.SURFACE,
                border=ft.border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
            )

        composer_children: list[ft.Control] = []
        if all_messages and not all_messages[-1]["outgoing"] and not self.draft and not self.recording:
            last_text = self._message_text(all_messages[-1]["body"])

            def fill_quick(value):
                def handler(_):
                    composer.value = value
                    self.draft = value
                    self.page.update()
                return handler

            composer_children.append(ft.Row([
                ft.Text("ردود سريعة", size=10, color=ft.Colors.ON_SURFACE_VARIANT),
                *[
                    ui.pill(suggestion, icon=ft.Icons.BOLT_OUTLINED, on_click=fill_quick(suggestion))
                    for suggestion in smart_replies(last_text)
                ],
            ], spacing=6, scroll=ft.ScrollMode.AUTO, vertical_alignment=ft.CrossAxisAlignment.CENTER))
        if self.recording:
            self.recording_label = ft.Text(
                f"جارٍ التسجيل… {self._format_duration(self.recording_elapsed * 1000)}",
                expand=True, size=12,
            )

            async def stop_voice(_):
                await self._stop_recording(peer)

            async def cancel_voice(_):
                await self._cancel_recording(_)

            composer_children.append(ft.Container(
                ft.Row([
                    ft.Icon(ft.Icons.MIC, color=ft.Colors.RED),
                    self.recording_label,
                    ft.IconButton(ft.Icons.STOP, on_click=stop_voice, tooltip="إيقاف وإرسال"),
                    ft.IconButton(ft.Icons.CLOSE, on_click=cancel_voice, tooltip="إلغاء التسجيل"),
                ], spacing=4),
                padding=8, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST, border_radius=14,
            ))
        else:
            self.recording_label = None
        selected = next(
            (message for message in all_messages if message["id"] == self.selected_message_id), None
        )
        if selected:
            selected_preview = self._message_text(selected["body"])
            if len(selected_preview) > 90:
                selected_preview = selected_preview[:89] + "…"

            def start_reply(_, item=selected):
                self.reply_to = {"id": item["id"], "preview": self._message_text(item["body"])[:120]}
                self.selected_message_id = None
                self.render()

            def copy_message(_, item=selected):
                text = self._message_text(item["body"])
                if hasattr(self.page, "set_clipboard"):
                    try:
                        self.page.set_clipboard(text)
                        self.notice("نُسخت الرسالة")
                    except Exception:
                        self.notice("تعذر النسخ")
                else:
                    self.notice("النسخ غير متاح في هذه البيئة")
                self.selected_message_id = None
                self.render()

            def delete_message(_, item=selected):
                if account:
                    self.store.delete_message(account, item["id"])
                self.selected_message_id = None
                self.reply_to = None if self.reply_to and self.reply_to["id"] == item["id"] else self.reply_to
                self.render()
                self.notice("حُذفت الرسالة محلياً")

            def cancel_select(_):
                self.selected_message_id = None
                self.render()

            pinned_now = selected["id"] in pinned_ids

            def toggle_pin(_, item=selected):
                if account:
                    if item["id"] in pinned_ids:
                        self.store.unpin_message(account, peer["id"], item["id"])
                    else:
                        self.store.pin_message(account, peer["id"], item["id"])
                self.selected_message_id = None
                self.render()

            def make_reaction(emoji, item=selected):
                async def handler(_):
                    async def action():
                        await self._send_reaction(peer, item["id"], emoji)
                    await self.perform(action)
                return handler

            composer_children.append(ft.Container(
                ft.Column([
                    ft.Row([
                        ft.Text(f"رسالة محددة: {selected_preview}", expand=True, size=12, max_lines=1),
                        ft.IconButton(
                            ft.Icons.PUSH_PIN if pinned_now else ft.Icons.PUSH_PIN_OUTLINED,
                            on_click=toggle_pin,
                            tooltip="إلغاء التثبيت" if pinned_now else "تثبيت الرسالة",
                        ),
                        ft.IconButton(ft.Icons.REPLY, on_click=start_reply, tooltip="رد"),
                        ft.IconButton(ft.Icons.CONTENT_COPY, on_click=copy_message, tooltip="نسخ"),
                        ft.IconButton(ft.Icons.DELETE_OUTLINE, on_click=delete_message, tooltip="حذف محلياً"),
                        ft.IconButton(ft.Icons.CLOSE, on_click=cancel_select, tooltip="إلغاء"),
                    ], spacing=2),
                    ft.Row([
                        ft.Text("تفاعل سريع", size=10, color=ft.Colors.ON_SURFACE_VARIANT),
                        *[
                            ft.TextButton(emoji, on_click=make_reaction(emoji))
                            for emoji in ("❤️", "😂", "👍", "🔥", "😮")
                        ],
                    ], spacing=2, wrap=True),
                ], spacing=2, tight=True),
                padding=8, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST, border_radius=14,
            ))
        if self.reply_to:
            def cancel_reply(_):
                self.reply_to = None
                self.render()

            composer_children.append(ft.Container(
                ft.Row([
                    ft.Icon(ft.Icons.REPLY, size=16, color=ft.Colors.GREEN),
                    ft.Text(f"رداً على: {self.reply_to['preview']}", expand=True, size=12, max_lines=1),
                    ft.IconButton(ft.Icons.CLOSE, on_click=cancel_reply, tooltip="إلغاء الرد"),
                ], spacing=4),
                padding=8, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST, border_radius=14,
            ))
        if self.report_mode:
            composer_children.append(ft.Container(
                ft.Column([
                    ft.Row([
                        ft.Text("الإبلاغ عن المستخدم", weight=ft.FontWeight.BOLD, expand=True),
                        ft.IconButton(ft.Icons.CLOSE, on_click=toggle_report),
                    ]),
                    reason,
                    ft.Row([ft.FilledButton("إرسال البلاغ", on_click=report)]),
                ], spacing=6),
                padding=12, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST, border_radius=16,
            ))
        async def start_voice(_):
            await self._start_recording(peer)

        composer_children.append(ft.Row([
            ft.IconButton(ft.Icons.MIC, on_click=start_voice, tooltip="تسجيل رسالة صوتية"),
            ft.IconButton(ft.Icons.ATTACH_FILE, on_click=pick_media, tooltip="إرفاق ملفات مشفرة (متعدد)"),
            composer,
            ft.IconButton(ft.Icons.SEND_ROUNDED, on_click=send, bgcolor=theme.PRIMARY,
                          icon_color="white", tooltip="إرسال"),
        ], vertical_alignment=ft.CrossAxisAlignment.END, spacing=4))
        composer_panel = ft.Container(
            ft.Column(composer_children, spacing=8, tight=True),
            padding=ft.padding.only(left=8, right=8, top=8, bottom=8),
            bgcolor=ft.Colors.SURFACE,
            border=ft.border.only(top=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
        )
        if self.media_gallery_open:
            gallery_items: list[ft.Control] = []
            for message in all_messages:
                media = self._media_descriptor(message["body"])
                if not media:
                    continue
                gallery_items.append(ft.Container(
                    ft.Column([
                        *self._media_controls(media),
                        ft.Text(self._short_time(message["created_at"]), size=9,
                                color=ft.Colors.ON_SURFACE_VARIANT),
                    ], spacing=6),
                    padding=12, border_radius=18,
                    bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                    border=ft.border.all(1, ft.Colors.with_opacity(0.28, ft.Colors.OUTLINE_VARIANT)),
                ))

            def close_gallery(_):
                self.media_gallery_open = False
                self.render()

            gallery_panel = ft.Container(
                ft.Column([
                    ft.Container(
                        ft.Row([
                            ft.IconButton(
                                ft.Icons.ARROW_BACK, on_click=close_gallery, tooltip="العودة للمحادثة",
                            ),
                            ft.Column([
                                ft.Text("معرض الوسائط", size=18, weight=ft.FontWeight.BOLD),
                                ft.Text(f"{len(gallery_items)} عنصر مشفّر في هذه المحادثة", size=11,
                                        color=ft.Colors.ON_SURFACE_VARIANT),
                            ], spacing=0, expand=True),
                            ft.Icon(ft.Icons.LOCK_OUTLINE, size=16, color="#22C55E"),
                        ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                        padding=ft.padding.symmetric(horizontal=6, vertical=6),
                        bgcolor=ft.Colors.SURFACE,
                    ),
                    ft.ListView(
                        controls=gallery_items or [ui.empty_state(
                            ft.Icons.PHOTO_LIBRARY_OUTLINED, "لا توجد وسائط بعد",
                            "الصور والتسجيلات الصوتية المشفرة في هذه المحادثة ستظهر هنا.",
                        )],
                        expand=True, spacing=10,
                        padding=ft.padding.symmetric(horizontal=12, vertical=10),
                    ),
                ], expand=True, spacing=0),
                expand=True,
            )
            return ft.Column([header, gallery_panel], expand=True, spacing=0)

        sections: list[ft.Control] = [header]
        if timer_bar is not None:
            sections.append(timer_bar)
        if pinned_bar is not None:
            sections.append(pinned_bar)
        if search_bar is not None:
            sections.append(search_bar)
        sections.extend([messages_area, composer_panel])
        return ft.Column(sections, expand=True, spacing=0)

    def back_chats(self, _):
        self.peer = None
        self.draft = ""
        self.typing_peer_id = ""
        self.report_mode = False
        self._near_bottom = True
        self.reply_to = None
        self.selected_message_id = None
        self.search_mode = False
        self.search_query = ""
        self.media_gallery_open = False
        self.timer_panel_open = False
        self.render()

    def show_notes(self, _):
        self.content.controls.clear()
        field = ft.TextField(label="ملاحظة لنفسك", multiline=True, max_length=4000)

        def save(_):
            try:
                self.store.save_note(field.value or "")
                self.show_notes(None)
            except ValueError as exc:
                self.notice(str(exc))

        self.content.controls.extend([
            ui.page_header(
                "الرسائل المحفوظة",
                "ملاحظات خاصة بك محفوظة على هذا الجهاز",
                actions=[ft.TextButton("العودة", icon=ft.Icons.ARROW_BACK, on_click=self.back_chats)],
            ),
            field,
            ft.Row([ft.FilledButton("حفظ محلياً", icon=ft.Icons.BOOKMARK_ADD_OUTLINED, on_click=save)]),
        ])
        notes = self.store.notes()
        if not notes:
            self.content.controls.append(ui.empty_state(
                ft.Icons.BOOKMARK_BORDER, "لا ملاحظات محفوظة",
                "احفظ أفكاراً أو رسائل مهمة لتجدها لاحقاً على جهازك فقط.",
            ))
        for note in notes:
            self.content.controls.append(self.card(note["body"], note["created_at"][:16], ft.Icons.BOOKMARK))
        self.page.update()

    @staticmethod
    def _story_parsed(story: dict) -> tuple[str, int]:
        body = str(story.get("body") or "")
        try:
            data = json.loads(body)
            if isinstance(data, dict) and data.get("kind") == "story" and isinstance(data.get("text"), str):
                return data["text"], int(data.get("bg", 0)) % len(STORY_BACKGROUNDS)
        except (TypeError, ValueError):
            pass
        index = sum(ord(char) for char in str(story.get("id", ""))) % len(STORY_BACKGROUNDS)
        return body, index

    @staticmethod
    def _story_remaining(value: str) -> str:
        try:
            expires = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return ""
        seconds = (expires - datetime.now(timezone.utc)).total_seconds()
        if seconds <= 0:
            return "انتهت"
        if seconds >= 3600:
            return f"تنتهي بعد {int(seconds // 3600)} س"
        return f"تنتهي بعد {max(1, int(seconds // 60))} د"

    def _story_groups(self) -> list[dict]:
        groups: dict[str, dict] = {}
        for story in self.stories:
            author_id = str(story["author_id"])
            group = groups.setdefault(author_id, {
                "author_id": author_id,
                "display_name": story["display_name"],
                "stories": [],
            })
            group["stories"].append(story)
        return list(groups.values())

    async def _record_story_view(self, story_id: str):
        try:
            await self.api.rpc("mark_story_view", sid=story_id)
        except CloudError:
            pass

    async def _load_story_stats(self):
        if not self.api.user_id:
            return
        try:
            rows = await self.api.rpc("my_story_stats")
        except CloudError:
            return
        self.story_stats = {str(row["story_id"]): row for row in (rows or [])}
        if self.story_author_id:
            self.render()

    async def _send_story_reply(self, story: dict, group: dict, text: str):
        account = self.api.user_id
        if not account:
            raise ValueError("سجّل الدخول أولاً")
        contact = next((c for c in self.contacts if c["id"] == group["author_id"]), None)
        if not contact:
            raise ValueError("أضف صاحب الحالة كصديق للرد")
        preview, _ = self._story_parsed(story)
        descriptor = json.dumps({
            "kind": "reply",
            "text": text,
            "story_id": str(story["id"]),
            "story_preview": preview[:200],
        }, ensure_ascii=False)
        message_id = self.store.queue(account, contact["id"], descriptor)
        await self.api.sync(self.store)
        try:
            await self.api.rpc("record_story_reply", sid=story["id"], mid=message_id)
        except CloudError:
            pass
        self.notice("أُرسل ردك على الحالة")

    def _story_mark_viewed(self, story: dict):
        account = self.api.user_id
        if not account:
            return
        story_id = str(story["id"])
        was_viewed = story_id in self.store.viewed_story_ids(account)
        self.store.mark_story_viewed(account, story_id)
        if not was_viewed and str(story.get("author_id")) != account and hasattr(self.page, "run_task"):
            self.page.run_task(self._record_story_view, story_id)

    def _open_story_viewer(self, author_id: str):
        group = next((g for g in self._story_groups() if g["author_id"] == author_id), None)
        if not group:
            return
        self.story_composer_open = False
        self.show_search = False
        self.show_notifications = False
        self.story_author_id = author_id
        self.story_index = 0
        self._story_mark_viewed(group["stories"][0])
        self.render()
        if author_id == self.api.user_id and hasattr(self.page, "run_task"):
            self.page.run_task(self._load_story_stats)

    def _story_prev(self, _):
        group = next((g for g in self._story_groups() if g["author_id"] == self.story_author_id), None)
        if not group:
            self.story_author_id = ""
            self.render()
            return
        if self.story_index > 0:
            self.story_index -= 1
        self._story_mark_viewed(group["stories"][self.story_index])
        self.render()

    def _story_next(self, _):
        group = next((g for g in self._story_groups() if g["author_id"] == self.story_author_id), None)
        if not group:
            self.story_author_id = ""
            self.render()
            return
        if self.story_index + 1 < len(group["stories"]):
            self.story_index += 1
            self._story_mark_viewed(group["stories"][self.story_index])
        else:
            self.story_author_id = ""
        self.render()

    def _close_story(self, _):
        self.story_author_id = ""
        self.render()

    def _reply_story(self, author_id: str):
        contact = next((c for c in self.contacts if c["id"] == author_id), None)
        if not contact:
            self.notice("أضف صاحب الحالة كصديق للرد")
            return
        self.story_author_id = ""
        self.story_composer_open = False
        self._open_conversation(contact)
        account = self.api.user_id
        self.draft = "رداً على حالتك: "
        if account:
            self.store.save_draft(account, contact["id"], self.draft)
        self.render()

    async def _delete_story(self, story: dict):
        async def action():
            await self.api.rpc("delete_story", story_id=story["id"])
            self.story_author_id = ""
            await self.refresh_data()
            self.notice("حُذفت حالتك")
        await self.perform(action)

    def _story_ring(self, name: str, subtitle: str, gradient: list[str],
                    on_click, unviewed: bool = True) -> ft.Control:
        return ft.Column([
            ft.Container(
                ft.Container(
                    self._avatar(name),
                    width=58, height=58, alignment=ft.alignment.center,
                ),
                width=64, height=64, alignment=ft.alignment.center, border_radius=32,
                gradient=ft.LinearGradient(colors=gradient if unviewed else ["#64748B", "#94A3B8"]),
                padding=3, on_click=on_click,
            ),
            ft.Text(name, size=11, max_lines=1, width=72, text_align=ft.TextAlign.CENTER),
            ft.Text(subtitle, size=9, color=ft.Colors.GREY_500),
        ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=3)

    def story_view(self):
        self.content.scroll = None
        self.content.spacing = 0
        if hasattr(self, "content_container"):
            self.content_container.padding = 0
        account = self.api.user_id
        header = ui.page_header(
            "الحالات",
            "لحظات تختفي تلقائياً بعد 24 ساعة",
            actions=[
                ft.IconButton(ft.Icons.ADD_CIRCLE_OUTLINE, tooltip="إضافة حالة",
                              on_click=lambda _: self._open_story_composer()),
                ft.IconButton(ft.Icons.REFRESH, on_click=self.refresh_click, tooltip="تحديث"),
            ],
        )
        if not account:
            self.content.controls.append(ft.Column([
                header,
                ft.Container(ui.empty_state(
                    ft.Icons.AUTO_AWESOME, "سجّل الدخول لمشاهدة الحالات",
                    "تظهر حالات أصدقائك المقبولين فقط وتنتهي بعد 24 ساعة.",
                    ft.FilledButton("تسجيل الدخول", icon=ft.Icons.LOGIN, on_click=self.go_account),
                ), padding=16),
            ], expand=True, spacing=0))
            return
        groups = self._story_groups()
        my_group = next((g for g in groups if g["author_id"] == account), None)
        others = [g for g in groups if g["author_id"] != account]
        viewed = self.store.viewed_story_ids(account)
        others.sort(key=lambda g: 0 if any(str(s["id"]) not in viewed for s in g["stories"]) else 1)
        rings: list[ft.Control] = []
        my_subtitle = f"{len(my_group['stories'])} حالة" if my_group else "أضف حالة"

        def my_click(_):
            if my_group:
                self._open_story_viewer(account)
            else:
                self._open_story_composer()

        rings.append(self._story_ring("حالتي", my_subtitle, [theme.PRIMARY, theme.PURPLE], my_click, True))
        for group in others:
            unviewed = any(str(s["id"]) not in viewed for s in group["stories"])
            rings.append(self._story_ring(
                group["display_name"], f"{len(group['stories'])} حالة",
                [theme.PRIMARY, theme.PURPLE],
                lambda _, author=group["author_id"]: self._open_story_viewer(author),
                unviewed,
            ))
        tray = ft.Container(
            ft.Row(rings, spacing=12, scroll=ft.ScrollMode.AUTO),
            padding=ft.padding.symmetric(horizontal=12, vertical=10),
            bgcolor=ft.Colors.SURFACE,
            border=ft.border.only(bottom=ft.BorderSide(1, ft.Colors.OUTLINE_VARIANT)),
        )
        body_items: list[ft.Control] = []
        if self.story_composer_open:
            bg_colors = STORY_BACKGROUNDS[self.story_bg % len(STORY_BACKGROUNDS)]
            preview_text = self.story_draft.strip() or "اكتب حالتك…"
            preview = ft.Container(
                ft.Text(preview_text, size=22, color="white", weight=ft.FontWeight.BOLD,
                        text_align=ft.TextAlign.CENTER),
                height=180, alignment=ft.alignment.center, padding=20, border_radius=22,
                gradient=ft.LinearGradient(colors=bg_colors),
            )
            draft_field = ft.TextField(
                label="نص الحالة", multiline=True, max_length=640, value=self.story_draft,
            )

            def keep_story_draft(event):
                self.story_draft = draft_field.value or ""
                preview.content.value = self.story_draft.strip() or "اكتب حالتك…"
                self.page.update()

            draft_field.on_change = keep_story_draft
            bg_chips = ft.Row([
                ft.Container(
                    width=42, height=42, border_radius=21,
                    gradient=ft.LinearGradient(colors=colors),
                    border=ft.border.all(3, "white") if index == self.story_bg else None,
                    on_click=lambda _, value=index: self._set_story_bg(value),
                )
                for index, colors in enumerate(STORY_BACKGROUNDS)
            ], spacing=8)

            async def publish(_):
                async def action():
                    text = (draft_field.value or self.story_draft or "").strip()
                    if not text:
                        raise ValueError("اكتب نص الحالة أولاً")
                    payload = json.dumps(
                        {"kind": "story", "text": text, "bg": self.story_bg},
                        ensure_ascii=False,
                    )
                    await self.api.rpc("publish_story", message_body=payload)
                    self.story_draft = ""
                    self.story_bg = 0
                    self.story_composer_open = False
                    await self.refresh_data()
                    self.notice("نُشرت حالتك لمدة 24 ساعة")
                await self.perform(action)

            body_items.append(self.card(
                "حالة جديدة", "تظهر للأصدقاء المقبولين فقط وتنتهي بعد 24 ساعة.",
                ft.Icons.AUTO_AWESOME, [
                    preview, draft_field, bg_chips,
                    ft.Row([
                        ft.FilledButton("نشر الحالة", on_click=publish),
                        ft.TextButton("إلغاء", on_click=lambda _: self._close_composer()),
                    ]),
                ],
            ))
        elif self.story_author_id:
            group = next((g for g in groups if g["author_id"] == self.story_author_id), None)
            if not group:
                self.story_author_id = ""
                body_items.append(ft.Text("انتهت هذه الحالة", color=ft.Colors.GREY_400))
            else:
                stories = group["stories"]
                self.story_index = min(self.story_index, len(stories) - 1)
                story = stories[self.story_index]
                text, bg_index = self._story_parsed(story)
                colors = STORY_BACKGROUNDS[bg_index]
                progress = ft.Row([
                    ft.Container(
                        height=4, expand=True, border_radius=2,
                        bgcolor="white" if index <= self.story_index else "#55FFFFFF",
                    )
                    for index in range(len(stories))
                ], spacing=4)
                is_mine = group["author_id"] == account
                actions = [
                    ft.IconButton(ft.Icons.ARROW_BACK, on_click=self._story_prev, tooltip="السابق"),
                    ft.IconButton(ft.Icons.ARROW_FORWARD, on_click=self._story_next, tooltip="التالي"),
                ]
                if is_mine:
                    actions.append(ft.TextButton(
                        "حذف الحالة", on_click=lambda _, item=story: self._delete_story(item),
                    ))
                actions.append(ft.IconButton(ft.Icons.CLOSE, on_click=self._close_story, tooltip="إغلاق"))
                header_extra = []
                if is_mine:
                    stats = self.story_stats.get(str(story["id"]), {})
                    header_extra.append(ft.Text(
                        f"👁 {int(stats.get('views', 0))} مشاهدة • 💬 {int(stats.get('replies', 0))} رد",
                        size=10, color="#E2E8F0",
                    ))
                viewer_children = [
                    progress,
                    ft.Row([
                        self._avatar(group["display_name"]),
                        ft.Column([
                            ft.Text(group["display_name"], weight=ft.FontWeight.BOLD, color="white"),
                            ft.Text(self._story_remaining(story.get("expires_at", "")),
                                    size=10, color="#E2E8F0"),
                            *header_extra,
                        ], expand=True, spacing=0),
                    ], spacing=8),
                    ft.Container(
                        ft.Text(text, size=22, color="white", weight=ft.FontWeight.BOLD,
                                selectable=True, text_align=ft.TextAlign.CENTER),
                        expand=True, alignment=ft.alignment.center, padding=16,
                    ),
                ]
                if not is_mine:
                    reply_field = ft.TextField(
                        hint_text="اكتب رداً على الحالة…", expand=True, dense=True,
                        max_length=1000, border_radius=22, filled=True,
                    )

                    async def send_reply(_):
                        async def action():
                            value = (reply_field.value or "").strip()
                            if not value:
                                raise ValueError("اكتب رداً أولاً")
                            await self._send_story_reply(story, group, value)
                            reply_field.value = ""
                            self.page.update()
                        await self.perform(action)

                    def quick_reaction(value: str):
                        async def handler(_):
                            async def action():
                                await self._send_story_reply(story, group, value)
                            await self.perform(action)
                        return handler

                    viewer_children.append(ft.Row([
                        ft.TextButton("❤️", on_click=quick_reaction("❤️")),
                        ft.TextButton("😂", on_click=quick_reaction("😂")),
                        ft.TextButton("👏", on_click=quick_reaction("👏")),
                        ft.TextButton("🔥", on_click=quick_reaction("🔥")),
                    ], alignment=ft.MainAxisAlignment.CENTER, spacing=4))
                    viewer_children.append(ft.Row([
                        reply_field,
                        ft.IconButton(ft.Icons.SEND_ROUNDED, on_click=send_reply,
                                      bgcolor=theme.PRIMARY, icon_color="white", tooltip="إرسال الرد"),
                    ], vertical_alignment=ft.CrossAxisAlignment.END, spacing=4))
                viewer_children.append(ft.Row(actions, alignment=ft.MainAxisAlignment.CENTER, spacing=4))
                body_items.append(ft.Container(
                    ft.Column(viewer_children, expand=True, spacing=10),
                    height=500 if not is_mine else 420, padding=18, border_radius=24,
                    gradient=ft.LinearGradient(colors=colors),
                    shadow=ft.BoxShadow(blur_radius=18, color="#33000000"),
                ))
        else:
            if my_group:
                body_items.append(ft.Text("حالاتي", size=14, weight=ft.FontWeight.BOLD,
                                          color=ft.Colors.GREY_400))
                for story in my_group["stories"]:
                    text, _ = self._story_parsed(story)
                    body_items.append(self.card(
                        "حالتي", text[:140], ft.Icons.AUTO_AWESOME,
                        [ft.Row([
                            ft.TextButton("عرض", on_click=lambda _, a=account: self._open_story_viewer(a)),
                            ft.TextButton("حذف", on_click=lambda _, s=story: self._delete_story(s)),
                        ])],
                    ))
            if others:
                body_items.append(ft.Text("حالات الأصدقاء", size=14, weight=ft.FontWeight.BOLD,
                                          color=ft.Colors.GREY_400))
                for group in others:
                    first = group["stories"][0]
                    text, _ = self._story_parsed(first)
                    unviewed = any(str(s["id"]) not in viewed for s in group["stories"])
                    body_items.append(self.card(
                        group["display_name"],
                        ("جديدة • " if unviewed else "") + text[:140],
                        ft.Icons.CIRCLE_OUTLINED,
                        [ft.Row([
                            ft.TextButton("عرض الحالة", on_click=lambda _, a=group["author_id"]:
                                          self._open_story_viewer(a)),
                            ft.Text(self._story_remaining(first.get("expires_at", "")), size=10),
                        ])],
                    ))
            if not my_group and not others:
                body_items.append(ui.empty_state(
                    ft.Icons.AUTO_AWESOME_OUTLINED, "لا توجد حالات نشطة الآن",
                    "شارك أول لحظة مع أصدقائك؛ ستختفي تلقائياً بعد 24 ساعة.",
                    ft.FilledTonalButton(
                        "إضافة حالة", icon=ft.Icons.ADD_CIRCLE_OUTLINE,
                        on_click=lambda _: self._open_story_composer(),
                    ),
                ))
        body = ft.ListView(
            controls=body_items, expand=True, spacing=10,
            padding=ft.padding.symmetric(horizontal=12, vertical=10),
        )
        self.content.controls.append(ft.Column([header, tray, body], expand=True, spacing=0))

    def _open_story_composer(self):
        self.story_author_id = ""
        self.story_composer_open = True
        self.render()

    def _close_composer(self):
        self.story_composer_open = False
        self.render()

    def _set_story_bg(self, value: int):
        self.story_bg = value
        self.render()

    def fly_view(self):
        self._fly_card()
        self.content.controls.append(self.card(
            "جواز سفرك",
            f"رحلاتك: {self.passport.get('trips', 0)} • أشخاص جدد: {self.passport.get('partners', 0)}",
            ft.Icons.PUBLIC,
        ))
        if self.trip_history:
            rows = []
            for trip in self.trip_history[:8]:
                code = trip.get("country_code", "")
                rows.append(ft.Row([
                    ft.Text(country_flag(code), size=18),
                    ft.Column([
                        ft.Text(trip.get("display_name") or "رفيق رحلة", size=13, weight=ft.FontWeight.BOLD),
                        ft.Text(f"إلى {trip.get('destination') or 'وجهة غير محددة'}", size=10, color=ft.Colors.GREY_400),
                    ], spacing=0, expand=True),
                    ft.Text(str(trip.get("created_at", ""))[:10], size=10, color=ft.Colors.GREY_400),
                ], spacing=8))
            self.content.controls.append(self.card(
                "سجل الرحلات", "آخر الرفاق الذين وصلت إليهم عبر Nano Fly.",
                ft.Icons.HISTORY, [ft.Column(rows, spacing=8)],
            ))

    def ocean_view(self):
        self._ocean_card()

    @staticmethod
    def _map_land(left, top, width, height, color, angle=0):
        return ft.Container(
            width=width, height=height, left=left, top=top, bgcolor=color,
            border_radius=min(width, height) * 0.45,
            rotate=ft.Rotate(angle) if angle else None,
            shadow=ft.BoxShadow(blur_radius=12, color="#44000000"),
        )

    def _map_zoom(self, key: str, factor: float):
        state = self._map_states.setdefault(key, {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0})
        old = state["zoom"]
        new = max(1.0, min(4.0, old * factor))
        if new == old:
            return
        cx, cy = MAP_WIDTH / 2, MAP_HEIGHT / 2
        content_x = (cx - state["pan_x"]) / old
        content_y = (cy - state["pan_y"]) / old
        state["zoom"] = new
        state["pan_x"] = cx - content_x * new
        state["pan_y"] = cy - content_y * new
        self._clamp_map(key)
        self.render()

    def _map_pan(self, key: str, dx: float, dy: float):
        state = self._map_states.setdefault(key, {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0})
        state["pan_x"] += dx
        state["pan_y"] += dy
        self._clamp_map(key)
        self.render()

    def _clamp_map(self, key: str):
        state = self._map_states[key]
        zoom = state["zoom"]
        state["pan_x"] = min(0.0, max(MAP_WIDTH - MAP_WIDTH * zoom, state["pan_x"]))
        state["pan_y"] = min(0.0, max(MAP_HEIGHT - MAP_HEIGHT * zoom, state["pan_y"]))

    def _map_reset(self, key: str):
        self._map_states[key] = {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0}
        self.render()

    def _real_map(self, key: str, markers: list[dict], route=None, zoom: int = 2):
        state = self._map_states.setdefault(key, {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0})
        z = state["zoom"]
        width, height = MAP_WIDTH * z, MAP_HEIGHT * z
        layer: list[ft.Control] = [ft.Image(
            src="world_map.png", width=width, height=height,
            left=state["pan_x"], top=state["pan_y"], fit=ft.ImageFit.FILL,
        )]
        if route and len(route) > 1:
            for start, end in zip(route, route[1:], strict=False):
                for step in range(12):
                    p1 = step / 12
                    lat = start[0] + (end[0] - start[0]) * p1
                    lon = start[1] + (end[1] - start[1]) * p1
                    x = ((lon + 180) / 360) * MAP_WIDTH * z + state["pan_x"]
                    y = ((90 - lat) / 180) * MAP_HEIGHT * z + state["pan_y"]
                    layer.append(ft.Container(width=4, height=4, border_radius=2,
                                              bgcolor="#FBBF24", left=x - 2, top=y - 2))
        for marker in markers:
            x = ((float(marker.get("lon", 0)) + 180) / 360) * MAP_WIDTH * z + state["pan_x"]
            y = ((90 - float(marker.get("lat", 0))) / 180) * MAP_HEIGHT * z + state["pan_y"]
            label = str(marker.get("label", ""))
            layer.append(ft.Container(
                ft.Text("📍", size=15),
                left=x - 9, top=y - 14, tooltip=label,
            ))
        viewport = ft.Container(
            ft.Stack(controls=layer, width=MAP_WIDTH, height=MAP_HEIGHT),
            width=MAP_WIDTH, height=MAP_HEIGHT, border_radius=18,
            clip_behavior=ft.ClipBehavior.HARD_EDGE, bgcolor="#0C4A6E",
            shadow=ft.BoxShadow(blur_radius=14, color="#22000000"),
        )
        controls = ft.Row([
            ft.IconButton(ft.Icons.ADD, tooltip="تكبير", on_click=lambda _: self._map_zoom(key, 1.5)),
            ft.IconButton(ft.Icons.REMOVE, tooltip="تصغير", on_click=lambda _: self._map_zoom(key, 1 / 1.5)),
            ft.IconButton(ft.Icons.RESTART_ALT, tooltip="إعادة ضبط", on_click=lambda _: self._map_reset(key)),
            ft.IconButton(ft.Icons.ARROW_BACK, tooltip="يسار", on_click=lambda _: self._map_pan(key, 70, 0)),
            ft.IconButton(ft.Icons.ARROW_FORWARD, tooltip="يمين", on_click=lambda _: self._map_pan(key, -70, 0)),
            ft.IconButton(ft.Icons.KEYBOARD_ARROW_UP, tooltip="أعلى", on_click=lambda _: self._map_pan(key, 0, 50)),
            ft.IconButton(ft.Icons.KEYBOARD_ARROW_DOWN, tooltip="أسفل", on_click=lambda _: self._map_pan(key, 0, -50)),
        ], spacing=0, wrap=True, alignment=ft.MainAxisAlignment.CENTER)
        return ft.Column([viewport, controls], spacing=4, horizontal_alignment=ft.CrossAxisAlignment.CENTER)

    def _fly_real_map(self):
        code = (self.profile.get("country_code") or "").upper()
        start = COUNTRY_COORDS.get(code, (20.0, 0.0))
        dest = CONTINENT_COORDS.get(self.fly_destination, (20.0, 0.0))
        markers = [
            {"lat": start[0], "lon": start[1], "label": f"الانطلاق: {self._country_label()}", "color": "#22C55E"},
            {"lat": dest[0], "lon": dest[1], "label": f"الوجهة: {self.fly_destination}", "color": "#F59E0B"},
        ]
        return self._real_map("fly", markers, route=[start, dest])

    def _ocean_real_map(self):
        markers = []
        code = (self.profile.get("country_code") or "").upper()
        base = COUNTRY_COORDS.get(code, (20.0, 0.0))
        account = self.api.user_id
        if account and not self.key_error:
            for index, item in enumerate(self.store.bottles(account)[:8]):
                if item.get("body") == LOCAL_DECRYPT_FAILED:
                    continue
                markers.append({
                    "lat": base[0] + (index % 3 - 1) * 2.0,
                    "lon": base[1] + (index % 4 - 1.5) * 3.0,
                    "label": "عبوتك: " + bottle_text(item.get("body", ""))[:40], "color": "#F59E0B",
                })
        if self.bottle:
            bcode = (self.bottle.get("author_country_code") or self.bottle.get("origin_country_code") or "").upper()
            pos = COUNTRY_COORDS.get(bcode, (base[0] + 5, base[1] + 5))
            markers.append({
                "lat": pos[0], "lon": pos[1],
                "label": "رسالة من البحر: " + bottle_text(self.bottle.get("body", ""))[:40], "color": "#38BDF8",
            })
        if not markers:
            markers = [{"lat": base[0], "lon": base[1], "label": "بحرك الهادئ", "color": "#38BDF8"}]
        return self._real_map("ocean", markers, zoom=3)

    def _fly_map(self):
        departure = city_by_name(self.fly_departure)
        destination = city_by_name(self.fly_destination)
        start_x, start_y = departure["x"] * MAP_WIDTH, departure["y"] * MAP_HEIGHT
        end_x, end_y = destination["x"] * MAP_WIDTH, destination["y"] * MAP_HEIGHT
        controls = [
            ft.Container(width=MAP_WIDTH, height=MAP_HEIGHT,
                         gradient=ft.LinearGradient(colors=["#0C4A6E", "#0E7490", "#115E59"])),
        ]
        for step in range(1, 4):
            controls.append(ft.Container(width=MAP_WIDTH, height=1, left=0,
                                         top=step * MAP_HEIGHT / 4, bgcolor="#22FFFFFF"))
            controls.append(ft.Container(width=1, height=MAP_HEIGHT, left=step * MAP_WIDTH / 4,
                                         top=0, bgcolor="#22FFFFFF"))
        controls.extend([
            self._map_land(28, 46, 92, 58, "#0F766E", -0.22),
            self._map_land(62, 112, 48, 76, "#15803D", 0.25),
            self._map_land(166, 48, 58, 36, "#0D9488", -0.12),
            self._map_land(172, 92, 66, 78, "#166534", 0.18),
            self._map_land(232, 42, 106, 68, "#0F766E", -0.18),
            self._map_land(284, 150, 54, 32, "#15803D", 0.2),
            self._map_land(316, 176, 26, 18, "#166534", 0.1),
        ])
        same_continent = departure["name"] == destination["name"]
        if not same_continent:
            distance = math.hypot(end_x - start_x, end_y - start_y)
            mid_x, mid_y = (start_x + end_x) / 2, (start_y + end_y) / 2
            angle = math.atan2(end_y - start_y, end_x - start_x)
            controls.append(ft.Container(
                width=distance, height=2, bgcolor="#67E8F9", opacity=0.9,
                left=mid_x - distance / 2, top=mid_y - 1, rotate=ft.Rotate(angle),
            ))
        else:
            controls.append(ft.Container(
                width=42, height=42, border=ft.border.all(2, "#67E8F9"),
                border_radius=21, left=start_x - 21, top=start_y - 21,
            ))
        for city in FLY_CONTINENTS:
            is_departure = city["name"] == departure["name"]
            is_destination = city["name"] == destination["name"]
            color = "#FDE68A" if is_departure else ("#F472B6" if is_destination else "#E2E8F0")
            if is_departure and is_destination:
                icon = ft.Icons.FLIGHT_TAKEOFF
            else:
                icon = ft.Icons.HOME if is_departure else ft.Icons.LOCATION_ON

            def choose(_, name=city["name"]):
                self._choose_fly_destination(name)

            controls.append(ft.Container(
                ft.Icon(icon, size=14, color=color),
                width=22, height=22, alignment=ft.alignment.center,
                left=city["x"] * MAP_WIDTH - 11, top=city["y"] * MAP_HEIGHT - 11,
                tooltip=city["name"], on_click=choose,
            ))
            if is_departure or is_destination:
                controls.append(ft.Container(
                    ft.Text(city["name"], size=9, color=color, weight=ft.FontWeight.BOLD),
                    left=max(2, min(MAP_WIDTH - 90, city["x"] * MAP_WIDTH - 30)),
                    top=max(2, city["y"] * MAP_HEIGHT + 11),
                    width=90,
                ))
        route_text = (
            f"✈️ رحلة داخل {departure['name']}" if same_continent
            else f"✈️ {departure['name']} → {destination['name']}"
        )
        controls.append(ft.Container(
            ft.Text(route_text,
                    size=11, color="white", weight=ft.FontWeight.BOLD),
            left=10, top=10, padding=ft.padding.symmetric(horizontal=10, vertical=5),
            bgcolor="#55000000", border_radius=12,
        ))
        x, y = route_point(departure, destination, self.fly_progress)
        plane = ft.Container(
            ft.Icon(ft.Icons.FLIGHT, size=20, color="white"),
            width=34, height=34, alignment=ft.alignment.center, border_radius=17,
            gradient=ft.LinearGradient(colors=[theme.PURPLE, theme.BLUE]),
            shadow=ft.BoxShadow(blur_radius=14, color="#66000000"),
            left=x * MAP_WIDTH - 17, top=y * MAP_HEIGHT - 17,
        )
        self._fly_plane = plane
        controls.append(plane)
        return ft.Container(
            ft.Stack(controls=controls, width=MAP_WIDTH, height=MAP_HEIGHT),
            border_radius=24, clip_behavior=ft.ClipBehavior.HARD_EDGE,
            shadow=ft.BoxShadow(blur_radius=18, color="#22000000"),
            alignment=ft.alignment.center,
        )

    def _fly_card(self):
        if not self.api.user_id:
            self.content.controls.append(self.card(
                "Nano Fly", "سجّل الدخول للانطلاق في رحلة ثقافية بين القارات.",
                ft.Icons.FLIGHT_TAKEOFF,
                [self._fly_real_map(), ft.Row([ft.FilledButton("تسجيل الدخول", on_click=self.go_account)],
                                     alignment=ft.MainAxisAlignment.CENTER)],
            ))
            return
        country_code = (self.profile.get("country_code") or "").upper()
        departure = ft.Container(
            ft.Row([
                ft.Text(country_flag(country_code), size=26),
                ft.Column([
                    ft.Text("نقطة الانطلاق", size=11, color=ft.Colors.GREY_400),
                    ft.Text(self._country_label(), size=15, weight=ft.FontWeight.BOLD),
                ], spacing=0, expand=True),
                ft.TextButton("تغيير الدولة", on_click=self.go_account),
            ], spacing=8),
            padding=12, border_radius=14, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
        )
        language = ft.Dropdown(
            label="لغة التواصل", value=self.trip_language if self.trip_language in LANGUAGES else LANGUAGES[0],
            options=[ft.dropdown.Option(item) for item in LANGUAGES], expand=True,
        )
        interest = ft.Dropdown(
            label="الاهتمام (اختياري)", value=self.trip_interest if self.trip_interest in INTERESTS else "",
            options=[ft.dropdown.Option(item, text=item or "أي اهتمام") for item in INTERESTS], expand=True,
        )
        destination_chips = ft.Row([
            ui.pill(
                item["name"], active=item["name"] == self.fly_destination,
                icon=ft.Icons.LOCATION_ON_OUTLINED,
                on_click=lambda _, name=item["name"]: self._choose_fly_destination(name),
            )
            for item in FLY_CONTINENTS
        ], spacing=8, scroll=ft.ScrollMode.AUTO)

        async def start(_):
            async def action():
                self.fly_departure = country_name(country_code) or self.fly_departure
                self.store.set_setting("fly_departure", self.fly_departure)
                self.store.set_setting("fly_destination", self.fly_destination)
                self.trip_language = language.value or "العربية"
                self.trip_interest = interest.value or ""
                if not country_code:
                    self.notice("اختر دولتك من تبويب حسابي أولاً")
                    self.tab = 4
                    self.nav.selected_index = 4
                    self.render()
                    return
                self.trip_waiting = False
                self._trip_had_session = False
                self.fly_progress = 1.0
                self.render()
                await self._trip_begin()
            await self.perform(action)

        async def cancel(_):
            async def action():
                try:
                    await self.api.rpc("trip_cancel")
                except CloudError:
                    await self.api.rpc("cancel_trip")
                self.trip_waiting = False
                self._trip_had_session = False
                self.notice("أُلغيت الرحلة")
                self.render()
            await self.perform(action)

        controls = [
            departure,
            ft.Text("اختر قارة الوجهة", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.GREY_400),
            destination_chips,
            ft.Row([language, interest], spacing=10),
            ft.Text("خريطة العالم التفاعلية", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.GREY_400),
            self._fly_real_map(),
            ft.Text(f"من {self._country_label()} إلى {self.fly_destination} • لغة التواصل: {self.trip_language} • الدولة فقط دون موقع دقيق",
                    size=11),
            ft.Row([ft.FilledButton("ابدأ الرحلة", icon=ft.Icons.FLIGHT_TAKEOFF, on_click=start),
                    ft.TextButton("إلغاء الانتظار", on_click=cancel)]),
        ]
        subtitle = "اختر وجهتك ولغة التواصل؛ المطابقة ثنائية فورية وتُظهر دولة الطرف الآخر."
        if not country_code:
            subtitle = "حدّد دولتك من تبويب حسابي لتظهر لرفيق الرحلة وتُستخدم كنقطة انطلاق."
        elif self.trip_waiting:
            subtitle = f"ننتظر رفيق رحلة إلى {self.fly_destination} (لغة: {self.trip_language})..."
        self.content.controls.append(self.card("Nano Fly", subtitle, ft.Icons.FLIGHT_TAKEOFF, controls))

    async def _trip_begin(self):
        try:
            rows = await self.api.rpc(
                "trip_start", trip_language=self.trip_language,
                trip_interest=self.trip_interest, trip_destination=self.fly_destination,
            )
            self.trip_mode = "session"
        except CloudError:
            self.trip_mode = "legacy"
            rows = await self.api.rpc(
                "find_trip", trip_language=self.trip_language,
                trip_interest=self.trip_interest,
            )
        if rows:
            await self._trip_found(rows[0])
        else:
            self.trip_waiting = True
            self.notice("ننتظر رفيق رحلة مناسباً...")
            self.render()

    async def _trip_poll(self):
        if not self.trip_waiting:
            return
        if self.trip_mode == "session":
            rows = await self.api.rpc("trip_status")
            if rows:
                await self._trip_found(rows[0])
            elif self._trip_had_session:
                self._trip_had_session = False
                await self._trip_begin()
        else:
            rows = await self.api.rpc(
                "find_trip", trip_language=self.trip_language,
                trip_interest=self.trip_interest,
            )
            if rows:
                await self._trip_found(rows[0])

    def _choose_fly_destination(self, name: str):
        self.fly_destination = name
        self.store.set_setting("fly_destination", name)
        self.fly_progress = 0.0
        self.render()

    async def _animate_flight(self):
        start = city_by_name(self.fly_departure)
        end = city_by_name(self.fly_destination)
        for step in range(1, 25):
            progress = step / 24
            self.fly_progress = progress
            x, y = route_point(start, end, progress)
            if self._fly_plane is not None:
                self._fly_plane.left = x * MAP_WIDTH - 17
                self._fly_plane.top = y * MAP_HEIGHT - 17
                self.page.update()
            await asyncio.sleep(0.03)

    def _bottle_marker(self, label, x, y, on_click):
        return ft.Container(
            ft.Text("🍾", size=20),
            width=34, height=34, alignment=ft.alignment.center, border_radius=17,
            bgcolor="#33FFFFFF", left=x * MAP_WIDTH - 17, top=y * MAP_HEIGHT - 17,
            tooltip=label, on_click=on_click,
            shadow=ft.BoxShadow(blur_radius=10, color="#44000000"),
        )

    def _ocean_sea(self):
        controls = [
            ft.Container(width=MAP_WIDTH, height=MAP_HEIGHT,
                         gradient=ft.LinearGradient(colors=["#082F49", "#0E7490", "#115E59"])),
            ft.Container(width=54, height=54, left=272, top=18, border_radius=27,
                         bgcolor="#FDE68A", shadow=ft.BoxShadow(blur_radius=24, color="#66FDE68A")),
        ]
        waves = []
        for index, top in enumerate([118, 148, 174]):
            wave = ft.Container(
                height=95, width=MAP_WIDTH + 40, left=-20, top=top,
                border_radius=ft.border_radius.only(top_left=120, top_right=120),
                gradient=ft.LinearGradient(
                    colors=["#0E7490", "#0F766E"] if index % 2 == 0 else ["#155E75", "#0E7490"]
                ),
                opacity=0.88,
                offset=ft.Offset(0, 0.03 if index % 2 == 0 else -0.03),
                animate_offset=ft.Animation(1400, ft.AnimationCurve.EASE_IN_OUT),
            )
            waves.append(wave)
        self._wave_controls = waves
        controls.extend(waves)
        account = self.api.user_id
        own_bottles = [
            item for item in (self.store.bottles(account) if account and not self.key_error else [])
            if item.get("body") != LOCAL_DECRYPT_FAILED
        ]
        for index, bottle in enumerate(own_bottles[:8]):
            x, y = bottle_position(bottle["id"], index)

            def select(_, item=bottle):
                self.ocean_selected = item
                self.render()

            controls.append(self._bottle_marker("عبوتك العائمة", x, y, select))
        if self.bottle:
            x, y = bottle_position(str(self.bottle.get("id", "picked")), 99)

            def select_picked(_):
                self.ocean_selected = self.bottle
                self.render()

            controls.append(self._bottle_marker("رسالة من البحر", x, y, select_picked))
        if self.key_error:
            controls.append(ft.Container(ft.Text(
                "تعذر فك تشفير البيانات المحلية. استعد نسخة احتياطية من تبويب الحساب.",
                color=ft.Colors.AMBER_200, size=12,
            ), padding=8))
        if not own_bottles and not self.bottle:
            controls.append(ft.Container(
                ft.Text("ارمِ عبوة وستظهر هنا", color="#E0F2FE", size=12),
                left=0, top=MAP_HEIGHT - 42, width=MAP_WIDTH, alignment=ft.alignment.center,
            ))
        return ft.Container(
            ft.Stack(controls=controls, width=MAP_WIDTH, height=MAP_HEIGHT),
            border_radius=24, clip_behavior=ft.ClipBehavior.HARD_EDGE,
            shadow=ft.BoxShadow(blur_radius=18, color="#22000000"),
            alignment=ft.alignment.center,
        )

    async def _upload_bottle_media(
        self, file_path: str, name: str, caption: str, kind: str,
        duration_ms: int | None = None, cleanup_source: bool = False,
    ):
        account = self.api.user_id
        if not account:
            raise ValueError("سجّل الدخول أولاً")
        if not self.profile.get("country_code"):
            raise ValueError("اختر دولتك من تبويب حسابي أولاً")
        try:
            data = Path(file_path).read_bytes()
            if not data:
                raise ValueError("الملف فارغ")
            if len(data) > MAX_MEDIA_BYTES:
                raise ValueError("حجم الملف أكبر من 10 ميغابايت")
            media_id = str(uuid4())
            blob, key = encrypt_media(data)
            storage_path = f"{account}/{media_id}.bin"
            mime = self._media_mime(name)
            await self.api.upload_media(storage_path, blob)
            media_info = {
                "kind": "bottle_media", "text": caption.strip(), "id": media_id,
                "key": key, "path": storage_path, "name": name, "mime": mime,
                "size": len(data), "duration_ms": duration_ms,
            }
            body = json.dumps(media_info, ensure_ascii=False)
            bottle_id = await self.api.rpc(
                "throw_bottle_v3", message_body=body,
                bottle_language=self.bottle_language,
                bottle_region=self.bottle_region,
                bottle_topic=self.bottle_topic,
                release_hours=self.bottle_delay_hours,
                bottle_kind=kind, media_id=media_id, storage_path=storage_path,
                size_bytes=len(data), content_type=mime, duration_ms=duration_ms,
            )
            if bottle_id:
                self.store.save_bottle(account, str(bottle_id), body)
            self.notice("أُرسلت العبوة المشفرة" if kind == "image" else "أُرسلت العبوة الصوتية المشفرة")
            self.render()
        finally:
            if cleanup_source:
                Path(file_path).unlink(missing_ok=True)

    def _bottle_file_picked(self, event):
        files = getattr(event, "files", None) or []
        if not files:
            return
        path = getattr(files[0], "path", "") or ""
        name = getattr(files[0], "name", "") or (Path(path).name if path else "image.jpg")
        if not path:
            self.notice("تعذر قراءة الصورة")
            return
        self.bottle_image_path = path
        self.bottle_image_name = name
        self.notice("أُرفقت الصورة؛ اضغط «ارمِ عبوة» للإرسال")
        self.render()

    def _pick_bottle_image(self):
        picker = ft.FilePicker(on_result=self._bottle_file_picked)
        if hasattr(self.page, "overlay"):
            self.page.overlay.append(picker)
            self.page.update()
            picker.pick_files(
                dialog_title="اختر صورة للعبوة",
                file_type=ft.FilePickerFileType.IMAGE,
                allow_multiple=False,
            )
        else:
            self.notice("اختيار الصور غير متاح في هذه البيئة")

    async def _toggle_bottle_recording(self):
        if self.bottle_recording:
            try:
                path = await self.push.stop_recording()
            except Exception as exc:
                self.bottle_recording = False
                raise ValueError("تعذر إيقاف التسجيل") from exc
            self.bottle_recording = False
            if not path:
                self.notice("لم يُسجل صوت")
                self.render()
                return
            caption = self.bottle_caption.value if getattr(self, "bottle_caption", None) else ""
            await self._upload_bottle_media(path, Path(path).name, caption or "", "audio", cleanup_source=True)
            if getattr(self, "bottle_caption", None):
                self.bottle_caption.value = ""
            return
        folder = data_directory() / "voice"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = folder / f"bottle-{uuid4()}.m4a"
        result = await self.push.start_recording(str(path))
        if result != "true":
            self.notice("إذن الميكروفون مطلوب لتسجيل عبوة صوتية")
            return
        self.bottle_recording = True
        self.bottle_recording_path = str(path)
        self.notice("جارٍ تسجيل العبوة الصوتية… اضغط مرة أخرى للإرسال")
        self.render()

    def _ocean_card(self):
        message = ft.TextField(label="رسالة إلى شخص في مكان ما", multiline=True, max_length=1000)
        self.bottle_caption = message
        language = ft.Dropdown(
            label="لغة العبوة", value=self.bottle_language,
            options=[ft.dropdown.Option("", text="أي لغة")] + [ft.dropdown.Option(item) for item in LANGUAGES],
            expand=True,
        )
        region = ft.Dropdown(
            label="المنطقة", value=self.bottle_region,
            options=[ft.dropdown.Option("", text="أي منطقة")] + [ft.dropdown.Option(item["name"]) for item in FLY_CONTINENTS],
            expand=True,
        )
        topic = ft.Dropdown(
            label="الموضوع", value=self.bottle_topic,
            options=[ft.dropdown.Option("", text="أي موضوع")] + [ft.dropdown.Option(item, text=item or "أي موضوع") for item in INTERESTS],
            expand=True,
        )
        delay = ft.Dropdown(
            label="نوع الإرسال", value=str(self.bottle_delay_hours),
            options=[
                ft.dropdown.Option("0", text="فوري"),
                ft.dropdown.Option("1", text="كبسولة زمنية: ساعة"),
                ft.dropdown.Option("24", text="كبسولة زمنية: يوم"),
                ft.dropdown.Option("168", text="كبسولة زمنية: 7 أيام"),
            ], expand=True,
        )

        async def throw(_):
            async def action():
                if not self.profile.get("country_code"):
                    raise ValueError("اختر دولتك من تبويب حسابي قبل رمي العبوة")
                body = (message.value or "").strip()
                self.bottle_language = language.value or ""
                self.bottle_region = region.value or ""
                self.bottle_topic = topic.value or ""
                try:
                    self.bottle_delay_hours = int(delay.value or "0")
                except ValueError:
                    self.bottle_delay_hours = 0
                if self.bottle_image_path:
                    path, name = self.bottle_image_path, self.bottle_image_name or "image.jpg"
                    self.bottle_image_path = ""
                    self.bottle_image_name = ""
                    await self._upload_bottle_media(path, name, body, "image")
                    message.value = ""
                    self.render()
                    return
                if not body:
                    raise ValueError("اكتب رسالة قبل رمي العبوة")
                try:
                    bottle_id = await self.api.rpc(
                        "throw_bottle_v2", message_body=body,
                        bottle_language=self.bottle_language,
                        bottle_region=self.bottle_region,
                        bottle_topic=self.bottle_topic,
                        release_hours=self.bottle_delay_hours,
                    )
                except CloudError as exc:
                    if exc.status != 404:
                        raise
                    bottle_id = await self.api.rpc("throw_bottle", message_body=body)
                account = self.api.user_id
                if account and bottle_id:
                    self.store.save_bottle(account, str(bottle_id), body)
                message.value = ""
                self.notice("أبحرت عبوتك! تنتهي صلاحيتها خلال 7 أيام" if not self.bottle_delay_hours
                            else "أُغلقت الكبسولة الزمنية وستظهر في موعدها")
                self.render()
            await self.perform(action)

        async def pick(_):
            async def action():
                self.bottle_language = language.value or ""
                self.bottle_region = region.value or ""
                self.bottle_topic = topic.value or ""
                try:
                    bottles = await self.api.rpc(
                        "pick_bottle_filtered",
                        bottle_language=self.bottle_language,
                        bottle_region=self.bottle_region,
                        bottle_topic=self.bottle_topic,
                    )
                except CloudError as exc:
                    if exc.status != 404:
                        raise
                    bottles = await self.api.rpc("pick_bottle")
                self.bottle = bottles[0] if bottles else None
                self.ocean_selected = self.bottle
                if self.bottle:
                    self.store.set_secret("picked_bottle", json.dumps(self.bottle, ensure_ascii=False))
                    if hasattr(self.page, "run_task"):
                        self.page.run_task(self._load_bottle_replies, str(self.bottle["id"]))
                else:
                    self.store.delete_setting("picked_bottle")
                self.render()
                if not bottles:
                    self.notice("البحر هادئ الآن؛ لا توجد عبوات متاحة")
            await self.perform(action)

        controls = [
            ft.Text("خريطة المحيط التفاعلية", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.GREY_400),
            self._ocean_real_map(),
            ft.Text("استخدم أزرار التكبير والتحريك لاستكشاف البحر، ثم التقط عبوة أو اخترها من قائمتك.",
                    size=11),
            message,
            ft.Row([language, region], spacing=8),
            ft.Row([topic, delay], spacing=8),
            ft.Row([
                ft.FilledButton("ارمِ عبوة", on_click=throw),
                ft.OutlinedButton("التقط عبوة", on_click=pick),
            ]),
            ft.Row([
                ft.OutlinedButton(
                    "صورة مرفقة" if self.bottle_image_path else "إرفاق صورة",
                    icon=ft.Icons.IMAGE_OUTLINED,
                    on_click=lambda _: self._pick_bottle_image(),
                ),
                ft.OutlinedButton(
                    "إيقاف وإرسال الصوت" if self.bottle_recording else "تسجيل عبوة صوتية",
                    icon=ft.Icons.MIC,
                    on_click=lambda _: self.page.run_task(self._toggle_bottle_recording),
                ),
            ], spacing=8, wrap=True),
        ]
        if not self.api.user_id:
            controls.append(ft.TextButton("سجّل الدخول لرمي العبوات والتقاطها", on_click=self.go_account))
        elif not self.profile.get("country_code"):
            controls.append(ft.Container(ft.Row([
                ft.Text("حدّد دولتك لتظهر العبوات باسم بلدك.", size=12, expand=True),
                ft.TextButton("تغيير الدولة", on_click=self.go_account),
            ]), padding=8))
        self.content.controls.append(self.card(
            "Nano Ocean", "رسالة صغيرة قد تبدأ صداقة كبيرة. العبوات ليست محادثات خاصة.",
            ft.Icons.WAVES, controls,
        ))
        selected = self.ocean_selected
        if selected:
            is_picked = bool(self.bottle and selected.get("id") == self.bottle.get("id"))

            async def release(_):
                async def action():
                    await self.api.rpc("release_bottle", bottle_id=self.bottle["id"])
                    self.bottle = None
                    self.ocean_selected = None
                    self.bottle_replies = []
                    self._replies_bottle_id = ""
                    self.store.delete_setting("picked_bottle")
                    self.notice("أُعيدت العبوة إلى البحر")
                    self.render()
                await self.perform(action)

            def hide(_):
                self.ocean_selected = None
                self.render()

            title = "رسالة من البحر" if is_picked else "عبوتك العائمة"
            actions = [ft.TextButton("إخفاء", on_click=hide)]
            if is_picked:
                actions.append(ft.TextButton("أعد العبوة إلى البحر", on_click=release))

            async def send_reply(_):
                async def action():
                    text_value = (reply_field.value or "").strip()
                    if not text_value:
                        raise ValueError("اكتب رداً أولاً")
                    await self.api.rpc("reply_bottle", target_bottle=selected["id"], message_body=text_value)
                    reply_field.value = ""
                    await self._load_bottle_replies(str(selected["id"]), force=True)
                    self.notice("أُرسل الرد")
                await self.perform(action)

            async def report(_):
                async def action():
                    await self.api.rpc("report_bottle", target_bottle=selected["id"], reason="بلاغ عن عبوة مسيئة")
                    self.notice("تم إرسال البلاغ للمراجعة")
                await self.perform(action)

            expiry = bottle_time_left(selected.get("created_at", ""))
            meta = []
            if is_picked:
                author = selected.get("author_name") or "مجهول"
                code = (selected.get("author_country_code") or selected.get("origin_country_code") or "").upper()
                cname = selected.get("author_country_name") or selected.get("origin_country_name") or country_name(code)
                meta.append(f"المرسل: {author}")
                if cname:
                    meta.append(f"من {country_flag(code)} {cname}")
            else:
                code = (self.profile.get("country_code") or "").upper()
                cname = self.profile.get("country_name") or country_name(code)
                if cname:
                    meta.append(f"أرسلتها من {country_flag(code)} {cname}")
            tags = [selected.get("language"), selected.get("region"), selected.get("topic")]
            tags = [tag for tag in tags if tag]
            if tags:
                meta.append(" • ".join(tags))
            capsule = capsule_time_left(selected.get("release_at", ""))
            if capsule:
                meta.append(f"⏳ {capsule}")
            elif expiry:
                meta.append(f"⏳ {expiry}")
            media = bottle_media_descriptor(selected["body"])
            base_text = media.get("text") if media else selected["body"]
            description = (base_text or "") + ("\n\n" + " • ".join(meta) if meta else "")
            reply_field = ft.TextField(label="اكتب رداً على العبوة", multiline=True, max_length=1000)
            reply_controls: list[ft.Control] = [ft.Row(actions, wrap=True, spacing=6)]
            if media:
                reply_controls.extend(self._media_controls(media))
            replies = self.bottle_replies if self._replies_bottle_id == str(selected["id"]) else []
            if replies:
                reply_controls.append(ft.Text("الردود", size=12, weight=ft.FontWeight.BOLD, color=ft.Colors.GREY_400))
                for reply in replies:
                    rcode = reply.get("author_country_code", "")
                    reply_controls.append(ft.Container(
                        ft.Column([
                            ft.Text(f"{country_flag(rcode)} {reply.get('author_name') or 'مستخدم'}", size=11, weight=ft.FontWeight.BOLD),
                            ft.Text(reply.get("body", ""), size=13),
                        ], spacing=2),
                        padding=10, border_radius=10, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                    ))
            if is_picked:
                reply_controls.extend([
                    reply_field,
                    ft.Row([
                        ft.FilledTonalButton("إرسال الرد", icon=ft.Icons.REPLY, on_click=send_reply),
                        ft.TextButton("إبلاغ", icon=ft.Icons.FLAG, on_click=report),
                    ], spacing=6),
                ])
            else:
                reply_controls.append(ft.TextButton("إبلاغ", icon=ft.Icons.FLAG, on_click=report))
            self.content.controls.append(self.card(
                title, description, ft.Icons.MAIL_OUTLINE, reply_controls,
            ))
        account = self.api.user_id
        own = [
            item for item in (self.store.bottles(account) if account and not self.key_error else [])
            if item.get("body") != LOCAL_DECRYPT_FAILED
        ]
        if own:
            rows = []
            remote = {str(row.get("id")): row for row in self.my_bottles_remote}
            for item in own[:30]:
                remaining = bottle_time_left(item.get("created_at", ""))
                info = remote.get(str(item["id"]), {})
                status = info.get("status", "floating")
                capsule = capsule_time_left(info.get("release_at", ""))
                if capsule:
                    status_label = capsule
                elif status == "picked":
                    ccode = (info.get("claimed_by_country_code") or "").upper()
                    cname = info.get("claimed_by_country_name") or country_name(ccode)
                    status_label = f"التقطها {country_flag(ccode)} {cname}".strip()
                elif status == "returned":
                    status_label = "أُعيدت للبحر"
                else:
                    status_label = "عائمة"
                rows.append(ft.Row([
                    ft.Text(country_flag(self.profile.get("country_code", "")) + " " + bottle_text(item["body"])[:38] + ("…" if len(bottle_text(item["body"])) > 40 else ""), size=12, expand=True),
                    ft.Column([
                        ft.Text(status_label, size=10, color=ft.Colors.GREY_400),
                        ft.Text(remaining, size=10, color=ft.Colors.GREY_400),
                    ], spacing=0),
                    ft.TextButton("عرض", on_click=lambda _, b=item: self._select_bottle(b)),
                ], spacing=6))
            self.content.controls.append(self.card(
                "عبواتك العائمة", f"{len(own)} عبوة نشطة خلال آخر 7 أيام.",
                ft.Icons.INVENTORY_2_OUTLINED, [ft.Column(rows, spacing=4)],
            ))

    def _select_bottle(self, bottle: dict):
        self.ocean_selected = bottle
        self.bottle_replies = []
        self._replies_bottle_id = ""
        if hasattr(self.page, "run_task"):
            self.page.run_task(self._load_bottle_replies, str(bottle.get("id", "")))
        self.render()

    async def _load_bottle_replies(self, bottle_id: str, force: bool = False):
        if not bottle_id:
            return
        if not force and self._replies_bottle_id == bottle_id:
            return
        try:
            rows = await self.api.rpc("bottle_replies", target_bottle=bottle_id) or []
        except CloudError:
            rows = []
        self.bottle_replies = rows
        self._replies_bottle_id = bottle_id
        if self.ocean_selected and str(self.ocean_selected.get("id")) == bottle_id:
            self.render()

    def _load_picked_bottle(self):
        if self._bottle_loaded or self.bottle or not self.api.user_id:
            return
        self._bottle_loaded = True
        try:
            raw = self.store.get_secret("picked_bottle")
            item = json.loads(raw) if raw else None
            if isinstance(item, dict) and item.get("id") and item.get("body"):
                self.bottle = item
        except (ValueError, TypeError):
            pass

    async def ocean_loop(self):
        while True:
            await asyncio.sleep(1.2)
            if self.onboarding_step is not None or self.tab != 3 or not self._wave_controls:
                continue
            self.ocean_phase = 1 - self.ocean_phase
            for index, control in enumerate(self._wave_controls):
                direction = 1 if index % 2 == 0 else -1
                offset = 0.04 * direction * (1 if self.ocean_phase else -1)
                control.offset = ft.Offset(0, offset)
            self.page.update()

    async def _trip_found(self, partner: dict):
        self.trip_waiting = False
        self._trip_had_session = True
        self.fly_progress = 1.0
        await self.refresh_data()
        partner_id = partner.get("id") or partner.get("partner_id")
        self.peer = {
            "id": partner_id, "nano_id": partner["nano_id"],
            "display_name": partner["display_name"],
            "country_code": partner.get("country_code", ""),
            "country_name": partner.get("country_name", ""),
        }
        self.draft = ""
        self.report_mode = False
        self._near_bottom = True
        self.reply_to = None
        self.selected_message_id = None
        self.search_mode = False
        self.search_query = ""
        self.icebreaker = random.choice(ICEBREAKERS)
        self.tab = 0
        if hasattr(self, "nav"):
            self.nav.selected_index = 0
        flag = country_flag(self.peer.get("country_code", ""))
        self.notice(f"وجدنا لك رفيق رحلة {flag} {self.peer.get('country_name') or 'من العالم'}! ابدأ الحديث")
        self.render()
        if hasattr(self.page, "run_task"):
            self.page.run_task(self._mark_read, partner["id"])

    def go_account(self, _):
        self.show_search = False
        self.show_notifications = False
        self.tab = 4
        self.nav.selected_index = 4
        self.render()

    def _set_login_mode(self, mode):
        self.login_mode = mode
        self.login_recovery = False
        self.login_recovery_verified = False
        self.render()

    def _start_recovery(self, _):
        self.login_mode = "otp"
        self.login_recovery = True
        self.login_recovery_verified = False
        self.render()

    def _login_view(self):
        if self.login_recovery:
            self._recovery_view()
            return
        self.content.controls.append(ft.Text(
            "سجّل الدخول للمتابعة؛ رسائل البريد تستخدم رمز تحقق مؤقتاً.",
            size=13, text_align=ft.TextAlign.CENTER,
        ))

        def mode_button(label, mode):
            button = ft.FilledButton if self.login_mode == mode else ft.OutlinedButton
            return button(label, on_click=lambda _, value=mode: self._set_login_mode(value))

        self.content.controls.append(ft.Row([
            mode_button("رمز البريد", "otp"),
            mode_button("كلمة المرور", "password"),
        ], alignment=ft.MainAxisAlignment.CENTER, spacing=8))
        if self.login_mode == "password":
            self._password_form()
        else:
            self._otp_form()
        self.content.controls.append(self.card(
            "خيارات أخرى", "تسجيل الدخول عبر مزودي الهوية الاختياريين",
            ft.Icons.HUB_OUTLINED, [
                ft.Row([
                    ft.OutlinedButton("Google", icon=ft.Icons.PUBLIC, disabled=True),
                    ft.OutlinedButton("Telegram", icon=ft.Icons.TELEGRAM, disabled=True),
                ], alignment=ft.MainAxisAlignment.CENTER, spacing=8),
                ft.Text(
                    "Google وTelegram يحتاجان إعداد OAuth ومفاتيح مزود وروابط عودة أصلية؛ "
                    "الزران معطلان حتى تكتمل هذه التهيئة.",
                    size=12, text_align=ft.TextAlign.CENTER,
                ),
            ],
        ))

    def _otp_form(self):
        email = ft.TextField(
            label="البريد الإلكتروني", keyboard_type=ft.KeyboardType.EMAIL,
            value=self.login_email,
        )
        code = ft.TextField(label="رمز التحقق", keyboard_type=ft.KeyboardType.NUMBER, max_length=10)

        async def send_code(_):
            async def action():
                email_value = (email.value or "").strip()
                if not email_value:
                    raise ValueError("أدخل بريدك الإلكتروني أولاً")
                self.login_email = email_value
                await self.api.send_otp(email_value)
                self.login_code_sent = True
                self.render()
                self.notice("أرسلنا رمز التحقق إلى بريدك. افحص الوارد والرسائل غير المرغوبة.")
            await self.perform(action)

        async def verify(_):
            async def action():
                email_value = (email.value or self.login_email or "").strip()
                code_value = (code.value or "").strip()
                if not email_value:
                    raise ValueError("أدخل بريدك الإلكتروني أولاً")
                if not code_value:
                    raise ValueError("أدخل رمز التحقق المرسل إلى بريدك")
                await self.api.verify_otp(email_value, code_value)
                self.login_code_sent = False
                self.login_email = ""
                await self.refresh_data()
                self.notice("مرحباً بك في NanoChat")
            await self.perform(action)

        self.content.controls.extend([
            email,
            ft.Row([
                ft.FilledButton(
                    "إعادة إرسال الرمز" if self.login_code_sent else "أرسل رمز الدخول",
                    on_click=send_code,
                ),
                ft.TextButton("نسيت كلمة المرور؟", on_click=self._start_recovery),
            ], alignment=ft.MainAxisAlignment.CENTER, spacing=8),
            code,
            ft.FilledTonalButton("تحقق وسجّل الدخول", on_click=verify),
        ])

    def _password_form(self):
        email = ft.TextField(
            label="البريد الإلكتروني", keyboard_type=ft.KeyboardType.EMAIL,
            value=self.login_email,
        )
        password = ft.TextField(
            label="كلمة المرور", password=True, can_reveal_password=True, max_length=72,
        )

        async def login(_):
            async def action():
                email_value = (email.value or "").strip()
                password_value = password.value or ""
                if not email_value or not password_value:
                    raise ValueError("أدخل البريد وكلمة المرور")
                await self.api.sign_in_with_password(email_value, password_value)
                self.login_email = ""
                self.login_code_sent = False
                await self.refresh_data()
                self.notice("مرحباً بك في NanoChat")
            await self.perform(action)

        async def signup(_):
            async def action():
                email_value = (email.value or "").strip()
                password_value = password.value or ""
                if not email_value or len(password_value) < 8:
                    raise ValueError("أدخل بريداً صحيحاً وكلمة مرور من 8 أحرف على الأقل")
                await self.api.sign_up_password(email_value, password_value)
                if self.api.user_id:
                    self.login_email = ""
                    await self.refresh_data()
                    self.notice("أُنشئ الحساب وسُجّلت الدخول")
                else:
                    self.notice("أرسلنا رسالة تأكيد إلى بريدك؛ أكّد الحساب ثم سجّل الدخول")
            await self.perform(action)

        self.content.controls.extend([
            email, password,
            ft.Row([
                ft.FilledButton("تسجيل الدخول", on_click=login),
                ft.OutlinedButton("إنشاء حساب", on_click=signup),
            ], alignment=ft.MainAxisAlignment.CENTER, spacing=8),
            ft.TextButton("نسيت كلمة المرور؟", on_click=self._start_recovery),
        ])

    def _recovery_view(self):
        self.content.controls.append(ft.Text(
            "لا تحتاج كلمة مرور للدخول؛ يمكنك دائماً استلام رمز على بريدك. "
            "أدخل بريدك واستلم الرمز ثم عيّن كلمة مرور جديدة.",
            size=13, text_align=ft.TextAlign.CENTER,
        ))
        cancel_button = ft.TextButton("إلغاء", on_click=self._cancel_recovery)
        if not self.login_recovery_verified:
            email = ft.TextField(
                label="البريد الإلكتروني", keyboard_type=ft.KeyboardType.EMAIL,
                value=self.login_email,
            )
            code = ft.TextField(label="رمز الاستعادة", keyboard_type=ft.KeyboardType.NUMBER, max_length=10)

            async def send_code(_):
                async def action():
                    email_value = (email.value or "").strip()
                    if not email_value:
                        raise ValueError("أدخل بريدك الإلكتروني أولاً")
                    self.login_email = email_value
                    await self.api.send_otp(email_value)
                    self.login_code_sent = True
                    self.render()
                    self.notice("أرسلنا رمز الاستعادة إلى بريدك.")
                await self.perform(action)

            async def verify(_):
                async def action():
                    email_value = (email.value or self.login_email or "").strip()
                    code_value = (code.value or "").strip()
                    if not email_value or not code_value:
                        raise ValueError("أدخل البريد ورمز الاستعادة")
                    await self.api.verify_otp(email_value, code_value)
                    self.login_recovery_verified = True
                    self.login_code_sent = False
                    self.render()
                    self.notice("تم التحقق؛ عيّن كلمة مرور جديدة الآن")
                await self.perform(action)

            self.content.controls.extend([
                email,
                ft.FilledButton(
                    "إعادة إرسال الرمز" if self.login_code_sent else "أرسل رمز الاستعادة",
                    on_click=send_code,
                ),
                code,
                ft.FilledTonalButton("تحقق", on_click=verify),
                cancel_button,
            ])
            return
        password = ft.TextField(
            label="كلمة المرور الجديدة", password=True, can_reveal_password=True, max_length=72,
        )

        async def save(_):
            async def action():
                password_value = password.value or ""
                if len(password_value) < 8:
                    raise ValueError("اختر كلمة مرور من 8 أحرف على الأقل")
                await self.api.update_password(password_value)
                self.login_recovery = False
                self.login_recovery_verified = False
                self.login_email = ""
                await self.refresh_data()
                self.notice("تم تعيين كلمة المرور؛ يمكنك الدخول بها لاحقاً")
            await self.perform(action)

        async def skip(_):
            async def action():
                self.login_recovery = False
                self.login_recovery_verified = False
                self.login_email = ""
                if self.api.user_id:
                    await self.refresh_data()
                else:
                    self.render()
            await self.perform(action)

        self.content.controls.extend([
            password,
            ft.Row([
                ft.FilledButton("حفظ كلمة المرور والمتابعة", on_click=save),
                ft.TextButton("تخطي الآن", on_click=skip),
            ], alignment=ft.MainAxisAlignment.CENTER, spacing=8),
        ])

    async def _cancel_recovery(self, _):
        async def action():
            self.login_recovery = False
            self.login_recovery_verified = False
            self.login_code_sent = False
            if self.api.user_id:
                await self.refresh_data()
            else:
                self.render()
        await self.perform(action)

    def _admin_entry_card(self):
        if not self.is_admin:
            return []

        async def open_admin(_):
            async def action():
                self.show_admin = True
                await self._load_admin()
                self.notice("حُدّثت لوحة الإبلاغات")
            await self.perform(action)

        return [self.card(
            "الإبلاغات والاستهلاك", "مراجعة بلاغات المستخدمين ومراقبة الاستخدام.",
            ft.Icons.SHIELD_OUTLINED, [ft.FilledTonalButton("فتح لوحة الإبلاغات", on_click=open_admin)],
        )]

    async def _load_admin(self):
        self.admin_reports = await self.api.rpc("admin_reports")
        usage = await self.api.rpc("admin_usage")
        self.admin_usage = usage[0] if usage else {}
        self.render()

    def _admin_view(self):
        async def refresh(_):
            async def action():
                await self._load_admin()
                self.notice("حُدّثت لوحة الإبلاغات")
            await self.perform(action)

        def back(_):
            self.show_admin = False
            self.render()

        self.content.controls.append(ft.Row([
            ft.TextButton("العودة للحساب", on_click=back),
            ft.TextButton("تحديث", on_click=refresh),
        ], alignment=ft.MainAxisAlignment.CENTER, spacing=8))
        usage = self.admin_usage or {}
        self.content.controls.append(self.card(
            "مراقبة الاستهلاك",
            f"الحسابات: {usage.get('profiles', 0)} • عبوات نشطة: {usage.get('bottles_active', 0)} • "
            f"حالات نشطة: {usage.get('stories_active', 0)} • "
            f"رسائل معلقة: {usage.get('envelopes_pending', 0)} • "
            f"بلاغات مفتوحة: {usage.get('reports_open', 0)}",
            ft.Icons.PUBLIC,
        ))
        if not self.admin_reports:
            self.content.controls.append(ft.Text("لا توجد بلاغات للمراجعة"))
            return
        for report in self.admin_reports:
            status_text = {"open": "مفتوح", "dismissed": "مُتجاهل", "actioned": "تمت المعالجة"}
            title = f"{report.get('reporter_name', '')} ← {report.get('subject_name', '')}"
            subtitle = f"{report.get('reason', '')} • {status_text.get(report.get('status'), report.get('status', ''))}"
            actions = []
            if report.get("status") == "open":
                for label, target in [("تجاهل", "dismissed"), ("معالجة", "actioned")]:
                    async def resolve(_, item=report, new_status=target):
                        async def action():
                            await self.api.rpc("admin_resolve_report", report_id=item["id"],
                                               new_status=new_status)
                            await self._load_admin()
                            self.notice("حُدّثت حالة البلاغ")
                        await self.perform(action)
                    actions.append(ft.TextButton(label, on_click=resolve))
            else:
                async def reopen(_, item=report):
                    async def action():
                        await self.api.rpc("admin_resolve_report", report_id=item["id"],
                                           new_status="open")
                        await self._load_admin()
                        self.notice("أُعيد فتح البلاغ")
                    await self.perform(action)
                actions.append(ft.TextButton("إعادة فتح", on_click=reopen))
            self.content.controls.append(self.card(
                title, subtitle, ft.Icons.WARNING_AMBER, [ft.Row(actions)],
            ))

    def _update_progress_ui(self, done: float, total: float):
        ratio = (done / total) if total else None
        if self.update_progress_bar is not None:
            self.update_progress_bar.value = ratio
            self.update_progress_bar.visible = True
        if self.update_detail_text is not None:
            self.update_detail_text.value = f"جارٍ تنزيل التحديث… {done / (1024 * 1024):.1f} م.ب"
        try:
            self.page.update()
        except Exception:
            pass

    def _backup_saved(self, event):
        path = getattr(event, "path", "") or ""
        blob = getattr(self, "_pending_backup", None)
        self._pending_backup = None
        if not path or not blob:
            return
        try:
            target = Path(path)
            target.write_bytes(blob)
            target.chmod(0o600)
            self.notice(f"صُدّرت النسخة الاحتياطية: {target.name}")
        except Exception as exc:
            self.notice(f"تعذر حفظ النسخة: {exc}")

    def _backup_picked(self, event, secret: str):
        files = getattr(event, "files", None) or []
        if not files:
            return
        path = getattr(files[0], "path", "") or ""
        if not path:
            self.notice("تعذر قراءة الملف المختار")
            return

        async def task():
            async def action():
                blob = Path(path).read_bytes()
                restored = backup.restore_backup(blob, secret, data_directory())
                if "identity.key" in restored:
                    data = json.loads((data_directory() / "identity.key").read_text(encoding="utf-8"))
                    await self.push.secure_put("identity_private", data["private"])
                    (data_directory() / "identity.key").unlink(missing_ok=True)
                if "nanochat.db.key" in restored:
                    raw_key = (data_directory() / "nanochat.db.key").read_text(encoding="ascii").strip()
                    await self.push.secure_put("local_key", raw_key)
                    (data_directory() / "nanochat.db.key").unlink(missing_ok=True)
                self.notice("استُعيدت النسخة الاحتياطية؛ أعد تشغيل التطبيق")
            await self.perform(action)
        if hasattr(self.page, "run_task"):
            self.page.run_task(task)

    def _storage_card(self):
        usage = storage.cache_usage(data_directory())

        async def clean(_):
            async def action():
                removed, freed = storage.cleanup_cache(data_directory())
                if removed:
                    self.notice(f"حُرّر {storage.format_size(freed)} من {removed} ملف قديم")
                else:
                    self.notice("لا توجد وسائط أقدم من 7 أيام")
                self.render()
            await self.perform(action)

        return self.card(
            "إدارة التخزين",
            f"الوسائط المؤقتة: {storage.format_size(usage['media'])} • الصوتيات: "
            f"{storage.format_size(usage['voice'])} • النسخ الاحتياطية: "
            f"{storage.format_size(usage['backups'])}",
            ft.Icons.STORAGE_OUTLINED,
            [ft.FilledTonalButton("تنظيف الوسائط الأقدم من 7 أيام", on_click=clean)],
        )

    def _backup_card(self):
        password = ft.TextField(
            label="كلمة مرور النسخة الاحتياطية", password=True,
            can_reveal_password=True, max_length=128,
        )

        async def create(_):
            async def action():
                value = password.value or ""
                extra = {
                    "identity.key": json.dumps({"private": self.identity.private_key}).encode("utf-8"),
                    "nanochat.db.key": base64.b64encode(self.store.raw_key),
                }
                blob = backup.create_backup(data_directory(), value, extra_files=extra)
                folder = data_directory() / "backups"
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                target = folder / f"nanochat-{datetime.now().strftime('%Y%m%d-%H%M%S')}.nanobak"
                target.write_bytes(blob)
                target.chmod(0o600)
                password.value = ""
                self.notice(f"حُفظت النسخة الاحتياطية: {target.name}")
                self.render()
            await self.perform(action)

        async def apply_backup(blob: bytes, secret: str):
            restored = backup.restore_backup(blob, secret, data_directory())
            if "identity.key" in restored:
                data = json.loads((data_directory() / "identity.key").read_text(encoding="utf-8"))
                await self.push.secure_put("identity_private", data["private"])
                (data_directory() / "identity.key").unlink(missing_ok=True)
            if "nanochat.db.key" in restored:
                raw_key = (data_directory() / "nanochat.db.key").read_text(encoding="ascii").strip()
                await self.push.secure_put("local_key", raw_key)
                (data_directory() / "nanochat.db.key").unlink(missing_ok=True)

        async def restore(_):
            async def action():
                folder = data_directory() / "backups"
                files = sorted(folder.glob("*.nanobak")) if folder.exists() else []
                if not files:
                    raise ValueError("لا توجد نسخة احتياطية محفوظة")
                await apply_backup(files[-1].read_bytes(), password.value or "")
                password.value = ""
                self.notice("استُعيدت النسخة الاحتياطية؛ أعد تشغيل التطبيق")
            await self.perform(action)

        def export(_):
            try:
                extra = {
                    "identity.key": json.dumps({"private": self.identity.private_key}).encode("utf-8"),
                    "nanochat.db.key": base64.b64encode(self.store.raw_key),
                }
                self._pending_backup = backup.create_backup(data_directory(), password.value or "", extra_files=extra)
            except Exception as exc:
                self.notice(str(exc))
                return
            picker = ft.FilePicker(on_result=self._backup_saved)
            if hasattr(self.page, "overlay"):
                self.page.overlay.append(picker)
                self.page.update()
                picker.save_file(
                    dialog_title="حفظ النسخة الاحتياطية",
                    file_name=f"nanochat-{datetime.now().strftime('%Y%m%d-%H%M%S')}.nanobak",
                )
            else:
                self.notice("حفظ الملفات غير متاح في هذه البيئة")

        def import_backup(_):
            picker = ft.FilePicker(on_result=lambda event: self._backup_picked(event, password.value or ""))
            if hasattr(self.page, "overlay"):
                self.page.overlay.append(picker)
                self.page.update()
                picker.pick_files(dialog_title="اختر نسخة احتياطية", allow_multiple=False)
            else:
                self.notice("اختيار الملفات غير متاح في هذه البيئة")

        return self.card(
            "النسخ الاحتياطي المشفر",
            "نسخة AES-256-GCM لقاعدة البيانات ومفاتيح الجهاز، محمية بكلمة مرور. استخدم تصدير/استيراد للنقل بين هاتفين.",
            ft.Icons.BACKUP_OUTLINED,
            [password, ft.Row([
                ft.FilledTonalButton("إنشاء نسخة", on_click=create),
                ft.TextButton("استعادة آخر نسخة", on_click=restore),
            ], spacing=8), ft.Row([
                ft.TextButton("تصدير نسخة", icon=ft.Icons.SAVE_ALT, on_click=export),
                ft.TextButton("استيراد نسخة", icon=ft.Icons.FILE_OPEN, on_click=import_backup),
            ], spacing=8)],
        )

    def _notification_prefs_card(self):
        prefs = self.notification_prefs
        switches = {
            "messages_enabled": ft.Switch(label="إشعارات الرسائل", value=bool(prefs.get("messages_enabled", True))),
            "stories_enabled": ft.Switch(label="إشعارات الحالات", value=bool(prefs.get("stories_enabled", True))),
            "story_replies_enabled": ft.Switch(label="ردود الحالات", value=bool(prefs.get("story_replies_enabled", True))),
            "quiet_hours_enabled": ft.Switch(label="ساعات الهدوء", value=bool(prefs.get("quiet_hours_enabled", False))),
        }
        start = ft.Dropdown(label="من الساعة", value=str(prefs.get("quiet_start", 22)),
                            options=[ft.dropdown.Option(str(i)) for i in range(24)], expand=True)
        end = ft.Dropdown(label="إلى الساعة", value=str(prefs.get("quiet_end", 8)),
                          options=[ft.dropdown.Option(str(i)) for i in range(24)], expand=True)

        async def save(_):
            async def action():
                await self.api.rpc(
                    "update_notification_preferences",
                    new_messages=switches["messages_enabled"].value,
                    new_stories=switches["stories_enabled"].value,
                    new_replies=switches["story_replies_enabled"].value,
                    new_quiet_enabled=switches["quiet_hours_enabled"].value,
                    new_quiet_start=int(start.value or 22),
                    new_quiet_end=int(end.value or 8),
                    new_timezone_offset=int(-time.timezone / 60),
                )
                await self.refresh_data()
                self.notice("حُفظت إعدادات الإشعارات")
            await self.perform(action)

        return self.card(
            "إعدادات الإشعارات", "تحكم في إشعارات FCM وساعات الهدوء.",
            ft.Icons.NOTIFICATIONS_OUTLINED,
            [*switches.values(), ft.Row([start, end], spacing=8),
             ft.FilledTonalButton("حفظ إعدادات الإشعارات", on_click=save)],
        )

    def _update_card(self):
        self.update_status_text = ft.Text(self.update_status, size=13, weight=ft.FontWeight.BOLD)
        self.update_detail_text = ft.Text(self.update_detail, size=11, color=ft.Colors.GREY_400)
        self.update_progress_bar = ft.ProgressBar(
            value=self.update_progress, visible=self.update_busy or self.update_progress > 0,
        )

        async def check(_):
            if self.update_busy:
                return
            self.update_busy = True
            self.update_status = "جارٍ فحص التحديثات..."
            self.update_detail = "نتصل بمستودع الإصدارات..."
            if self.update_status_text is not None:
                self.update_status_text.value = self.update_status
            if self.update_detail_text is not None:
                self.update_detail_text.value = self.update_detail
            if self.update_check_button is not None:
                self.update_check_button.disabled = True
            self.page.update()
            try:
                info = await asyncio.to_thread(updater.android_release, __version__)
                if info is None:
                    self.update_info = None
                    self.update_status = f"أنت على أحدث إصدار ({__version__})"
                    self.update_detail = "لا توجد تحديثات أحدث من إصدارك الحالي."
                else:
                    self.update_info = info
                    size_mb = f"{info.size / (1024 * 1024):.1f} م.ب" if info.size else ""
                    self.update_status = f"يتوفّر تحديث جديد: {info.version}"
                    self.update_detail = f"الإصدار الحالي {__version__} ← {info.version}" + (
                        f" • الحجم: {size_mb}" if size_mb else ""
                    )
                    self.update_progress = 0.0
                    self.update_downloaded = None
            except Exception as exc:
                self.update_status = "تعذّر فحص التحديثات"
                self.update_detail = str(exc)
            finally:
                self.update_busy = False
                if self.update_status_text is not None:
                    self.update_status_text.value = self.update_status
                if self.update_detail_text is not None:
                    self.update_detail_text.value = self.update_detail
                if self.update_check_button is not None:
                    self.update_check_button.disabled = False
                if self.update_install_button is not None:
                    self.update_install_button.visible = self.update_info is not None
                    self.update_install_button.disabled = False
                if self.update_progress_bar is not None:
                    self.update_progress_bar.visible = self.update_progress > 0 and self.update_busy
                self.page.update()

        async def install(_):
            info = self.update_info
            if info is None or self.update_busy:
                return
            self.update_busy = True
            self.update_status = "جارٍ تنزيل التحديث..."
            self.update_progress = 0.0
            if self.update_status_text is not None:
                self.update_status_text.value = self.update_status
            if self.update_check_button is not None:
                self.update_check_button.disabled = True
            if self.update_install_button is not None:
                self.update_install_button.disabled = True
            if self.update_progress_bar is not None:
                self.update_progress_bar.visible = True
                self.update_progress_bar.value = 0
            self.page.update()
            try:
                dest = data_directory() / "updates" / f"v{info.version}"
                path = self.update_downloaded
                if path is None or not path.is_file():
                    path = await asyncio.to_thread(
                        updater.download_update, info, dest,
                        on_progress=self._update_progress_ui,
                    )
                    self.update_downloaded = path
                self.update_status = "جارٍ التحقق من بصمة الملف..."
                if self.update_status_text is not None:
                    self.update_status_text.value = self.update_status
                self.page.update()
                valid = await asyncio.to_thread(updater.verify_android_update, path, info)
                if not valid:
                    self.update_downloaded = None
                    path.unlink(missing_ok=True)
                    raise updater.UpdaterError("فشل التحقق من بصمة ملف التحديث")
                if not hasattr(self.push, "install_apk"):
                    raise updater.UpdaterError("جسر تثبيت أندرويد غير متاح")
                result = await self.push.install_apk(str(path))
                if result == "permission_required":
                    self.update_status = "يلزم السماح بتثبيت التحديثات"
                    self.update_detail = (
                        "فعّل «السماح بتثبيت التطبيقات من هذا المصدر» ثم اضغط «تنزيل وتثبيت» مجدداً؛ "
                        "الملف محفوظ ولن يُنزّل مرة أخرى."
                    )
                else:
                    self.update_status = "التحديث جاهز للتثبيت"
                    self.update_detail = "وافق على تحديث NanoChat في شاشة أندرويد."
            except Exception as exc:
                self.update_status = "تعذّر تثبيت التحديث"
                self.update_detail = str(exc)
            finally:
                self.update_busy = False
                if self.update_status_text is not None:
                    self.update_status_text.value = self.update_status
                if self.update_detail_text is not None:
                    self.update_detail_text.value = self.update_detail
                if self.update_check_button is not None:
                    self.update_check_button.disabled = False
                if self.update_install_button is not None:
                    self.update_install_button.disabled = False
                    self.update_install_button.visible = self.update_info is not None
                if self.update_progress_bar is not None:
                    self.update_progress_bar.visible = False
                self.page.update()

        self.update_check_button = ft.FilledTonalButton(
            "فحص التحديثات", icon=ft.Icons.SYSTEM_UPDATE_ALT, on_click=check,
        )
        self.update_install_button = ft.FilledButton(
            "تنزيل وتثبيت", icon=ft.Icons.DOWNLOAD, on_click=install,
            visible=self.update_info is not None,
        )
        return self.card(
            "تحديثات التطبيق",
            f"الإصدار الحالي: {__version__}",
            ft.Icons.SYSTEM_UPDATE_ALT,
            [
                self.update_status_text,
                self.update_detail_text,
                self.update_progress_bar,
                ft.Row([self.update_check_button, self.update_install_button], spacing=8),
            ],
        )

    def _country_label(self) -> str:
        return country_label(self.profile.get("country_code", ""))

    def _open_lock_setup(self, _=None):
        self.lock_setup_open = True
        self.lock_remove = False
        self.render()

    def _open_lock_remove(self, _=None):
        self.lock_setup_open = False
        self.lock_remove = True
        self.render()

    def _close_lock_setup(self, _=None):
        self.lock_setup_open = False
        self.lock_remove = False
        self.render()

    def _lock_card(self):
        stored = self.store.get_secret("app_lock_hash")
        enabled = bool(stored)
        if not self.lock_setup_open and not self.lock_remove:
            actions = [
                ft.Row([
                    ui.status_chip(
                        "مفعّل" if enabled else "غير مفعّل",
                        "#86EFAC" if enabled else "#CBD5E1",
                        ft.Icons.LOCK if enabled else ft.Icons.LOCK_OPEN_OUTLINED,
                    ),
                    ft.Text("رمز من 4 إلى 8 أرقام يُخزّن كبصمة مشتقة فقط", size=11,
                            color=ft.Colors.ON_SURFACE_VARIANT, expand=True),
                ], spacing=8),
                ft.Row([
                    ft.FilledTonalButton(
                        "تغيير الرمز" if enabled else "تعيين رمز القفل",
                        icon=ft.Icons.PASSWORD_OUTLINED, on_click=self._open_lock_setup,
                    ),
                    *([
                        ft.OutlinedButton(
                            "اقفل الآن", icon=ft.Icons.LOCK, on_click=self._lock_now,
                        ),
                        ft.TextButton(
                            "إزالة القفل", icon=ft.Icons.LOCK_OPEN_OUTLINED,
                            on_click=self._open_lock_remove,
                        ),
                    ] if enabled else []),
                ], spacing=8, wrap=True),
            ]
            if enabled:
                biometric_on = self.store.get_setting("app_lock_biometric") == "1"
                actions.append(ft.Row([
                    ui.status_chip(
                        "البصمة مفعّلة" if biometric_on else "البصمة غير مفعّلة",
                        "#86EFAC" if biometric_on else "#CBD5E1",
                        ft.Icons.FINGERPRINT,
                    ),
                    ft.TextButton(
                        "تعطيل البصمة" if biometric_on else "تفعيل البصمة",
                        icon=ft.Icons.FINGERPRINT,
                        on_click=self._toggle_biometric,
                    ),
                ], spacing=8, wrap=True))
                actions.append(ft.Switch(
                    label="قفل تلقائي عند العودة بعد 30 ثانية في الخلفية",
                    value=self.store.get_setting("app_lock_auto", "1") == "1",
                    on_change=lambda event: self._set_auto_lock(bool(event.control.value)),
                ))
            return self.card(
                "قفل التطبيق", "يطلب الرمز أو البصمة عند فتح التطبيق لحماية محادثاتك المحلية.",
                ft.Icons.LOCK_PERSON_OUTLINED, actions,
            )
        if self.lock_remove:
            current = ft.TextField(
                label="الرمز الحالي", password=True, keyboard_type=ft.KeyboardType.NUMBER,
                max_length=8,
            )

            async def remove(_):
                async def action():
                    if not lock.verify_pin(current.value or "", stored):
                        raise ValueError("رمز القفل الحالي غير صحيح")
                    self.store.delete_setting("app_lock_hash")
                    self.store.delete_setting("app_lock_biometric")
                    self.lock_remove = False
                    self.locked = False
                    self.notice("أُزيل قفل التطبيق")
                    self.render()
                await self.perform(action)

            return self.card(
                "إزالة قفل التطبيق", "أدخل الرمز الحالي لتأكيد الإزالة.",
                ft.Icons.LOCK_OPEN_OUTLINED, [
                    current,
                    ft.Row([
                        ft.FilledButton("إزالة القفل", icon=ft.Icons.LOCK_OPEN, on_click=remove),
                        ft.TextButton("إلغاء", on_click=self._close_lock_setup),
                    ], spacing=8),
                ],
            )
        current = ft.TextField(
            label="الرمز الحالي", password=True, keyboard_type=ft.KeyboardType.NUMBER,
            max_length=8,
        ) if enabled else None
        new_pin = ft.TextField(
            label="رمز جديد (4-8 أرقام)", password=True, keyboard_type=ft.KeyboardType.NUMBER,
            max_length=8,
        )
        confirm = ft.TextField(
            label="تأكيد الرمز الجديد", password=True, keyboard_type=ft.KeyboardType.NUMBER,
            max_length=8,
        )

        async def save(_):
            async def action():
                if enabled and not lock.verify_pin((current.value if current else "") or "", stored):
                    raise ValueError("رمز القفل الحالي غير صحيح")
                if (new_pin.value or "") != (confirm.value or ""):
                    raise ValueError("الرمزان الجديدان غير متطابقين")
                hashed = lock.hash_pin(new_pin.value or "")
                self.store.set_secret("app_lock_hash", hashed)
                self.lock_setup_open = False
                self.locked = False
                self.notice("فُعّل قفل التطبيق")
                self.render()
            await self.perform(action)

        controls = [*([current] if current is not None else []), new_pin, confirm]
        controls.append(ft.Row([
            ft.FilledButton("حفظ رمز القفل", icon=ft.Icons.LOCK, on_click=save),
            ft.TextButton("إلغاء", on_click=self._close_lock_setup),
        ], spacing=8))
        return self.card(
            "تعيين رمز القفل", "اختر رمزاً من 4 إلى 8 أرقام لا تشاركه مع أحد.",
            ft.Icons.PASSWORD_OUTLINED, controls,
        )

    def account_view(self):
        self.content.controls.append(ft.Container(
            ft.Row([
                ft.Container(
                    ft.Image(src="logo.png", width=68, height=68, fit=ft.ImageFit.CONTAIN),
                    padding=8, border_radius=22,
                    bgcolor=ft.Colors.with_opacity(0.14, theme.PRIMARY),
                ),
                ft.Column([
                    ft.Text("NanoChat", size=22, weight=ft.FontWeight.BOLD),
                    ft.Text(f"الإصدار {__version__} • العالم أقرب مما تتخيل", size=11,
                            color=ft.Colors.ON_SURFACE_VARIANT),
                    ft.Row([
                        ui.status_chip("E2EE", "#86EFAC", ft.Icons.LOCK_OUTLINE),
                        ui.status_chip("محلي أولاً", "#BAE6FD", ft.Icons.OFFLINE_BOLT_OUTLINED),
                    ], spacing=6),
                ], spacing=3, expand=True),
            ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=16, border_radius=24,
            gradient=ft.LinearGradient(
                colors=[ft.Colors.with_opacity(0.18, theme.PRIMARY), ft.Colors.SURFACE_CONTAINER_HIGHEST]
            ),
            border=ft.border.all(1, ft.Colors.with_opacity(0.28, ft.Colors.OUTLINE_VARIANT)),
        ))
        if self.show_admin and self.is_admin:
            self._admin_view()
            return
        if not self.settings.configured:
            self.content.controls.append(self.card(
                "ربط الخدمات", "أضف رابط Supabase والمفتاح العام كمتغيرات بيئة. دليل الإعداد: docs/DEPLOY_AR.md",
                ft.Icons.CLOUD_OUTLINED,
            ))
        if not self.api.user_id:
            self._login_view()
            return
        name = ft.TextField(label="الاسم", value=self.profile.get("display_name", ""), max_length=60)
        username = ft.TextField(label="اسم المستخدم بالإنجليزية", value=self.profile.get("username") or "", max_length=24)
        discover = ft.Switch(label="السماح بالعثور عليّ بالمعرّف والاسم", value=self.profile.get("discoverable", False))
        current_country = (self.profile.get("country_code") or "").upper()
        country = ft.Dropdown(
            label="الدولة (تظهر في Nano Fly وOcean)",
            value=current_country if current_country else None,
            options=[ft.dropdown.Option(code, text=label) for code, label in country_options()],
            expand=True,
        )

        async def save(_):
            async def action():
                await self.api.rpc("update_profile", new_name=name.value or "", new_username=username.value or "",
                                   allow_discovery=discover.value)
                if country.value:
                    await self.api.rpc(
                        "set_country", new_code=country.value,
                        new_name=country_name(country.value),
                    )
                await self.refresh_data()
                self.notice("تم حفظ ملفك")
            await self.perform(action)

        async def logout(_):
            async def action():
                token = self.push_token
                if token:
                    try:
                        await self.api.rpc("unregister_device_token", old_token=token)
                    except CloudError:
                        pass
                    self._push_registered_token = ""
                try:
                    await self.api.sign_out()
                finally:
                    self._forget_session()
                    self.profile, self.contacts, self.stories, self.search_results = {}, [], [], []
                    self.blocked, self.bottle, self.peer = [], None, None
                    self._bottle_loaded = False
                    self.passport = {"trips": 0, "partners": 0}
                    self.icebreaker, self.confirm_delete = "", False
                    self.trip_waiting = False
                    self.ocean_selected = None
                    self.is_admin = False
                    self.show_admin = False
                    self.admin_reports = []
                    self.admin_usage = {}
                    self.login_recovery = False
                    self.login_recovery_verified = False
                    self.login_code_sent = False
                    self.login_email = ""
                    self.draft = ""
                    self.render()
            await self.perform(action)

        password = ft.TextField(
            label="كلمة مرور جديدة", password=True, can_reveal_password=True, max_length=72,
        )

        async def save_password(_):
            async def action():
                password_value = password.value or ""
                if len(password_value) < 8:
                    raise ValueError("اختر كلمة مرور من 8 أحرف على الأقل")
                await self.api.update_password(password_value)
                password.value = ""
                self.notice("تم حفظ كلمة المرور")
                self.render()
            await self.perform(action)

        self.content.controls.extend([
            ui.section_label("الملف الشخصي", "بياناتك التي تظهر للأصدقاء وفي Fly وOcean"),
            ft.Text(f"Nano ID: {self.profile.get('nano_id', '…')} • {self._country_label()}", selectable=True),
            name, username, country, discover, ft.FilledButton("حفظ الملف", icon=ft.Icons.SAVE_OUTLINED, on_click=save),
            *self._admin_entry_card(),
            ui.section_label("الأمان والخصوصية", "مفاتيح جهازك وحالة التشفير"),
            self.card(
                "الخصوصية", "ملخص سريع لحماية بياناتك",
                ft.Icons.SHIELD_OUTLINED, [
                    ft.Text("الجلسة محفوظة على هذا الجهاز وتُستعاد تلقائياً عند إعادة تشغيل التطبيق."),
                    ft.Text(f"مفتاح التشفير لهذا الجهاز: {self.identity.fingerprint}…", selectable=True),
                    ft.Text("الرسائل النصية مشفرة من طرف إلى طرف، ومحتوى SQLite المحلي مشفر بمفتاح الجهاز."),
                ],
            ),
            self._lock_card(),
            self.card(
                "كلمة المرور", "عيّن كلمة مرور للدخول بها لاحقاً؛ يمكن استعادتها برمز البريد.",
                ft.Icons.KEY, [password, ft.FilledTonalButton("حفظ كلمة المرور", on_click=save_password)],
            ),
            ui.section_label("التطبيق", "التحديثات والمظهر والإشعارات"),
            self._update_card(),
            self._notification_prefs_card(),
            ui.section_label("البيانات", "النسخ الاحتياطي والتخزين المحلي"),
            self._backup_card(),
            self._storage_card(),
            ft.Row([
                ft.TextButton("تسجيل الخروج", icon=ft.Icons.LOGOUT, on_click=logout),
                ft.TextButton("إعادة عرض التعريف", icon=ft.Icons.RESTART_ALT, on_click=self.restart_onboarding),
            ], alignment=ft.MainAxisAlignment.CENTER, spacing=8, wrap=True),
        ])
        if self.blocked:
            self.content.controls.append(ft.Text("المستخدمون المحظورون", size=18, weight=ft.FontWeight.BOLD))
            for person in self.blocked:
                async def unblock(_, target=person):
                    async def action():
                        await self.api.rpc("unblock_user", peer_id=target["id"])
                        await self.refresh_data()
                        self.notice("أُلغي الحظر")
                    await self.perform(action)
                self.content.controls.append(self.card(
                    person["display_name"], f"Nano ID: {person['nano_id']}", ft.Icons.BLOCK,
                    [ft.TextButton("إلغاء الحظر", on_click=unblock)],
                ))

        async def delete_account(_):
            async def action():
                await self.api.rpc("delete_my_account")
                account = self.api.user_id
                self.store.forget_account(account)
                self.api.session, self.api.expires_at = {}, 0
                self._forget_session()
                self.profile, self.contacts, self.stories, self.search_results = {}, [], [], []
                self.blocked, self.bottle, self.peer = [], None, None
                self.passport = {"trips": 0, "partners": 0}
                self.icebreaker, self.confirm_delete = "", False
                self.trip_waiting = False
                self.ocean_selected = None
                self.is_admin = False
                self.show_admin = False
                self.admin_reports = []
                self.admin_usage = {}
                self.login_recovery = False
                self.login_recovery_verified = False
                self.login_code_sent = False
                self.login_email = ""
                self.draft = ""
                self.notice("حُذف حسابك وبياناتك نهائياً")
                self.render()
            await self.perform(action)

        if self.confirm_delete:
            self.content.controls.append(self.card(
                "تأكيد حذف الحساب", "سيُحذف حسابك وملفك وجهات اتصالك ورسائلك المؤقتة وحالاتك وعبواتك نهائياً.",
                ft.Icons.WARNING_AMBER, [
                    ft.Row([
                        ft.FilledButton("تأكيد الحذف النهائي", on_click=delete_account),
                        ft.TextButton("إلغاء", on_click=self._cancel_delete),
                    ]),
                ],
            ))
        else:
            self.content.controls.append(self.card(
                "حذف الحساب", "حذف نهائي لحسابك وبياناتك من الخدمة.", ft.Icons.DELETE_OUTLINE,
                [ft.TextButton("حذف حسابي", on_click=self._ask_delete)],
            ))

    def _ask_delete(self, _):
        self.confirm_delete = True
        self.render()

    def _cancel_delete(self, _):
        self.confirm_delete = False
        self.render()

    async def perform(self, action):
        if self.busy:
            return
        self.busy = True
        try:
            await action()
        except (CloudError, ValueError) as exc:
            self.notice(str(exc))
        except Exception:
            self.notice("حدث خطأ غير متوقع. لم نعرض تفاصيل داخلية حفاظاً على بيانات الجلسة")
        finally:
            self.busy = False

    async def refresh_data(self):
        self._load_picked_bottle()
        sync_error = None
        try:
            await self.api.sync(self.store)
        except CloudError as exc:
            sync_error = exc
        try:
            profiles = await self.api.rpc("my_profile")
            self.profile = profiles[0] if profiles else {}
            if self.profile.get("public_key") != self.identity.public_key:
                await self.api.rpc("set_public_key", new_key=self.identity.public_key)
                self.profile["public_key"] = self.identity.public_key
            self.contacts = await self.api.rpc("contact_list")
            self.stories = await self.api.rpc("story_feed")
            self.blocked = await self.api.rpc("blocked_users")
            try:
                self.my_bottles_remote = await self.api.rpc("my_bottles_v2") or []
            except Exception:
                try:
                    self.my_bottles_remote = await self.api.rpc("my_bottles") or []
                except Exception:
                    pass
            try:
                self.trip_history = await self.api.rpc("trip_history") or []
            except Exception:
                pass
            passport = await self.api.rpc("trip_passport")
            self.passport = passport[0] if passport else {"trips": 0, "partners": 0}
            try:
                self.is_admin = bool(await self.api.rpc("is_admin"))
            except CloudError:
                self.is_admin = False
            if not self.is_admin:
                self.show_admin = False
            try:
                rows = await self.api.rpc("get_notification_preferences")
                if rows:
                    self.notification_prefs = rows[0]
                muted_rows = await self.api.rpc("muted_peer_ids")
                for row in muted_rows or []:
                    self.store.set_conversation_flag(self.api.user_id, str(row["peer_id"]), "muted", True)
            except Exception:
                pass
            if self.push_token and self.push_token != self._push_registered_token:
                if hasattr(self.page, "run_task"):
                    self.page.run_task(self._register_push_token, self.push_token)
        finally:
            self.render()
        if sync_error is not None:
            raise sync_error

    async def refresh_click(self, _):
        await self.perform(self.refresh_data)

    async def sync_loop(self):
        delay = 8
        while True:
            try:
                await asyncio.wait_for(self._sync_wakeup.wait(), timeout=delay)
                self._sync_wakeup.clear()
            except asyncio.TimeoutError:
                pass
            if not self.connected or not self.api.user_id or self.busy:
                continue
            self.busy = True
            try:
                received = await self.api.sync(self.store)
                try:
                    await self.api.sync_receipts(self.store)
                except CloudError:
                    pass
                if self.peer and received:
                    await self._mark_read(self.peer["id"])
                if self.trip_waiting:
                    await self._trip_poll()
                if received:
                    if self.peer and self.tab == 0:
                        self._refresh_conversation_messages()
                    elif self.tab == 0:
                        self.render()
                    else:
                        self._refresh_unread_badge()
                    muted = {
                        peer for peer, flags in self.store.conversation_flags(self.api.user_id).items()
                        if flags.get("muted")
                    }
                    incoming = getattr(self.api, "last_received", [])
                    if not incoming or any(message.get("sender_id") not in muted for message in incoming):
                        self._notify_new_messages(received)
                delay = 3 if self.peer or self.tab in (0, 1) else 8
            except CloudError:
                delay = min(delay * 2, 120)
            finally:
                self.busy = False


def main(page: ft.Page):
    NanoChat(page).start()


def run():
    assets = Path(__file__).resolve().parent.parent / "assets"
    if assets.is_dir():
        ft.app(target=main, assets_dir=str(assets))
    else:
        ft.app(target=main)


if __name__ == "__main__":
    run()
