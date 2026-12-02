"""Плагин пакета домашней модели: профили устройств, комнат и режимов."""
from __future__ import annotations

from flask import redirect, request
from app.authentication.handlers import handle_user_required
from app.core.main.BasePlugin import BasePlugin


class HomePack(BasePlugin):
    """Управляет деревом классов дома и простым мастером объектов."""

    def __init__(self, app):
        super().__init__(app, "HomePack")
        self.title = "HomePack"
        self.description = "Home blueprint: device profiles, rooms and modes"
        self.category = "Devices"
        self.author = "Eraser"
        self.version = "0.63"
        self.actions = ["page"]

    def initialization(self):
        """Создаёт или обновляет дерево стандартных классов по YAML-профилям."""
        from plugins.HomePack.services.profiles import ensure_profiles

        with self._app.app_context():
            ensure_profiles(logger=self.logger)

    def admin(self, request):
        """Отображает список HomePack или страницу редактора объекта."""
        from plugins.HomePack.services.devices import (
            build_admin_context,
            build_editor_context,
            save_object_editor,
        )
        from app import get_current_language

        view = (request.args.get("view") or "").strip()
        object_name = (request.args.get("object") or request.form.get("object_name") or "").strip()

        if view == "editor":
            message = None
            message_type = "success"
            if request.method == "POST" and (request.form.get("action") or "") == "save_object":
                ok, msg = save_object_editor(
                    request.form.get("object_name", object_name),
                    request.form,
                    lang=get_current_language(),
                    files=request.files,
                )
                message = msg
                message_type = "success" if ok else "danger"
                object_name = (request.form.get("object_name") or object_name).strip()

            context = build_editor_context(
                object_name,
                logger=self.logger,
                message=message,
                message_type=message_type,
            )
            if context is None:
                return redirect("/admin/HomePack")
            return self.render("object_editor.html", context)

        context = build_admin_context(request, logger=self.logger)
        return self.render("devices.html", context)

    def route_page(self):
        @self.blueprint.route("/page/" + self.name, methods=["GET", "POST"])
        @handle_user_required
        def module_page():
            return self.page(request)

    def page(self, request):
        """Пользовательская страница устройств без CRUD (для home_page)."""
        from flask_login import current_user
        from plugins.HomePack.services.devices import build_admin_context

        context = build_admin_context(
            request,
            logger=self.logger,
            allow_mutations=False,
        )
        context["layout"] = "devices_page_layout.html"
        context["can_manage"] = False
        home_page = (getattr(current_user, "home_page", None) or "").strip()
        page_path = f"/page/{self.name}"
        context["is_home_page"] = bool(
            home_page == page_path or home_page.startswith(page_path + "?")
        )
        return self.render("devices.html", context)
