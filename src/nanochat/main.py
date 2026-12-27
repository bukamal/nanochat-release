"""Arabic-first responsive Flet client. No simulated users or fake delivery."""

import asyncio
import json
import random
from datetime import datetime
from pathlib import Path

import flet as ft

from nanochat import __version__, theme
from nanochat.cloud import CloudError, SupabaseAPI
from nanochat.config import Settings, data_directory
from nanochat.crypto import Identity
from nanochat.local import LocalStore

INTERESTS = ["", "سفر", "تقنية", "رياضة", "موسيقى", "قراءة", "ألعاب", "لغات", "فن", "طبخ"]
LANGUAGES = ["العربية", "الإنجليزية", "الفرنسية", "التركية", "الإسبانية", "الألمانية"]
ICEBREAKERS = [
    "لو استطعت السفر الآن، إلى أي بلد ستذهب؟",
    "ما الشيء الذي تتمنى أن يعرفه العالم عن بلدك؟",
    "ما آخر شيء جعلك تضحك؟",
    "ما الوجبة التي تنصحني بتجربتها؟",
    "ما أفضل مكان زرته في حياتك؟",
    "ما الكتاب أو الفيلم الذي غيّر نظرتك للحياة؟",
]
SESSION_FILE = "session.json"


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
        self.trip_waiting = False
        self.trip_language = "العربية"
        self.trip_interest = ""
        self.passport = {"trips": 0, "partners": 0}
        self.icebreaker = ""
        self.confirm_delete = False
        self.api.on_session_changed = self._save_session
        self.draft = ""
        self.busy = False
        self.connected = True
        self.status = ft.Text("", size=12)
        self.content = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO)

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
        self.nav = ft.NavigationBar(
            selected_index=0,
            on_change=self.navigate,
            destinations=[
                ft.NavigationBarDestination(icon=ft.Icons.CHAT_BUBBLE_OUTLINE, label="المحادثات"),
                ft.NavigationBarDestination(icon=ft.Icons.AUTO_AWESOME, label="الحالات"),
                ft.NavigationBarDestination(icon=ft.Icons.PUBLIC, label="اكتشف"),
                ft.NavigationBarDestination(icon=ft.Icons.PERSON_OUTLINE, label="حسابي"),
            ],
        )
        header = ft.Container(
            content=ft.Column([
                ft.Row([
                    ft.Image(src="logo.png", width=44, height=44, fit=ft.ImageFit.CONTAIN),
                    ft.Column([ft.Text("NanoChat", size=26, weight=ft.FontWeight.BOLD, color="white"),
                               ft.Text("العالم أقرب مما تتخيل", color="white", size=12)], expand=True),
                    ft.IconButton(ft.Icons.DARK_MODE_OUTLINED, icon_color="white", on_click=self.toggle_theme),
                ]),
                ft.Text("محادثات محلية • صداقات عالمية • رسائل من البحر", color="white", size=12),
            ]),
            gradient=ft.LinearGradient(colors=[theme.PRIMARY, theme.BLUE, theme.PURPLE]),
            padding=22,
            border_radius=ft.border_radius.only(bottom_left=28, bottom_right=28),
        )
        p.add(ft.SafeArea(ft.Column([
            header,
            ft.Container(self.status, padding=ft.padding.symmetric(horizontal=20, vertical=6)),
            ft.Container(self.content, padding=16, expand=True), self.nav,
        ], spacing=0, expand=True), expand=True))
        self.render()
        p.run_task(self.restore_session())
        p.run_task(self.sync_loop)

    def disconnected(self, _):
        self.connected = False

    def reconnected(self, _):
        self.connected = True

    def notice(self, text: str):
        self.status.value = text
        self.page.update()

    def _session_path(self):
        return data_directory() / SESSION_FILE

    def _save_session(self, session: dict):
        token = session.get("refresh_token")
        if not token:
            return
        try:
            path = self._session_path()
            path.write_text(json.dumps({"refresh_token": token}), encoding="utf-8")
            path.chmod(0o600)
        except OSError:
            pass

    def _load_refresh_token(self) -> str:
        try:
            data = json.loads(self._session_path().read_text(encoding="utf-8"))
            return data.get("refresh_token") or ""
        except (OSError, ValueError):
            return ""

    def _forget_session(self):
        try:
            self._session_path().unlink()
        except OSError:
            pass

    async def restore_session(self):
        if not self.settings.configured:
            return
        token = self._load_refresh_token()
        if not token:
            return
        try:
            await self.api.restore_session(token)
        except CloudError as exc:
            if exc.auth_invalid:
                self._forget_session()
            return
        try:
            await self.refresh_data()
            self.notice("مرحباً بعودتك إلى NanoChat")
        except CloudError:
            pass

    def toggle_theme(self, _):
        self.page.theme_mode = (
            ft.ThemeMode.LIGHT if self.page.theme_mode == ft.ThemeMode.DARK else ft.ThemeMode.DARK
        )
        self.page.update()

    def navigate(self, event):
        self.tab = int(event.control.selected_index)
        self.peer = None
        self.draft = ""
        self.render()

    @staticmethod
    def card(title, subtitle, icon=ft.Icons.INFO_OUTLINE, controls=None):
        return ft.Card(ft.Container(ft.Column([
            ft.Row([ft.Icon(icon, color=theme.PRIMARY),
                    ft.Text(title, weight=ft.FontWeight.BOLD, size=18, expand=True)]),
            ft.Text(subtitle, size=13), *(controls or []),
        ], spacing=12), padding=20, border_radius=20))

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
        if self.tab == 0:
            self.chat_view()
        elif self.tab == 1:
            self.story_view()
        elif self.tab == 2:
            self.explore_view()
        else:
            self.account_view()
        self.page.update()

    def chat_view(self):
        if self.peer:
            self.conversation_view()
            return
        self.content.controls.append(self.card(
            "مساحتك الخاصة", "دوّن أفكارك محلياً؛ تعمل هذه المساحة دون حساب أو إنترنت.",
            ft.Icons.BOOKMARK_OUTLINE, [ft.TextButton("فتح الرسائل المحفوظة", on_click=self.show_notes)],
        ))
        if not self.api.user_id:
            self.content.controls.append(self.card(
                "ابدأ محادثتك الأولى", "سجّل الدخول ثم ابحث بمعرّف Nano ID أو اسم المستخدم.",
                ft.Icons.CHAT_OUTLINED, [ft.FilledButton("تسجيل الدخول", on_click=self.go_account)],
            ))
            return
        query = ft.TextField(label="Nano ID أو @username", expand=True, max_length=24)

        async def search(_):
            async def action():
                self.search_results = await self.api.rpc("search_users", query=query.value or "")
                self.render()
            await self.perform(action)

        self.content.controls.extend([
            ft.Row([query, ft.IconButton(ft.Icons.SEARCH, on_click=search)]),
            ft.TextButton("تحديث جهات الاتصال والرسائل", on_click=self.refresh_click),
        ])
        for result in self.search_results:
            async def request(_, person=result):
                async def action():
                    await self.api.rpc("request_contact", peer_id=person["id"])
                    await self.refresh_data()
                    self.notice("أُرسل طلب التواصل")
                await self.perform(action)
            self.content.controls.append(self.card(
                result["display_name"], f"Nano ID: {result['nano_id']}", ft.Icons.PERSON_ADD,
                [ft.TextButton("طلب تواصل", on_click=request)],
            ))
        account = self.api.user_id
        for contact in self.contacts:
            if contact["status"] == "accepted":
                self._accepted_contact_tile(account, contact)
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
            self.content.controls.append(self.card(
                contact["display_name"],
                {"accepted": "صديق", "pending": "طلب تواصل معلق", "rejected": "طلب مرفوض"}[contact["status"]],
                ft.Icons.PERSON_OUTLINE, [ft.Row(buttons)],
            ))
        if not self.contacts:
            self.content.controls.append(ft.Text("لا توجد جهات اتصال بعد. لن نعرض مستخدمين وهميين."))

    def _accepted_contact_tile(self, account: str, contact: dict):
        last = self.store.last_message(account, contact["id"])
        unread = self.store.unread_count(account, contact["id"])
        if last:
            preview = ("أنت: " if last["outgoing"] else "") + last["body"].replace("\n", " ")
            if len(preview) > 48:
                preview = preview[:47] + "…"
            subtitle = preview
        else:
            subtitle = "ابدأ المحادثة"

        def open_chat(_, person=contact):
            self.peer = person
            self.draft = ""
            self.icebreaker = ""
            self.render()

        badge = ft.Container(
            ft.Text(str(unread), color="white", size=11, weight=ft.FontWeight.BOLD),
            bgcolor=theme.PRIMARY, border_radius=10,
            padding=ft.padding.symmetric(horizontal=7, vertical=2),
        )
        tile = ft.Card(ft.Container(ft.Row([
            self._avatar(contact["display_name"]),
            ft.Column([
                ft.Text(contact["display_name"], weight=ft.FontWeight.BOLD, size=16),
                ft.Text(subtitle, size=12, max_lines=1),
            ], expand=True, spacing=2),
            ft.Column([
                ft.Text(self._short_time(last["created_at"]) if last else "", size=10),
                badge if unread else ft.Container(),
            ], horizontal_alignment=ft.CrossAxisAlignment.END, spacing=4),
        ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=14, border_radius=20, on_click=open_chat),
        )
        self.content.controls.append(tile)

    def conversation_view(self):
        peer = self.peer
        account = self.api.user_id
        if account:
            self.store.mark_seen(account, peer["id"])
        self.content.controls.extend([
            ft.TextButton("العودة إلى المحادثات", on_click=self.back_chats),
            ft.Row([self._avatar(peer["display_name"]),
                    ft.Text(peer["display_name"], size=24, weight=ft.FontWeight.BOLD, expand=True)]),
            ft.Row([ft.Icon(ft.Icons.LOCK, size=14, color=ft.Colors.GREEN),
                    ft.Text("الرسائل مشفرة من طرف إلى طرف — الخادم لا يقرأ محتواها", size=11)]),
        ])
        if self.icebreaker:
            self.content.controls.append(self.card("❄️ كسر الجليد", self.icebreaker, ft.Icons.LIGHTBULB_OUTLINE))
        for message in self.store.conversation(account, peer["id"]):
            label = {"pending": "بانتظار الإرسال", "sent": "وصلت إلى خادم التسليم", "received": "محفوظة محلياً"}
            self.content.controls.append(ft.Container(
                ft.Column([
                    ft.Text(message["body"], selectable=True),
                    ft.Row([
                        ft.Text(label[message["state"]], size=10),
                        ft.Text(self._short_time(message["created_at"]), size=10),
                    ], spacing=6),
                ]),
                bgcolor=theme.PRIMARY if message["outgoing"] else theme.BLUE,
                padding=14, border_radius=18,
                margin=ft.margin.only(left=32 if message["outgoing"] else 0,
                                      right=0 if message["outgoing"] else 32),
            ))
        composer = ft.TextField(label="اكتب رسالة", multiline=True, max_length=4000, expand=True,
                                value=self.draft)

        def keep_draft(_):
            self.draft = composer.value or ""

        composer.on_change = keep_draft

        async def send(_):
            async def action():
                self.store.queue(account, peer["id"], composer.value or "")
                self.draft = ""
                composer.value = ""
                self.render()
                await self.api.sync(self.store)
                self.render()
            await self.perform(action)

        async def unfriend(_):
            async def action():
                await self.api.rpc("remove_contact", peer_id=peer["id"])
                self.peer = None
                self.draft = ""
                await self.refresh_data()
                self.notice("أُزيلت الصداقة")
            await self.perform(action)

        async def block(_):
            async def action():
                await self.api.rpc("block_user", peer_id=peer["id"])
                self.peer = None
                self.draft = ""
                await self.refresh_data()
                self.notice("تم الحظر")
            await self.perform(action)

        reason = ft.TextField(label="سبب الإبلاغ", max_length=1000)

        async def report(_):
            async def action():
                await self.api.rpc("report_user", peer_id=peer["id"], report_reason=reason.value or "")
                self.notice("تم إرسال البلاغ للمراجعة")
            await self.perform(action)

        self.content.controls.extend([
            ft.Row([composer, ft.IconButton(ft.Icons.SEND_ROUNDED, on_click=send)]),
            ft.Row([ft.TextButton("إزالة الصديق", on_click=unfriend),
                    ft.TextButton("حظر هذا المستخدم", on_click=block)]),
            reason, ft.TextButton("إرسال بلاغ", on_click=report),
        ])

    def back_chats(self, _):
        self.peer = None
        self.draft = ""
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
            ft.TextButton("العودة", on_click=self.back_chats),
            ft.Text("الرسائل المحفوظة على هذا الجهاز", size=22), field,
            ft.FilledButton("حفظ محلياً", on_click=save),
        ])
        for note in self.store.notes():
            self.content.controls.append(self.card(note["body"], note["created_at"][:16], ft.Icons.BOOKMARK))
        self.page.update()

    def story_view(self):
        field = ft.TextField(label="شارك لحظة نصية", multiline=True, max_length=700)

        async def publish(_):
            async def action():
                await self.api.rpc("publish_story", message_body=field.value or "")
                await self.refresh_data()
                self.notice("نُشرت حالتك لمدة 24 ساعة")
            await self.perform(action)

        self.content.controls.append(self.card(
            "لحظات تدوم يوماً", "تظهر الحالة للأصدقاء المقبولين فقط، وتنتهي بعد 24 ساعة.",
            ft.Icons.AUTO_AWESOME, [field, ft.FilledButton("نشر الحالة", on_click=publish),
                                    ft.TextButton("تحديث الحالات", on_click=self.refresh_click)],
        ))
        for story in self.stories:
            self.content.controls.append(self.card(story["display_name"], story["body"], ft.Icons.CIRCLE_OUTLINED))

    def explore_view(self):
        self._fly_card()
        message = ft.TextField(label="رسالة إلى شخص في مكان ما", multiline=True, max_length=1000)

        async def throw(_):
            async def action():
                await self.api.rpc("throw_bottle", message_body=message.value or "")
                message.value = ""
                self.notice("أبحرت عبوتك! تنتهي صلاحيتها خلال 7 أيام")
            await self.perform(action)

        async def pick(_):
            async def action():
                bottles = await self.api.rpc("pick_bottle")
                self.bottle = bottles[0] if bottles else None
                self.render()
                if not bottles:
                    self.notice("البحر هادئ الآن؛ لا توجد عبوات متاحة")
            await self.perform(action)

        self.content.controls.append(self.card(
            "🌊 Nano Ocean", "رسالة صغيرة قد تبدأ صداقة كبيرة. العبوات ليست محادثات خاصة.",
            ft.Icons.WAVES,
            [message, ft.Row([ft.FilledButton("ارمِ عبوة", on_click=throw),
                             ft.OutlinedButton("التقط عبوة", on_click=pick)])],
        ))
        if self.bottle:
            async def release(_):
                async def action():
                    await self.api.rpc("release_bottle", bottle_id=self.bottle["id"])
                    self.bottle = None
                    self.notice("أُعيدت العبوة إلى البحر")
                    self.render()
                await self.perform(action)
            self.content.controls.append(self.card(
                "🍾 رسالة من البحر", self.bottle["body"], ft.Icons.MAIL_OUTLINE,
                [ft.TextButton("أعد العبوة إلى البحر", on_click=release)],
            ))
        self.content.controls.extend([
            self.card("📍 قريبون منك", "موقع تقريبي واختياري بوقت ظهور محدود — قيد التطوير.", ft.Icons.NEAR_ME),
            self.card("🛂 جواز سفرك",
                      f"رحلاتك: {self.passport.get('trips', 0)} • أشخاص جدد: {self.passport.get('partners', 0)}",
                      ft.Icons.PUBLIC),
            self.card("🎙️ مكالمات وغرف", "دمج WebRTC وإشعارات الهاتف ضمن خارطة الطريق.", ft.Icons.CALL_OUTLINED),
        ])

    def _fly_card(self):
        if not self.api.user_id:
            self.content.controls.append(self.card(
                "✈️ Nano Fly", "سجّل الدخول للانطلاق في رحلة ثقافية مع شخص من لغة أخرى.",
                ft.Icons.FLIGHT_TAKEOFF,
            ))
            return
        language = ft.Dropdown(
            label="لغة الرحلة", value=self.trip_language if self.trip_language in LANGUAGES else LANGUAGES[0],
            options=[ft.dropdown.Option(item) for item in LANGUAGES], expand=True,
        )
        interest = ft.Dropdown(
            label="الاهتمام (اختياري)", value=self.trip_interest if self.trip_interest in INTERESTS else "",
            options=[ft.dropdown.Option(item, text=item or "أي اهتمام") for item in INTERESTS], expand=True,
        )

        async def start(_):
            async def action():
                self.trip_language = language.value or "العربية"
                self.trip_interest = interest.value or ""
                partners = await self.api.rpc("find_trip", trip_language=self.trip_language,
                                              trip_interest=self.trip_interest)
                if partners:
                    await self._trip_found(partners[0])
                else:
                    self.trip_waiting = True
                    self.notice("ننتظر رفيق رحلة مناسباً...")
                    self.render()
            await self.perform(action)

        async def cancel(_):
            async def action():
                await self.api.rpc("cancel_trip")
                self.trip_waiting = False
                self.notice("أُلغيت الرحلة")
                self.render()
            await self.perform(action)

        controls = [ft.Row([language, interest], spacing=10),
                    ft.Row([ft.FilledButton("✈️ ابدأ الرحلة", on_click=start),
                            ft.TextButton("إلغاء الانتظار", on_click=cancel)])]
        subtitle = "رحلات ثقافية وتوافق باللغات والاهتمامات — نطابقك مع شخص جاهز الآن."
        if self.trip_waiting:
            subtitle = f"ننتظر رفيق رحلة (لغة: {self.trip_language})..."
        self.content.controls.append(self.card("✈️ Nano Fly", subtitle, ft.Icons.FLIGHT_TAKEOFF, controls))

    async def _trip_found(self, partner: dict):
        self.trip_waiting = False
        await self.refresh_data()
        self.peer = {"id": partner["id"], "nano_id": partner["nano_id"], "display_name": partner["display_name"]}
        self.draft = ""
        self.icebreaker = random.choice(ICEBREAKERS)
        self.tab = 0
        self.nav.selected_index = 0
        self.notice("وجدنا لك رفيق رحلة! ابدأ الحديث")
        self.render()

    def go_account(self, _):
        self.tab = 3
        self.nav.selected_index = 3
        self.render()

    def account_view(self):
        self.content.controls.append(ft.Image(src="logo.png", width=76, height=76, fit=ft.ImageFit.CONTAIN))
        self.content.controls.append(ft.Text(f"NanoChat {__version__}", size=24, weight=ft.FontWeight.BOLD))
        if not self.settings.configured:
            self.content.controls.append(self.card(
                "ربط الخدمات", "أضف رابط Supabase والمفتاح العام كمتغيرات بيئة. دليل الإعداد: docs/DEPLOY_AR.md",
                ft.Icons.CLOUD_OUTLINED,
            ))
        if not self.api.user_id:
            email = ft.TextField(label="البريد الإلكتروني", keyboard_type=ft.KeyboardType.EMAIL)
            code = ft.TextField(label="رمز التحقق", keyboard_type=ft.KeyboardType.NUMBER, max_length=10)

            async def send_code(_):
                async def action():
                    if not (email.value or "").strip():
                        raise ValueError("أدخل بريدك الإلكتروني أولاً")
                    await self.api.send_otp(email.value or "")
                    self.notice("أرسلنا رمز التحقق إلى بريدك. افحص الوارد والرسائل غير المرغوبة.")
                await self.perform(action)

            async def verify(_):
                async def action():
                    await self.api.verify_otp(email.value or "", code.value or "")
                    await self.refresh_data()
                    self.notice("مرحباً بك في NanoChat")
                await self.perform(action)

            self.content.controls.extend([
                email, ft.FilledButton("أرسل رمز الدخول", on_click=send_code), code,
                ft.FilledTonalButton("تحقق وسجّل الدخول", on_click=verify),
                self.card("Google وTelegram", "مخطط لهما بعد إعداد OAuth وروابط العودة الآمنة للهاتف.", ft.Icons.LOGIN),
            ])
            return
        name = ft.TextField(label="الاسم", value=self.profile.get("display_name", ""), max_length=60)
        username = ft.TextField(label="اسم المستخدم بالإنجليزية", value=self.profile.get("username") or "", max_length=24)
        discover = ft.Switch(label="السماح بالعثور عليّ بالمعرّف والاسم", value=self.profile.get("discoverable", False))

        async def save(_):
            async def action():
                await self.api.rpc("update_profile", new_name=name.value or "", new_username=username.value or "",
                                   allow_discovery=discover.value)
                await self.refresh_data()
                self.notice("تم حفظ ملفك")
            await self.perform(action)

        async def logout(_):
            async def action():
                try:
                    await self.api.sign_out()
                finally:
                    self._forget_session()
                    self.profile, self.contacts, self.stories, self.search_results = {}, [], [], []
                    self.blocked, self.bottle, self.peer = [], None, None
                    self.passport = {"trips": 0, "partners": 0}
                    self.icebreaker, self.confirm_delete = "", False
                    self.trip_waiting = False
                    self.draft = ""
                    self.render()
            await self.perform(action)

        self.content.controls.extend([
            ft.Text(f"Nano ID: {self.profile.get('nano_id', '…')}", selectable=True),
            name, username, discover, ft.FilledButton("حفظ الملف", on_click=save),
            ft.Text("الجلسة محفوظة في الذاكرة فقط؛ ستحتاج إلى الدخول بعد إعادة تشغيل التطبيق."),
            ft.Text(f"مفتاح التشفير لهذا الجهاز: {self.identity.fingerprint}…"),
            ft.Text("الرسائل مشفرة أثناء النقل، لكن السجل المحلي غير مشفر بعد."),
            ft.TextButton("تسجيل الخروج", on_click=logout),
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
        await self.api.sync(self.store)
        profiles = await self.api.rpc("my_profile")
        self.profile = profiles[0] if profiles else {}
        if self.profile.get("public_key") != self.identity.public_key:
            await self.api.rpc("set_public_key", new_key=self.identity.public_key)
            self.profile["public_key"] = self.identity.public_key
        self.contacts = await self.api.rpc("contact_list")
        self.stories = await self.api.rpc("story_feed")
        self.blocked = await self.api.rpc("blocked_users")
        passport = await self.api.rpc("trip_passport")
        self.passport = passport[0] if passport else {"trips": 0, "partners": 0}
        self.render()

    async def refresh_click(self, _):
        await self.perform(self.refresh_data)

    async def sync_loop(self):
        delay = 15
        while True:
            await asyncio.sleep(4 if self.peer else delay)
            if not self.connected or not self.api.user_id or self.busy:
                continue
            self.busy = True
            try:
                received = await self.api.sync(self.store)
                if self.trip_waiting:
                    partners = await self.api.rpc("find_trip", trip_language=self.trip_language,
                                                  trip_interest=self.trip_interest)
                    if partners:
                        await self._trip_found(partners[0])
                if received:
                    if self.peer:
                        self.render()
                    self.notice(f"وصلت {received} رسالة وحُفظت محلياً")
                delay = 15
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
