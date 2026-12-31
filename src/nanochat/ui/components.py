"""Reusable visual building blocks for NanoChat."""

import flet as ft

from nanochat import theme
from nanochat.ui import tokens as t


def _soft_border():
    return ft.border.all(1, ft.Colors.with_opacity(0.28, ft.Colors.OUTLINE_VARIANT))


def icon_badge(icon, accent=theme.PRIMARY, size=44, icon_size=22, gradient=False):
    if gradient:
        return ft.Container(
            ft.Icon(icon, color="white", size=icon_size),
            width=size, height=size, alignment=ft.alignment.center,
            border_radius=size / 2,
            gradient=ft.LinearGradient(colors=[accent, theme.PURPLE]),
            shadow=ft.BoxShadow(blur_radius=18, color="#33000000"),
        )
    return ft.Container(
        ft.Icon(icon, color=accent, size=icon_size),
        width=size, height=size, alignment=ft.alignment.center,
        border_radius=size / 2,
        bgcolor=ft.Colors.with_opacity(0.14, accent),
    )


def pill(label, active=False, icon=None, on_click=None, accent=theme.PRIMARY):
    content = ft.Row([
        *([ft.Icon(icon, size=15, color="white" if active else accent)] if icon else []),
        ft.Text(
            label, size=12, weight=ft.FontWeight.W_600 if active else ft.FontWeight.W_500,
            color="white" if active else ft.Colors.ON_SURFACE,
        ),
    ], spacing=5, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)
    return ft.Container(
        content,
        padding=ft.padding.symmetric(horizontal=12, vertical=7),
        border_radius=18,
        bgcolor=accent if active else ft.Colors.SURFACE_CONTAINER_HIGHEST,
        border=None if active else _soft_border(),
        on_click=on_click,
        animate_scale=ft.Animation(t.DURATION_FAST, ft.AnimationCurve.EASE_OUT),
    )


def status_chip(label, color=t.SUCCESS, icon=ft.Icons.CIRCLE):
    return ft.Container(
        ft.Row([
            ft.Icon(icon, size=8, color=color),
            ft.Text(label, size=10, color=color, weight=ft.FontWeight.W_600),
        ], spacing=4, tight=True),
        padding=ft.padding.symmetric(horizontal=9, vertical=4),
        border_radius=12,
        bgcolor=ft.Colors.with_opacity(0.12, color),
    )


def card(title, subtitle="", icon=ft.Icons.INFO_OUTLINE, controls=None, accent=theme.PRIMARY):
    header_children = [icon_badge(icon, accent=accent, size=40, icon_size=20)]
    text_children = [ft.Text(title, weight=ft.FontWeight.BOLD, size=17, expand=True)]
    if subtitle:
        text_children.append(ft.Text(subtitle, size=12, color=ft.Colors.ON_SURFACE_VARIANT))
    header_children.append(ft.Column(text_children, spacing=2, expand=True))
    return ft.Container(
        ft.Column([
            ft.Row(header_children, spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            *(controls or []),
        ], spacing=12),
        padding=18,
        border_radius=t.RADIUS_LG,
        bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
        border=_soft_border(),
        shadow=ft.BoxShadow(blur_radius=18, color="#14000000", offset=ft.Offset(0, 5)),
    )


def page_header(title, subtitle=None, actions=None, leading=None):
    children = []
    if leading is not None:
        children.append(leading)
    text_column = [ft.Text(title, size=22, weight=ft.FontWeight.BOLD)]
    if subtitle:
        text_column.append(ft.Text(subtitle, size=11, color=ft.Colors.ON_SURFACE_VARIANT))
    children.append(ft.Column(text_column, spacing=1, expand=True))
    children.extend(actions or [])
    return ft.Container(
        ft.Row(children, spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=ft.padding.symmetric(horizontal=16, vertical=10),
        bgcolor=ft.Colors.SURFACE,
    )


def section_label(title, subtitle=None, trailing=None):
    children = [
        ft.Column([
            ft.Text(title, size=14, weight=ft.FontWeight.BOLD),
            *([ft.Text(subtitle, size=11, color=ft.Colors.ON_SURFACE_VARIANT)] if subtitle else []),
        ], spacing=1, expand=True),
    ]
    if trailing is not None:
        children.append(trailing)
    return ft.Row(children, vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=8)


def empty_state(icon, title, body, action=None):
    children = [
        icon_badge(icon, accent=theme.PRIMARY, size=64, icon_size=30),
        ft.Text(title, size=18, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.CENTER),
        ft.Text(body, size=13, color=ft.Colors.ON_SURFACE_VARIANT, text_align=ft.TextAlign.CENTER),
    ]
    if action is not None:
        children.append(action)
    return ft.Container(
        ft.Column(children, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10),
        padding=ft.padding.symmetric(horizontal=24, vertical=32),
        alignment=ft.alignment.center,
    )


def _brief_stat(label, value, icon, accent):
    return ft.Container(
        ft.Column([
            ft.Icon(icon, size=18, color=accent),
            ft.Text(str(value), size=20, weight=ft.FontWeight.BOLD),
            ft.Text(label, size=10, color=ft.Colors.ON_SURFACE_VARIANT, text_align=ft.TextAlign.CENTER),
        ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=2),
        expand=True, padding=ft.padding.symmetric(horizontal=4, vertical=10),
        border_radius=t.RADIUS_MD,
        bgcolor=ft.Colors.SURFACE,
        border=_soft_border(),
    )


def brief_card(stats):
    return ft.Container(
        ft.Column([
            ft.Row([
                icon_badge(ft.Icons.AUTO_AWESOME, accent=theme.PRIMARY, size=36, icon_size=18),
                ft.Column([
                    ft.Text("ملخص اليوم", size=15, weight=ft.FontWeight.BOLD),
                    ft.Text("كل ما يهمك محلياً وبخصوصية كاملة", size=10, color=ft.Colors.ON_SURFACE_VARIANT),
                ], spacing=0, expand=True),
            ], spacing=10),
            ft.Row([
                _brief_stat(label, value, icon, accent)
                for label, value, icon, accent in stats
            ], spacing=8),
        ], spacing=12),
        padding=14,
        border_radius=t.RADIUS_LG,
        gradient=ft.LinearGradient(
            colors=[ft.Colors.with_opacity(0.16, theme.PRIMARY), ft.Colors.SURFACE_CONTAINER_HIGHEST]
        ),
        border=_soft_border(),
    )


def quick_action_sheet(actions, on_close=None):
    rows = []
    for icon, title, subtitle, handler, accent in actions:
        def click(event, callback=handler):
            if on_close is not None:
                on_close()
            callback(event)

        rows.append(ft.Container(
            ft.Row([
                icon_badge(icon, accent=accent, size=42, icon_size=20),
                ft.Column([
                    ft.Text(title, size=14, weight=ft.FontWeight.BOLD),
                    ft.Text(subtitle, size=11, color=ft.Colors.ON_SURFACE_VARIANT),
                ], spacing=1, expand=True),
                ft.Icon(ft.Icons.CHEVRON_LEFT, color=ft.Colors.ON_SURFACE_VARIANT, size=18),
            ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=12, border_radius=t.RADIUS_MD,
            bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            on_click=click,
        ))
    return ft.BottomSheet(
        ft.Container(
            ft.Column([
                ft.Row([
                    ft.Text("إجراء سريع", size=18, weight=ft.FontWeight.BOLD, expand=True),
                    ft.IconButton(ft.Icons.CLOSE, on_click=lambda e: on_close() if on_close else None),
                ]),
                *rows,
            ], spacing=8, tight=True),
            padding=ft.padding.only(left=16, right=16, top=10, bottom=24),
        ),
        show_drag_handle=True,
        bgcolor=ft.Colors.SURFACE,
    )
