import flet as ft

from nanochat.main import NanoChat


class Page:
    """Exercise real Flet control constructors without a Flutter display."""

    def __init__(self):
        self.controls = []

    def add(self, control):
        self.controls.append(control)

    def update(self):
        pass

    def run_task(self, task):
        if hasattr(task, "close"):
            task.close()


def test_views_construct_without_cloud_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("NANOCHAT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NANOCHAT_SUPABASE_URL", raising=False)
    monkeypatch.delenv("NANOCHAT_SUPABASE_KEY", raising=False)
    app = NanoChat(Page())
    app.start()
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
    app.trip_waiting = True
    app.tab = 2
    app.render()
    app.trip_waiting = False
    app.blocked = [{"id": "carol", "nano_id": 10000002, "display_name": "Carol"}]
    app.tab = 3
    app.render()
    app.passport = {"trips": 3, "partners": 2}
    app.confirm_delete = True
    app.tab = 3
    app.render()
    app.confirm_delete = False
    app.peer = app.contacts[0]
    app.icebreaker = "ما آخر شيء جعلك تضحك؟"
    app.tab = 0
    app.store.queue("alice", "bob", "مرحباً")
    app.render()
    app.store.close()
