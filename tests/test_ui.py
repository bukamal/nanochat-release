import flet as ft

from nanochat.main import (
    MAP_HEIGHT, MAP_WIDTH, ONBOARDING_PAGES, NanoChat, bottle_position, city_by_name, route_point,
)


class Page:
    """Exercise real Flet control constructors without a Flutter display."""

    def __init__(self):
        self.controls = []

    def add(self, control):
        self.controls.append(control)

    def update(self):
        pass

    def run_task(self, handler, *args, **kwargs):
        if hasattr(handler, "close"):
            handler.close()


def test_splash_overlay_pulses_and_hides(tmp_path, monkeypatch):
    import asyncio

    class OverlayPage(Page):
        def __init__(self):
            super().__init__()
            self.overlay = []
            self.tasks = []

        def run_task(self, handler, *args, **kwargs):
            self.tasks.append(getattr(handler, "__name__", ""))
            if hasattr(handler, "close"):
                handler.close()

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    page = OverlayPage()
    app = NanoChat(page)
    app.start()
    assert app._splash_overlay in page.overlay
    assert app._splash_active
    assert "_splash_pulse" in page.tasks
    asyncio.run(app._hide_splash())
    assert app._splash_overlay is None
    assert not app._splash_active
    assert app._splash_overlay not in page.overlay
    app.store.close()


def test_design_system_components_and_smart_replies():
    from nanochat import theme, ui
    from nanochat.main import smart_replies

    assert smart_replies("كيف حالك؟") == ["نعم", "لا", "سأفكر في الأمر"]
    assert smart_replies("شكراً جزيلاً")[0] == "العفو"
    assert smart_replies("رسالة عادية") == ["شكراً", "رائع", "كيف حالك؟"]
    assert isinstance(ui.card("عنوان", "وصف", ft.Icons.INFO, []), ft.Control)
    assert isinstance(ui.pill("فلتر", active=True), ft.Control)
    assert isinstance(ui.empty_state(ft.Icons.CHAT, "فارغ", "لا شيء"), ft.Control)
    assert isinstance(ui.brief_card([("x", 1, ft.Icons.CHAT, theme.PRIMARY)]), ft.Control)
    sheet = ui.quick_action_sheet([
        (ft.Icons.CHAT, "محادثة", "وصف", lambda _: None, theme.PRIMARY),
    ])
    assert isinstance(sheet, ft.BottomSheet)


def test_app_lock_overlay_and_pin_setup_render(tmp_path, monkeypatch):
    import asyncio

    from nanochat import lock

    class LockPage(Page):
        def __init__(self):
            super().__init__()
            self.overlay = []

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    page = LockPage()
    app = NanoChat(page)
    app.finish_onboarding()
    app.store.set_secret("app_lock_hash", lock.hash_pin("1234"))
    app.locked = True
    app._show_lock()
    assert app._lock_overlay in page.overlay
    app._lock_input.value = "9999"
    app._unlock()
    assert app.locked is True
    assert "غير صحيح" in app._lock_error_text.value
    app._lock_input.value = "1234"
    app._unlock()
    assert app.locked is False
    assert app._lock_overlay not in page.overlay
    app.lock_setup_open = True
    app.tab = 4
    app.render()
    assert app.content.controls
    asyncio.run(app.perform(lambda: None))
    app.store.close()


def test_biometric_unlock_uses_native_bridge(tmp_path, monkeypatch):
    import asyncio

    from nanochat import lock

    class LockPage(Page):
        def __init__(self):
            super().__init__()
            self.overlay = []

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    page = LockPage()
    app = NanoChat(page)
    app.finish_onboarding()
    app.store.set_secret("app_lock_hash", lock.hash_pin("1234"))
    app.store.set_setting("app_lock_biometric", "1")
    app.locked = True
    app._show_lock()
    assert app._lock_overlay in page.overlay

    async def available():
        return True

    async def authenticate():
        return "ok"

    app.push.biometric_available = available
    app.push.biometric_authenticate = authenticate
    asyncio.run(app._biometric_unlock())
    assert app.locked is False
    assert app._lock_overlay not in page.overlay

    async def authenticate_failed():
        return "failed"

    app.locked = True
    app._show_lock()
    app.push.biometric_authenticate = authenticate_failed
    asyncio.run(app._biometric_unlock())
    assert app.locked is True
    assert "لم يكتمل" in app._lock_error_text.value
    app.store.close()


def test_global_search_and_auto_lock_lifecycle(tmp_path, monkeypatch):
    import time
    from types import SimpleNamespace

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000}
    app.contacts = [{"id": "bob", "nano_id": 10000001, "display_name": "Bob",
                     "status": "accepted", "incoming": True}]
    app.store.queue("alice", "bob", "رسالة عن السفر")
    app.store.save_note("فكرة سفر جديدة")
    app.store.save_bottle("alice", "b1", "عبوة سفر")
    app.show_search = True
    app.global_search_query = "سفر"
    app.render()
    assert app.content.controls
    app.global_search_query = ""
    app.render()
    assert app.content.controls
    app.show_search = False
    app.render()

    app.store.set_secret("app_lock_hash", "hash-placeholder")
    app._background_since = time.time() - 60
    app.on_lifecycle(SimpleNamespace(state=ft.AppLifecycleState.RESUME))
    assert app.locked is True
    app._set_auto_lock(False)
    assert app.store.get_setting("app_lock_auto") == "0"
    app.store.close()


def test_reactions_and_disappearing_messages(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000}
    app.peer = {"id": "bob", "nano_id": 10000001, "display_name": "Bob"}
    target = app.store.queue("alice", "bob", "رسالة")
    reaction = json.dumps({"kind": "reaction", "target": target, "emoji": "❤️"}, ensure_ascii=False)
    assert app._reaction_descriptor(reaction)["emoji"] == "❤️"
    assert app._message_text(reaction) == "تفاعل ❤️"
    app.store.queue("alice", "bob", reaction)
    timer = json.dumps({"kind": "timer", "seconds": 60})
    assert app._timer_descriptor(timer)["seconds"] == 60
    app.store.queue("alice", "bob", timer)
    app.tab = 0
    app.render()
    assert app.content.controls
    app.selected_message_id = target
    app.render()
    assert app.content.controls
    app.timer_panel_open = True
    app.render()
    assert app.content.controls
    app.store.set_setting("disappear_alice_bob", "60")
    old = {
        "id": "old-message", "body": "قديمة", "state": "received",
        "created_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
    }
    visible, seconds = app._sync_disappearing("alice", "bob", [old])
    assert seconds == 60
    assert visible == []
    app.store.close()


def test_pinned_messages_and_media_gallery_render(tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000}
    app.peer = {"id": "bob", "nano_id": 10000001, "display_name": "Bob"}
    first = app.store.queue("alice", "bob", "رسالة مثبتة")
    media = json.dumps({
        "kind": "media", "id": "m1", "key": "k", "path": "p",
        "name": "photo.jpg", "mime": "image/jpeg", "size": 10,
    }, ensure_ascii=False)
    app.store.queue("alice", "bob", media)
    app.store.pin_message("alice", "bob", first)
    assert first in app.store.pinned_message_ids("alice", "bob")
    app.tab = 0
    app.render()
    assert app.content.controls
    app.media_gallery_open = True
    app.render()
    assert app.content.controls
    app.store.unpin_message("alice", "bob", first)
    assert first not in app.store.pinned_message_ids("alice", "bob")
    app.store.close()


def test_bottle_time_left_labels():
    from datetime import datetime, timedelta, timezone
    from nanochat.main import bottle_time_left

    now = datetime.now(timezone.utc)
    assert bottle_time_left((now - timedelta(days=8)).isoformat()).startswith("انتهت")
    assert "يوم" in bottle_time_left((now - timedelta(days=1)).isoformat())
    assert "ساعة" in bottle_time_left((now - timedelta(hours=2)).isoformat())
    from nanochat.main import capsule_time_left
    assert "يوم" in capsule_time_left((now + timedelta(days=2)).isoformat())
    assert capsule_time_left((now - timedelta(hours=1)).isoformat()) == ""


def test_views_construct_without_cloud_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.start()
    app.finish_onboarding()
    for tab in range(4):
        app.tab = tab
        app.render()
        assert app.content.controls
        assert all(isinstance(control, ft.Control) for control in app.content.controls)
    app.show_notes(None)
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000}
    app.contacts = [{"id": "bob", "nano_id": 10000001, "display_name": "Bob",
                     "status": "accepted", "incoming": True}]
    for tab in [0, 1, 2, 3]:
        app.tab = tab
        app.render()
    app.is_admin = True
    app.show_admin = True
    app.admin_reports = [
        {"id": "r1", "reporter_name": "Alice", "subject_name": "Bob",
         "reason": "إزعاج متكرر", "status": "open"},
        {"id": "r2", "reporter_name": "Carol", "subject_name": "Bob",
         "reason": "محتوى غير مناسب", "status": "dismissed"},
    ]
    app.admin_usage = {"profiles": 10, "bottles_active": 2, "stories_active": 1,
                       "envelopes_pending": 3, "reports_open": 1}
    app.tab = 4
    app.render()
    assert app.content.controls
    app.show_admin = False
    app.is_admin = False
    app.trip_waiting = True
    app.tab = 2
    app.render()
    app.trip_waiting = False
    app.blocked = [{"id": "carol", "nano_id": 10000002, "display_name": "Carol"}]
    app.tab = 4
    app.render()
    app.passport = {"trips": 3, "partners": 2}
    app.confirm_delete = True
    app.tab = 4
    app.render()
    app.confirm_delete = False
    app.peer = app.contacts[0]
    app.icebreaker = "ما آخر شيء جعلك تضحك؟"
    app.tab = 0
    app.store.queue("alice", "bob", "مرحباً")
    app.render()
    assert app.content.scroll is None
    assert app.message_list is not None
    assert app.jump_button is not None
    app.store.receive("alice", {"id": "incoming-1", "sender_id": "bob", "body": "رد",
                                "created_at": "2026-12-27T10:00:00+00:00"})
    app.peer = None
    app.render()
    assert app.unread_badge.visible is True
    assert app.unread_badge.content.value == "1"
    app.peer = {"id": "bob", "nano_id": 10000001, "display_name": "Bob"}
    app._on_typing_event({"from": "bob"})
    app.render()
    assert app.typing_peer_id == "bob"
    assert app.content.controls
    app.store.close()


def test_onboarding_completes_and_persists(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    assert app.onboarding_step == 0
    app.start()
    assert app.onboarding_step == 0
    for _ in range(len(ONBOARDING_PAGES)):
        app.next_onboarding(None)
    assert app.onboarding_step is None
    assert app.store.get_setting("onboarding_done") == "1"
    assert app.tab == 4
    app.store.close()
    reopened = NanoChat(Page())
    assert reopened.onboarding_step is None
    reopened.store.close()


def test_login_modes_and_recovery_construct(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.tab = 4
    app.render()
    assert app.login_mode == "otp"
    app._set_login_mode("password")
    app.render()
    assert app.content.controls
    app._start_recovery(None)
    assert app.login_recovery is True
    app.render()
    assert app.content.controls
    app.login_recovery_verified = True
    app.render()
    assert app.content.controls
    app._set_login_mode("otp")
    assert app.login_recovery is False
    app.store.close()


def test_fly_map_and_ocean_render_and_animate(tmp_path, monkeypatch):
    import asyncio

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000}
    app.store.save_bottle("alice", "bottle-1", "رسالة عائمة")
    app.tab = 2
    app.render()
    app.tab = 3
    app.render()
    assert app.store.bottles("alice")[0]["body"] == "رسالة عائمة"
    start = city_by_name(app.fly_departure)
    end = city_by_name(app.fly_destination)
    assert route_point(start, end, 0.0) == (start["x"], start["y"])
    mid_x, mid_y = route_point(start, end, 0.5)
    assert 0 <= mid_x <= 1 and mid_y <= 1
    asyncio.run(app._animate_flight())
    assert app.fly_progress == 1.0
    app._choose_fly_destination(app.fly_departure)
    assert app.fly_destination == app.fly_departure
    app.tab = 2
    app.render()
    assert app.content.controls
    x, y = bottle_position("bottle-1")
    assert 0 < x < 1 and 0 < y < 1
    assert MAP_WIDTH > 0 and MAP_HEIGHT > 0
    app.store.close()


def test_chat_list_filters_search_and_flags_render(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000}
    app.contacts = [
        {"id": "bob", "nano_id": 10000001, "display_name": "Bob", "status": "accepted", "incoming": True},
        {"id": "carol", "nano_id": 10000002, "display_name": "Carol", "status": "accepted", "incoming": True},
    ]
    app.store.save_draft("alice", "bob", "مسودة")
    app.store.set_conversation_flag("alice", "bob", "pinned", True)
    app.store.set_conversation_flag("alice", "carol", "muted", True)
    app.store.queue("alice", "bob", "رسالة عن السفر")
    app.tab = 0
    app.render()
    assert app.content.controls
    for filter_name in ["unread", "pinned", "muted", "archived", "all"]:
        app.chat_filter = filter_name
        app.render()
        assert app.content.controls
    app.chat_search = "السفر"
    app.render()
    assert app.content.controls
    app.store.close()


def test_wide_layout_splits_chat_list_and_conversation(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    page = Page()
    page.width = 1200
    app = NanoChat(page)
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000}
    app.contacts = [{"id": "bob", "nano_id": 10000001, "display_name": "Bob",
                     "status": "accepted", "incoming": True}]
    app.peer = app.contacts[0]
    app.tab = 0
    app.render()
    assert app.wide is True
    assert app.content.scroll is None
    assert app.message_list is not None
    assert app.content.controls
    app.store.close()


def test_reply_search_and_message_actions_render(tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.peer = {"id": "bob", "nano_id": 10000001, "display_name": "Bob"}
    original_id = app.store.queue("alice", "bob", "الرسالة الأصلية")
    reply = json.dumps({"kind": "reply", "text": "رد خاص", "reply_to": original_id},
                       ensure_ascii=False)
    app.store.queue("alice", "bob", reply)
    assert app._reply_descriptor(reply)["text"] == "رد خاص"
    assert app._message_text(reply) == "رد خاص"
    app.tab = 0
    app.render()
    app.search_mode = True
    app.search_query = "رد خاص"
    app.render()
    assert app.message_list is not None
    app.search_mode = False
    app.search_query = ""
    app.selected_message_id = original_id
    app.render()
    assert app.content.controls
    app.reply_to = {"id": original_id, "preview": "الرسالة الأصلية"}
    app.render()
    assert app.content.controls
    app.store.queue("alice", "bob", "رسالة جديدة")
    assert app._refresh_conversation_messages() is True
    assert app.message_list is not None
    app.store.close()


def test_nano_push_control_constructs():
    from nanochat.push import NanoPush

    push = NanoPush()
    assert push._get_control_name() == "nano_push"


def test_push_control_has_recording_methods():
    from nanochat.push import NanoPush

    push = NanoPush()
    assert hasattr(push, "start_recording")
    assert hasattr(push, "stop_recording")
    assert hasattr(push, "cancel_recording")
    assert hasattr(push, "install_apk")
    assert hasattr(push, "biometric_available")
    assert hasattr(push, "biometric_authenticate")
    assert hasattr(push, "play_audio")
    assert hasattr(push, "stop_audio")


def test_audio_mime_detected_without_system_database():
    from nanochat.main import NanoChat

    assert NanoChat._media_mime("voice.m4a") == "audio/mp4"
    assert NanoChat._is_audio_media({"name": "voice.m4a", "mime": "application/octet-stream"})
    assert NanoChat._message_text('{"kind":"media","id":"a","key":"k","path":"p","name":"voice.m4a","mime":"application/octet-stream"}') == "🎙️ رسالة صوتية"


def test_voice_media_cache_detection(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    media = {"id": "v2", "name": "voice.m4a", "mime": "audio/mp4", "size": 10, "duration_ms": 5000}
    target = app._media_cache_path(media)
    target.write_bytes(b"audio")
    assert app._cached_media_path(media) == target
    assert app.media_files["v2"] == target
    app.store.close()


def test_voice_media_controls_and_duration(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    assert app._format_duration(65000) == "1:05"
    assert app._format_duration(0) == "0:00"
    audio_path = tmp_path / "voice.m4a"
    audio_path.write_bytes(b"audio")
    app.media_files["v1"] = audio_path
    controls = app._media_controls({
        "id": "v1", "name": "voice.m4a", "mime": "audio/mp4",
        "size": 5000, "duration_ms": 12000,
    })
    assert controls
    app.store.close()


def test_story_reply_context_and_continent_destinations():
    import json

    from nanochat.main import FLY_CONTINENTS, NanoChat

    assert {item["name"] for item in FLY_CONTINENTS} >= {"أوروبا", "آسيا", "أفريقيا"}
    reply = json.dumps({"kind": "reply", "text": "جميل", "story_id": "s1", "story_preview": "حالة"})
    assert NanoChat._reply_descriptor(reply)["story_id"] == "s1"
    assert NanoChat._message_text(reply) == "جميل"


def test_story_tray_composer_and_viewer_render(tmp_path, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000}
    app.contacts = [{"id": "bob", "nano_id": 10000001, "display_name": "Bob",
                     "status": "accepted", "incoming": True}]
    expires = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    app.stories = [
        {"id": "s1", "author_id": "alice", "display_name": "Alice",
         "body": json.dumps({"kind": "story", "text": "حالتي", "bg": 1}, ensure_ascii=False),
         "expires_at": expires},
        {"id": "s2", "author_id": "bob", "display_name": "Bob",
         "body": "حالة بوب", "expires_at": expires},
    ]
    app.tab = 1
    app.render()
    assert app.content.controls
    app._open_story_composer()
    assert app.story_composer_open is True
    app.render()
    assert app.content.controls
    app._close_composer()
    app._open_story_viewer("bob")
    assert app.story_author_id == "bob"
    app.render()
    assert app.content.controls
    assert "s2" in app.store.viewed_story_ids("alice")
    app._story_next(None)
    app._close_story(None)
    assert app.story_author_id == ""
    app.render()
    app.store.close()


def test_media_descriptor_controls_render(tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.peer = {"id": "bob", "nano_id": 10000001, "display_name": "Bob"}
    descriptor = {
        "kind": "media", "id": "m1", "key": "key", "path": "alice/m1.bin",
        "name": "photo.png", "mime": "image/png", "size": 2048,
    }
    app.store.queue("alice", "bob", json.dumps(descriptor))
    app.tab = 0
    app.render()
    assert app.content.controls
    assert app._media_descriptor(json.dumps(descriptor))["id"] == "m1"
    assert app._media_descriptor("plain text") is None
    app.store.close()


class Storage:
    def __init__(self):
        self.data = {}

    def set(self, key, value):
        self.data[key] = value
        return True

    def get(self, key):
        return self.data.get(key)

    def remove(self, key):
        self.data.pop(key, None)
        return True


def test_session_uses_newest_timestamp_to_avoid_stale_token(tmp_path, monkeypatch):
    import json as jsonlib
    import time

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    page = Page()
    page.client_storage = Storage()
    app = NanoChat(page)
    app._save_session({"refresh_token": "newest"})
    page.client_storage.set("session.json", jsonlib.dumps(
        {"refresh_token": "stale", "updated_at": time.time() - 100}
    ))
    assert app._load_refresh_token() == "newest"
    app.store.close()


def test_multiple_media_files_are_processed(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    class RunPage(Page):
        def run_task(self, handler, *args, **kwargs):
            if getattr(handler, "__name__", "") == "perform":
                asyncio.run(handler(*args, **kwargs))
            elif hasattr(handler, "close"):
                handler.close()

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(RunPage())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.peer = {"id": "bob", "nano_id": 10000001, "display_name": "Bob"}
    sent = []

    async def fake_upload(path, name, peer):
        sent.append((name, peer["id"]))

    app._upload_and_send_media = fake_upload
    first = tmp_path / "one.png"
    second = tmp_path / "notes.txt"
    first.write_bytes(b"image")
    second.write_bytes(b"text")
    event = SimpleNamespace(files=[
        SimpleNamespace(name=first.name, path=str(first)),
        SimpleNamespace(name=second.name, path=str(second)),
    ])
    app._media_picked(event, app.peer)
    assert sent == [("one.png", "bob"), ("notes.txt", "bob")]
    app.store.close()


def test_session_persists_in_client_storage_and_sqlite_fallbacks(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    page = Page()
    page.client_storage = Storage()
    app = NanoChat(page)
    app._save_session({"refresh_token": "tok-storage"})
    app._session_path().unlink(missing_ok=True)
    app.store.delete_setting("session.json")
    assert app._load_refresh_token() == "tok-storage"
    app.store.set_secret("session.json", "tok-sqlite")
    page.client_storage.data.clear()
    app._session_path().unlink(missing_ok=True)
    assert app._load_refresh_token() == "tok-sqlite"
    app.store.close()
    reopened = NanoChat(Page())
    assert reopened._load_refresh_token() == "tok-sqlite"
    reopened._forget_session()
    assert reopened._load_refresh_token() == ""
    reopened.store.close()


def test_session_file_persists_and_forgets(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app._save_session({"refresh_token": "tok-1"})
    assert app._load_refresh_token() == "tok-1"
    session_path = tmp_path / "session.json"
    assert session_path.exists()
    assert (session_path.stat().st_mode & 0o777) == 0o600
    app._forget_session()
    assert app._load_refresh_token() == ""
    app.store.close()


def test_restore_session_renders_logged_in_even_when_sync_fails(tmp_path, monkeypatch):
    import asyncio

    from nanochat.cloud import CloudError

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NANOCHAT_SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("NANOCHAT_SUPABASE_KEY", "public")
    app = NanoChat(Page())
    app.finish_onboarding()

    async def restore_ok(token):
        app.api.session = {"user": {"id": "alice"}}
        return {"user": {"id": "alice"}}

    async def sync_fail(store):
        raise CloudError("offline", 0)

    async def fake_rpc(name, **params):
        if name == "my_profile":
            return [{"nano_id": 12345678, "public_key": app.identity.public_key}]
        if name in ("contact_list", "story_feed", "blocked_users"):
            return []
        if name == "trip_passport":
            return [{"trips": 0, "partners": 0}]
        if name == "is_admin":
            return False
        raise AssertionError(name)

    app._save_session({"refresh_token": "tok-3"})
    app.api.restore_session = restore_ok
    app.api.sync = sync_fail
    app.api.rpc = fake_rpc
    app.tab = 4
    app.render()
    asyncio.run(app.restore_session())
    assert app.api.user_id == "alice"
    assert app.profile["nano_id"] == 12345678
    assert app._load_refresh_token() == "tok-3"
    texts = [control.value for control in app.content.controls if isinstance(control, ft.Text)]
    assert any("Nano ID: 12345678" in str(value) for value in texts)
    assert "استُعيدت جلستك" in app.status.value
    app.store.close()


def test_restore_keeps_token_on_network_error_and_drops_on_auth_error(tmp_path, monkeypatch):
    import asyncio

    from nanochat.cloud import CloudError

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NANOCHAT_SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("NANOCHAT_SUPABASE_KEY", "public")
    app = NanoChat(Page())

    async def network_fail(token):
        raise CloudError("offline", 0)

    async def auth_fail(token):
        raise CloudError("bad token", 400)

    app._save_session({"refresh_token": "tok-2"})
    app.api.restore_session = network_fail
    asyncio.run(app.restore_session())
    assert app._load_refresh_token() == "tok-2"
    app.api.restore_session = auth_fail
    asyncio.run(app.restore_session())
    assert app._load_refresh_token() == ""
    app.store.close()


def test_countries_and_real_map_url():
    import base64
    from nanochat.countries import country_flag, country_label, country_name
    from nanochat.main import leaflet_url

    assert country_flag("SA") == "🇸🇦"
    assert country_name("EG") == "مصر"
    assert "السعودية" in country_label("SA")
    url = leaflet_url([
        {"lat": 24.0, "lon": 45.0, "label": "الرياض"},
        {"lat": 50.0, "lon": 15.0, "label": "أوروبا"},
    ])
    assert url.startswith("data:text/html;base64,")
    html = base64.b64decode(url.split(",", 1)[1]).decode("utf-8")
    assert "tile.openstreetmap.org" in html
    assert "الرياض" in html


def test_trip_poll_opens_chat_for_waiting_user(tmp_path, monkeypatch):
    import asyncio

    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.finish_onboarding()
    app.api.session = {"user": {"id": "alice"}}
    app.profile = {"nano_id": 10000000, "country_code": "SA", "country_name": "السعودية"}
    app.trip_waiting = True
    app.trip_mode = "session"

    async def no_refresh():
        return None

    async def fake_rpc(name, **params):
        if name == "trip_status":
            return [{"id": "bob", "nano_id": 10000001, "display_name": "Bob",
                     "country_code": "EG", "country_name": "مصر"}]
        raise AssertionError(name)

    app.refresh_data = no_refresh
    app.api.rpc = fake_rpc
    asyncio.run(app._trip_poll())
    assert app.trip_waiting is False
    assert app.peer["country_code"] == "EG"
    assert app.tab == 0
    app.store.close()


def test_bottle_media_descriptor_and_asset():
    import json
    from pathlib import Path
    from nanochat.main import bottle_media_descriptor, bottle_text

    body = json.dumps({"kind": "bottle_media", "id": "m1", "key": "k", "path": "p",
                       "mime": "image/jpeg", "text": "غروب"})
    media = bottle_media_descriptor(body)
    assert media and media["id"] == "m1"
    assert bottle_text(body) == "غروب"
    assert (Path("src/assets/world_map.png")).exists()
