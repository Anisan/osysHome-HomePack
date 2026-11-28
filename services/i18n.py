"""Помощники локализации по языку системы (default_language)."""
from __future__ import annotations

import os
from flask import current_app, has_app_context
from app import load_translation_files, translate


def _translations_dir() -> str:
    return os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "translations")
    )


def register_plugin_translations(app) -> None:
    """Регистрирует файлы переводов плагина в приложении, если они ещё не подключены."""
    if app is None or not hasattr(app, "translation_files"):
        return
    trans_dir = _translations_dir()
    if not os.path.isdir(trans_dir):
        return
    en_path = os.path.join(trans_dir, "en.json")
    existing = app.translation_files.get("en", [])
    if en_path in existing:
        return
    load_translation_files(app, trans_dir)
    # Сбрасываем кэш уже загруженных языков, чтобы подтянулись новые ключи плагина
    for lang in list(getattr(app, "translations", {}).keys()):
        app.translations[lang] = {}


def get_system_language() -> str:
    """Возвращает язык системы из конфигурации (DEFAULT_LANGUAGE)."""
    if not has_app_context():
        return "en"
    lang = current_app.config.get("DEFAULT_LANGUAGE", "en") or "en"
    languages = current_app.config.get("LANGUAGES") or []
    if languages and lang not in languages:
        return "en"
    return lang


def translate_system(key: str | None, lang: str | None = None) -> str:
    """Переводит ключ на язык системы через app.translate."""
    if not key:
        return ""
    if not has_app_context():
        return str(key)
    target_lang = lang or get_system_language()
    return translate(str(key), lang=target_lang)
