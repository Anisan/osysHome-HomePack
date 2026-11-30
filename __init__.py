"""Плагин пакета домашней модели: профили устройств, комнат и режимов."""
from __future__ import annotations

from flask import redirect, request
from app.core.main.BasePlugin import BasePlugin
from plugins.HomePack.services.i18n import register_plugin_translations


class HomePack(BasePlugin):
    """Управляет деревом классов дома и простым мастером объектов."""

    def __init__(self, app):
        super().__init__(app, "HomePack")
        self.title = "HomePack"
        self.description = "Home blueprint: device profiles, rooms and modes"
        self.category = "Devices"
        self.author = "Eraser"
        self.version = "0.41"
        self.actions = []
        register_plugin_translations(app)

    def initialization(self):
        """Создаёт или обновляет дерево стандартных классов по YAML-профилям."""
        from plugins.HomePack.services.profiles import ensure_profiles

        with self._app.app_context():
            register_plugin_translations(self._app)
            ensure_profiles(logger=self.logger)
            self._start_dark_time()

    def _start_dark_time(self):
        """Запускает авто-режим DarkTime после загрузки профилей."""
        try:
            from app.core.lib.object import getObject

            obj = getObject("DarkTime")
            if obj is None:
                return
            obj.callMethod("start", source="HomePack")
        except Exception as ex:
            self.logger.warning("DarkTime: автозапуск не удался: %s", ex)

    def admin(self, request):
        """Отображает список HomePack или страницу редактора объекта."""
        from plugins.HomePack.services.devices import (
            build_admin_context,
            build_editor_context,
            save_object_editor,
        )
        from plugins.HomePack.services.i18n import get_system_language

        view = (request.args.get("view") or "").strip()
        object_name = (request.args.get("object") or request.form.get("object_name") or "").strip()

        if view == "editor":
            message = None
            message_type = "success"
            if request.method == "POST" and (request.form.get("action") or "") == "save_object":
                ok, msg = save_object_editor(
                    request.form.get("object_name", object_name),
                    request.form,
                    lang=get_system_language(),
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
