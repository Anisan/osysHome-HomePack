"""Логика админ-страницы: добавление комнат, режимов и устройств."""
from __future__ import annotations

import json
import os
import re
import uuid
from typing import Any

from flask import current_app, has_app_context
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from app.core.lib.object import (
    addObject,
    deleteObject,
    getClass,
    getObject,
    getObjectsByClass,
    setProperty,
)
from app.core.models.Clasess import Class, Object
from app.database import session_scope
from app.logging_config import getLogger
from app import translate, get_current_language
from plugins.HomePack.services.profiles import (
    DEVICES_ROOT_CLASS,
    MODE_CLASS,
    ROOM_CLASS,
    ensure_profiles,
    ensure_seed_objects,
    get_leaf_device_types,
    get_profile_titles_map,
    load_profile_specs,
)

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"}
_SAFE_OBJECT_RE = re.compile(r"[^A-Za-z0-9._-]+")

_default_logger = getLogger("HomePack.service")


def _safe_render(obj, log=None) -> str:
    """Рендерит шаблон объекта; при ошибке возвращает пустую строку."""
    try:
        html = obj.render() if hasattr(obj, "render") else ""
        return html if html and html != "None" else ""
    except Exception as ex:
        (log or _default_logger).warning(
            "Не удалось отрендерить виджет '%s': %s", getattr(obj, "name", "?"), ex
        )
        return ""


def _ensure_seeded_if_missing(log) -> None:
    """Гарантирует наличие базовых классов и seed-объектов."""
    if getClass(DEVICES_ROOT_CLASS) is None or getClass(ROOM_CLASS) is None or getClass(MODE_CLASS) is None:
        ensure_profiles(logger=log)
    else:
        ensure_seed_objects(logger=log)


def is_devices_managed_object(obj) -> bool:
    """Проверяет, что объект относится к Room/Mode или дереву Devices."""
    if obj is None:
        return False
    parents = getattr(obj, "parents", None) or []
    if not parents:
        return False
    if parents[0] in (ROOM_CLASS, MODE_CLASS):
        return True
    return DEVICES_ROOT_CLASS in parents


def _truthy_bool(value: Any) -> bool:
    """Нормализует значение свойства/формы к bool."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    return text in ("1", "true", "t", "yes", "y", "on")


def _profile_visuals_map(lang: str | None = None) -> dict[str, dict[str, str]]:
    """Словарь визуалов профиля: {class_name: {title, icon, color}}."""
    target_lang = lang or get_current_language()
    titles = get_profile_titles_map(lang=target_lang)
    visuals: dict[str, dict[str, str]] = {}
    for spec in load_profile_specs():
        name = str(spec.get("name") or "")
        if not name:
            continue
        raw_params = spec.get("params") if isinstance(spec.get("params"), dict) else {}
        visuals[name] = {
            "title": titles.get(name) or str(spec.get("title") or spec.get("description") or name),
            "icon": str(raw_params.get("icon") or "fas fa-microchip"),
            "color": str(raw_params.get("color") or "#2196F3"),
        }
    return visuals


def _editor_options_for_source(
    params: dict[str, Any],
    rooms: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Строит список опций по params.options_source (как в Objects)."""
    source = params.get("options_source")
    if not source:
        return []
    options_class = str(params.get("options_class") or "").strip()
    label_field = str(params.get("options_label") or "description").strip() or "description"

    # class + Room (и устаревший alias rooms) — список комнат HomePack
    if source == "rooms" or (source == "class" and options_class == ROOM_CLASS):
        result: list[dict[str, str]] = []
        for room in rooms:
            name = str(room.get("name") or "")
            if not name:
                continue
            label = str(room.get(label_field) or room.get("description") or name)
            result.append({"value": name, "label": label})
        return result

    # Произвольный класс — объекты через getObjectsByClass
    if source == "class" and options_class:
        room_labels = {
            str(room.get("name") or ""): str(room.get("description") or room.get("name") or "")
            for room in rooms
            if room.get("name")
        }
        objs = getObjectsByClass(options_class, subclasses=True) or []
        obj_names = [
            str(getattr(obj, "name", "") or "")
            for obj in objs
            if getattr(obj, "name", None)
        ]
        cls_map = _resolve_object_classes(obj_names)
        visuals = _profile_visuals_map()
        result: list[dict[str, str]] = []
        for obj in objs:
            name = str(getattr(obj, "name", "") or "")
            if not name:
                continue
            label = getattr(obj, label_field, None)
            if label is None or label == "":
                label = getattr(obj, "description", None) or name
            # Комната из location — чтобы отличать одноимённые устройства
            loc_name = ""
            if hasattr(obj, "getProperty"):
                loc_name = str(obj.getProperty("location") or "").strip()
            room_label = room_labels.get(loc_name, loc_name) if loc_name else ""
            cls_name, cls_desc = cls_map.get(name, ("", ""))
            vis = visuals.get(cls_name) or {}
            type_label = vis.get("title") or cls_desc or cls_name
            result.append({
                "value": name,
                "label": str(label),
                "room_label": room_label,
                "type_label": type_label,
                "type_icon": vis.get("icon") or "fas fa-microchip",
                "type_color": vis.get("color") or "#2196F3",
            })
        result.sort(key=lambda item: (
            item["label"].lower(),
            (item.get("room_label") or "").lower(),
        ))
        return result
    return []


def _save_editor_image(object_name: str, upload: FileStorage | None) -> str | None:
    """Сохраняет загруженное изображение комнаты в files/public/rooms и возвращает URL."""
    if upload is None or not getattr(upload, "filename", None):
        return None
    filename = secure_filename(upload.filename or "")
    if not filename:
        return None
    ext = os.path.splitext(filename)[1].lower()
    if ext not in _IMAGE_EXTENSIONS:
        raise ValueError("Invalid image file")

    if not has_app_context():
        raise RuntimeError("Нет контекста приложения для сохранения файла")

    files_dir = current_app.config.get("FILES_DIR")
    if not files_dir:
        raise RuntimeError("FILES_DIR не настроен")

    safe_object = _SAFE_OBJECT_RE.sub("_", (object_name or "room").strip()) or "room"
    relative_name = f"{safe_object}_{uuid.uuid4().hex[:8]}{ext}"
    target_dir = os.path.join(files_dir, "public", "rooms")
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, relative_name)
    upload.save(target_path)
    return f"/files/public/rooms/{relative_name}"


# Порядок вкладок редактора по группе свойства (params.group).
EDITOR_GROUP_ORDER = (
    "appearance",
    "place",
    "devices",
    "control",
    "climate",
    "power",
    "battery",
    "modes",
    "settings",
    "state",
    "system",
)

EDITOR_GROUP_LABELS = {
    "appearance": "Appearance",
    "place": "Place",
    "devices": "Devices",
    "control": "Control",
    "climate": "Climate",
    "power": "Power",
    "battery": "Battery",
    "modes": "Modes",
    "settings": "Settings",
    "state": "State",
    "system": "System",
    "other": "Other",
}


def _resolve_editor_group(stored: str, lang: str | None = None) -> tuple[str, str]:
    """Канонический ключ вкладки и подпись по params.group (ключ, EN или перевод)."""
    raw = (stored or "").strip() or "other"
    if raw in EDITOR_GROUP_LABELS:
        label_key = EDITOR_GROUP_LABELS[raw]
        return raw, translate(label_key, lang=lang)

    raw_lower = raw.lower()
    for canon, en_label in EDITOR_GROUP_LABELS.items():
        if raw == en_label or raw_lower == en_label.lower() or raw_lower == canon:
            return canon, translate(en_label, lang=lang)
        if raw == translate(en_label, lang=lang):
            return canon, translate(en_label, lang=lang)

    # Произвольная группа — показываем как записано в params
    return raw, raw


def _split_object_method(value: Any) -> tuple[str, str]:
    """Разбирает значение Object.method на пару (object, method)."""
    raw = str(value or "").strip()
    if not raw or raw == "None":
        return "", ""
    if "." in raw:
        obj_name, method_name = raw.split(".", 1)
        return obj_name.strip(), method_name.strip()
    return raw, ""


def _default_reaction_presets() -> list[str]:
    """Типовые события кнопок/пультов/кубиков (z2m и аналоги)."""
    base = [
        "single",
        "double",
        "triple",
        "quadruple",
        "hold",
        "release",
        "many",
    ]
    gestures = [
        "shake",
        "throw",
        "wakeup",
        "fall",
        "tap",
        "slide",
        "flip180",
        "flip90",
        "rotate_left",
        "rotate_right",
    ]
    multi: list[str] = []
    for num in range(1, 7):
        for kind in ("single", "double", "triple", "hold", "release"):
            multi.append(f"button_{num}_{kind}")
    return base + multi + gestures


def _parse_reactions_map(value: Any) -> dict[str, str]:
    """Нормализует reactions в dict[event] = Object.method."""
    data = value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return {}
        try:
            data = json.loads(text)
        except Exception:
            return {}
    if not isinstance(data, dict):
        return {}
    result: dict[str, str] = {}
    for key, target in data.items():
        event = str(key or "").strip()
        method = str(target or "").strip()
        if event and method:
            result[event] = method
    return result


def _reactions_rows(value: Any) -> list[dict[str, str]]:
    """Строки редактора reactions: event / object / method."""
    rows: list[dict[str, str]] = []
    for event, target in _parse_reactions_map(value).items():
        obj_name, method_name = _split_object_method(target)
        rows.append(
            {
                "event": event,
                "object": obj_name,
                "method": method_name,
                "target": target,
            }
        )
    rows.sort(key=lambda item: item["event"].lower())
    return rows


def collect_editor_fields(obj, rooms: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Собирает свойства с params.editor=true для формы редактора объекта."""
    rooms = rooms or []
    fields: list[dict[str, Any]] = []
    properties = getattr(obj, "properties", None) or {}
    for prop_name, prop in properties.items():
        params = prop.params if isinstance(getattr(prop, "params", None), dict) else {}
        if not params.get("editor"):
            continue
        group = str(params.get("group") or "").strip() or "other"
        options_source = params.get("options_source")
        linked_object = ""
        linked_method = ""
        reactions_rows: list[dict[str, str]] = []
        event_presets: list[str] = []
        if options_source == "method":
            linked_object, linked_method = _split_object_method(prop.value)
        elif options_source == "reactions":
            reactions_rows = _reactions_rows(prop.value)
            raw_presets = params.get("event_presets")
            if isinstance(raw_presets, list) and raw_presets:
                event_presets = [str(item).strip() for item in raw_presets if str(item).strip()]
            else:
                event_presets = _default_reaction_presets()
        prop_type = prop.type or "str"
        # list + options_source=class → мультивыбор галочками
        is_multi = str(prop_type).lower() == "list" and bool(options_source)
        selected_values: list[str] = []
        if is_multi:
            raw_val = prop.value
            if isinstance(raw_val, (list, tuple)):
                selected_values = [str(x).strip() for x in raw_val if str(x).strip()]
            elif isinstance(raw_val, str) and raw_val.strip():
                try:
                    parsed = json.loads(raw_val)
                    if isinstance(parsed, list):
                        selected_values = [str(x).strip() for x in parsed if str(x).strip()]
                except Exception:
                    selected_values = [raw_val.strip()]

        field: dict[str, Any] = {
            "name": prop_name,
            "label": prop.description or prop_name,
            "type": prop_type,
            "value": prop.value,
            "icon": params.get("icon") or "fas fa-cog",
            "color": params.get("color") or "#607D8B",
            "read_only": bool(params.get("read_only")),
            "options_source": options_source,
            "options_class": str(params.get("options_class") or "").strip(),
            "options": _editor_options_for_source(params, rooms),
            "enum_values": params.get("enum_values") if isinstance(params.get("enum_values"), dict) else {},
            "min": params.get("min"),
            "max": params.get("max"),
            "unit": params.get("unit"),
            "sort_order": params.get("sort_order", 1000),
            "url": bool(params.get("url")),
            "image": bool(params.get("image")),
            "group": group,
            "linked_object": linked_object,
            "linked_method": linked_method,
            "reactions_rows": reactions_rows,
            "event_presets": event_presets,
            "multi": is_multi,
            "selected_values": selected_values,
        }
        fields.append(field)
    fields.sort(key=lambda item: (item.get("sort_order", 1000), item["name"]))
    return fields


def group_editor_fields(
    fields: list[dict[str, Any]],
    *,
    lang: str | None = None,
) -> list[dict[str, Any]]:
    """Группирует поля редактора по params.group для вкладок."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    labels: dict[str, str] = {}
    for field in fields:
        canon, label = _resolve_editor_group(str(field.get("group") or "other"), lang=lang)
        buckets.setdefault(canon, []).append(field)
        labels[canon] = label

    ordered_keys: list[str] = [k for k in EDITOR_GROUP_ORDER if k in buckets]
    for key in sorted(buckets.keys()):
        if key not in ordered_keys:
            ordered_keys.append(key)

    groups: list[dict[str, Any]] = []
    for key in ordered_keys:
        groups.append(
            {
                "key": key,
                "label": labels.get(key) or translate(
                    EDITOR_GROUP_LABELS.get(key) or key.replace("_", " ").capitalize(),
                    lang=lang,
                ),
                "fields": buckets[key],
            }
        )
    return groups


def resolve_object_back_tab(obj) -> tuple[str, str]:
    """Возвращает (tab, label_key) для возврата к списку Devices."""
    parents = getattr(obj, "parents", None) or []
    if parents and parents[0] == ROOM_CLASS:
        return "rooms", "Rooms"
    if parents and parents[0] == MODE_CLASS:
        return "modes", "Modes"
    return "devices", "Created devices"


def build_editor_context(
    object_name: str,
    logger=None,
    message: str | None = None,
    message_type: str = "success",
) -> dict[str, Any] | None:
    """Контекст страницы редактора объекта Devices."""
    log = logger or _default_logger
    lang = get_current_language()
    name = (object_name or "").strip()
    obj = getObject(name) if name else None
    if not is_devices_managed_object(obj):
        log.warning("Редактор: объект '%s' не управляется Devices", name)
        return None

    entities = list_created_entities(lang=lang)
    fields = collect_editor_fields(obj, rooms=entities["rooms"])
    field_groups = group_editor_fields(fields, lang=lang)
    back_tab, back_tab_label = resolve_object_back_tab(obj)
    return {
        "ts": lambda key: translate(key, lang=lang),
        "message": message,
        "message_type": message_type,
        "object_name": obj.name,
        "object_description": obj.description or obj.name,
        "objects_editor_url": f"/admin/Objects?view=object&object={obj.name}",
        "back_tab": back_tab,
        "back_tab_label": back_tab_label,
        "fields": fields,
        "field_groups": field_groups,
        "rooms": entities["rooms"],
    }


def save_object_editor(
    object_name: str | None,
    form,
    lang: str | None = None,
    files=None,
) -> tuple[bool, str]:
    """Сохраняет description и свойства с params.editor из формы редактора."""
    target_lang = lang or get_current_language()
    name = (object_name or "").strip()
    obj = getObject(name) if name else None
    if not is_devices_managed_object(obj):
        return False, translate("Object not found", lang=target_lang)

    description = (form.get("object_description") or "").strip() or name
    addObject(name=name, description=description, update=True)
    obj = getObject(name)
    if obj is None:
        return False, translate("Object not found", lang=target_lang)

    fields = collect_editor_fields(obj, rooms=list_created_entities(lang=target_lang)["rooms"])
    for field in fields:
        if field.get("read_only"):
            continue
        prop_name = field["name"]
        form_key = f"prop_{prop_name}"
        prop_type = field["type"]

        if field.get("image"):
            if _truthy_bool(form.get(f"{form_key}_clear")):
                setProperty(f"{name}.{prop_name}", "", source="HomePack")
                continue
            upload = None
            if files is not None:
                upload = files.get(f"{form_key}_file")
            try:
                uploaded_url = _save_editor_image(name, upload)
            except ValueError:
                return False, translate("Invalid image file", lang=target_lang)
            except Exception as ex:
                _default_logger.warning("Не удалось сохранить изображение '%s': %s", name, ex)
                return False, translate("Invalid image file", lang=target_lang)
            if uploaded_url:
                setProperty(f"{name}.{prop_name}", uploaded_url, source="HomePack")
                continue
            if form_key not in form:
                continue
            value = (form.get(form_key) or "").strip()
            setProperty(f"{name}.{prop_name}", value, source="HomePack")
            continue

        # Выбор Object.method через render_linked_select
        if field.get("options_source") == "method":
            obj_part = (form.get(f"{form_key}_object") or "").strip()
            method_part = (form.get(f"{form_key}_method") or "").strip()
            if obj_part and method_part:
                value = f"{obj_part}.{method_part}"
            else:
                value = ""
            setProperty(f"{name}.{prop_name}", value, source="HomePack")
            continue

        # Карта событий → Object.method (JSON из редактора reactions)
        if field.get("options_source") == "reactions":
            raw = form.get(form_key)
            if raw is None:
                continue
            try:
                parsed = json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                return False, translate("Invalid property value", lang=target_lang)
            setProperty(
                f"{name}.{prop_name}",
                _parse_reactions_map(parsed),
                source="HomePack",
            )
            continue

        # Мультивыбор устройств (list + options_source)
        if field.get("multi"):
            raw_list = form.getlist(form_key) if hasattr(form, "getlist") else form.get(form_key)
            if isinstance(raw_list, list):
                value = [str(item).strip() for item in raw_list if str(item).strip()]
            elif raw_list in (None, ""):
                value = []
            else:
                value = [str(raw_list).strip()] if str(raw_list).strip() else []
            setProperty(f"{name}.{prop_name}", value, source="HomePack")
            continue

        if prop_type == "bool":
            value: Any = _truthy_bool(form.get(form_key))
        else:
            if form_key not in form:
                continue
            value = form.get(form_key)
            if prop_type in ("int", "integer") and value not in (None, ""):
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    return False, translate("Invalid property value", lang=target_lang)
            elif prop_type == "float" and value not in (None, ""):
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    return False, translate("Invalid property value", lang=target_lang)
        setProperty(f"{name}.{prop_name}", value, source="HomePack")

    return True, translate("Object saved", lang=target_lang)


def delete_managed_object(object_name: str | None, lang: str | None = None) -> tuple[bool, str, str]:
    """Удаляет объект Devices/Room/Mode. Возвращает (ok, message, active_tab)."""
    target_lang = lang or get_current_language()
    name = (object_name or "").strip()
    obj = getObject(name) if name else None
    if not is_devices_managed_object(obj):
        return False, translate("Object not found", lang=target_lang), "devices"

    parents = getattr(obj, "parents", None) or []
    active_tab = "devices"
    if parents and parents[0] == ROOM_CLASS:
        active_tab = "rooms"
    elif parents and parents[0] == MODE_CLASS:
        active_tab = "modes"

    try:
        deleteObject(name)
    except PermissionError:
        return False, translate("Object is protected", lang=target_lang), active_tab
    except Exception as ex:
        _default_logger.exception("Ошибка удаления '%s': %s", name, ex)
        return False, translate("Failed to delete object", lang=target_lang), active_tab

    return True, translate("Object deleted", lang=target_lang), active_tab


def group_devices_by_room(
    devices: list[dict[str, Any]],
    rooms: list[dict[str, Any]],
    lang: str | None = None,
) -> list[dict[str, Any]]:
    """Группирует устройства по комнатам; устройства без комнаты — в отдельную группу."""
    target_lang = lang or get_current_language()
    buckets: dict[str, dict[str, Any]] = {
        room["name"]: {
            "room_name": room["name"],
            "room_label": room["description"],
            "devices": [],
        }
        for room in rooms
    }
    unassigned: list[dict[str, Any]] = []
    for device in devices:
        room_name = (device.get("room_name") or "").strip()
        if room_name in buckets:
            buckets[room_name]["devices"].append(device)
        else:
            unassigned.append(device)

    groups = [buckets[room["name"]] for room in rooms if buckets[room["name"]]["devices"]]
    if unassigned:
        groups.append(
            {
                "room_name": "",
                "room_label": translate("Without room", lang=target_lang),
                "devices": unassigned,
            }
        )
    return groups


def validate_new_object_name(raw_name: str | None, lang: str) -> tuple[str | None, str | None]:
    """Проверяет имя нового объекта: непустое, без пробелов/точек и уникальное."""
    name = (raw_name or "").strip()
    if not name:
        return None, translate("Object name is required", lang=lang)
    if any(ch.isspace() for ch in name) or "." in name:
        return None, translate(
            "Object name must not contain spaces or dots", lang=lang
        )
    if getObject(name) is not None:
        return None, translate(
            "Object with this name already exists", lang=lang
        )
    with session_scope() as session:
        exists = session.query(Object.id).filter(Object.name == name).first()
        if exists is not None:
            return None, translate(
                "Object with this name already exists", lang=lang
            )
    return name, None


def create_room(raw_name: str | None, raw_description: str | None, lang: str | None = None) -> tuple[bool, str]:
    """Создаёт объект комнаты класса Room."""
    target_lang = lang or get_current_language()
    name, err = validate_new_object_name(raw_name, target_lang)
    if err:
        return False, err
    description = (raw_description or "").strip() or name
    addObject(name=name, class_name=ROOM_CLASS, description=description, update=False)
    return True, translate("Room created", lang=target_lang)


def create_mode(raw_name: str | None, raw_description: str | None, lang: str | None = None) -> tuple[bool, str]:
    """Создаёт объект режима дома класса Mode."""
    target_lang = lang or get_current_language()
    name, err = validate_new_object_name(raw_name, target_lang)
    if err:
        return False, err
    description = (raw_description or "").strip() or name
    addObject(name=name, class_name=MODE_CLASS, description=description, update=False)
    return True, translate("Mode created", lang=target_lang)


def _is_existing_room(room_name: str) -> bool:
    rooms = getObjectsByClass(ROOM_CLASS, subclasses=False) or []
    return any(r.name == room_name for r in rooms)


def create_device(
    raw_type: str | None,
    raw_name: str | None,
    raw_description: str | None,
    raw_room: str | None,
    lang: str | None = None,
    profiles_dir: str | None = None,
) -> tuple[bool, str]:
    """Создаёт объект выбранного типа и привязывает его к комнате Room."""
    target_lang = lang or get_current_language()
    rooms = getObjectsByClass(ROOM_CLASS, subclasses=False) or []
    room_name = (raw_room or "").strip()
    if not rooms or not room_name or not any(r.name == room_name for r in rooms):
        return False, translate("Add a room first", lang=target_lang)

    leaf_types = get_leaf_device_types(profiles_dir=profiles_dir, lang=target_lang)
    allowed_types = {item["name"] for item in leaf_types}
    device_type = (raw_type or "").strip()
    if not device_type:
        return False, translate("Select a device type", lang=target_lang)
    if device_type not in allowed_types or getClass(device_type) is None:
        return False, translate("Selected device type was not found", lang=target_lang)

    name, err = validate_new_object_name(raw_name, target_lang)
    if err:
        return False, err

    description = (raw_description or "").strip() or name
    addObject(name=name, class_name=device_type, description=description, update=False)
    setProperty(f"{name}.location", room_name, source="HomePack")
    return True, translate("Device created", lang=target_lang)


def _resolve_object_classes(object_names: list[str]) -> dict[str, tuple[str, str]]:
    """Возвращает {object_name: (class_name, class_description)} из БД."""
    if not object_names:
        return {}
    result: dict[str, tuple[str, str]] = {}
    with session_scope() as session:
        rows = (
            session.query(Object.name, Class.name, Class.description)
            .outerjoin(Class, Object.class_id == Class.id)
            .filter(Object.name.in_(object_names))
            .all()
        )
        for obj_name, cls_name, cls_desc in rows:
            result[obj_name] = (cls_name or "", cls_desc or "")
    return result


def list_created_entities(
    lang: str | None = None,
    profiles_dir: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Собирает списки комнат, режимов и устройств для отображения на странице."""
    target_lang = lang or get_current_language()
    titles_map = get_profile_titles_map(profiles_dir=profiles_dir, lang=target_lang)

    room_objs = sorted(
        getObjectsByClass(ROOM_CLASS, subclasses=False) or [],
        key=lambda item: (item.description or item.name).lower(),
    )
    rooms = [
        {
            "name": r.name,
            "description": r.description or r.name,
            "editor_url": f"/admin/Objects?view=object&object={r.name}",
            "widget_html": _safe_render(r, log=_default_logger),
        }
        for r in room_objs
    ]
    room_labels = {r["name"]: r["description"] for r in rooms}

    mode_objs = sorted(
        getObjectsByClass(MODE_CLASS, subclasses=False) or [],
        key=lambda item: (item.description or item.name).lower(),
    )
    modes = [
        {
            "name": m.name,
            "description": m.description or m.name,
            "active": bool(m.getProperty("active")),
            "editor_url": f"/admin/Objects?view=object&object={m.name}",
            "widget_html": _safe_render(m, log=_default_logger),
        }
        for m in mode_objs
    ]

    dev_objs = getObjectsByClass(DEVICES_ROOT_CLASS, subclasses=True) or []
    cls_map = _resolve_object_classes([d.name for d in dev_objs])

    devices: list[dict[str, Any]] = []
    for dev in sorted(dev_objs, key=lambda item: (item.description or item.name).lower()):
        cls_name, cls_desc = cls_map.get(dev.name, ("", ""))
        type_label = titles_map.get(cls_name) or cls_desc or cls_name
        loc_name = str(dev.getProperty("location") or "").strip()
        room_label = room_labels.get(loc_name, loc_name)
        devices.append(
            {
                "name": dev.name,
                "description": dev.description or dev.name,
                "type_label": type_label,
                "room_name": loc_name,
                "room_label": room_label,
                "editor_url": f"/admin/Objects?view=object&object={dev.name}",
                "widget_html": _safe_render(dev, log=_default_logger),
            }
        )

    return {
        "rooms": rooms,
        "modes": modes,
        "devices": devices,
    }


def build_admin_context(
    request,
    logger=None,
    profiles_dir: str | None = None,
    allow_mutations: bool = True,
) -> dict[str, Any]:
    """Обрабатывает запрос к админ/page-странице Devices и формирует контекст шаблона."""
    log = logger or _default_logger
    _ensure_seeded_if_missing(log)
    lang = get_current_language()

    message: str | None = None
    message_type = "success"
    tab_arg = (request.args.get("tab") or "").strip().lower()
    active_tab = tab_arg if tab_arg in ("devices", "rooms", "modes") else "devices"
    open_modal: str | None = None

    form_state = {
        "room_name": "",
        "room_description": "",
        "mode_name": "",
        "mode_description": "",
        "device_type": "",
        "device_name": "",
        "device_description": "",
        "device_room": "",
    }

    if request.method == "POST" and allow_mutations:
        action = (request.form.get("action") or "").strip()
        if action == "add_room":
            active_tab = "rooms"
            r_name = request.form.get("room_name", "")
            r_desc = request.form.get("room_description", "")
            ok, msg = create_room(r_name, r_desc, lang=lang)
            message = msg
            message_type = "success" if ok else "danger"
            if not ok:
                form_state["room_name"] = r_name
                form_state["room_description"] = r_desc
                open_modal = "addRoomModal"
        elif action == "add_mode":
            active_tab = "modes"
            m_name = request.form.get("mode_name", "")
            m_desc = request.form.get("mode_description", "")
            ok, msg = create_mode(m_name, m_desc, lang=lang)
            message = msg
            message_type = "success" if ok else "danger"
            if not ok:
                form_state["mode_name"] = m_name
                form_state["mode_description"] = m_desc
                open_modal = "addModeModal"
        elif action == "add_device":
            active_tab = "devices"
            d_type = request.form.get("device_type", "")
            d_name = request.form.get("device_name", "")
            d_desc = request.form.get("device_description", "")
            d_room = request.form.get("device_room", "")
            ok, msg = create_device(
                raw_type=d_type,
                raw_name=d_name,
                raw_description=d_desc,
                raw_room=d_room,
                lang=lang,
                profiles_dir=profiles_dir,
            )
            message = msg
            message_type = "success" if ok else "danger"
            if ok:
                form_state["device_type"] = d_type
                form_state["device_room"] = d_room
            else:
                form_state["device_type"] = d_type
                form_state["device_name"] = d_name
                form_state["device_description"] = d_desc
                form_state["device_room"] = d_room
                open_modal = "addDeviceModal"
        elif action == "delete_object":
            ok, msg, active_tab = delete_managed_object(
                request.form.get("object_name", ""),
                lang=lang,
            )
            message = msg
            message_type = "success" if ok else "danger"

    leaf_types = get_leaf_device_types(profiles_dir=profiles_dir, lang=lang)
    if not form_state["device_type"] and leaf_types:
        form_state["device_type"] = leaf_types[0]["name"]

    entities = list_created_entities(lang=lang, profiles_dir=profiles_dir)
    if not form_state["device_room"] and entities["rooms"]:
        form_state["device_room"] = entities["rooms"][0]["name"]

    sensor_types = [t for t in leaf_types if t["parent"] == "Sensors"]
    controller_types = [t for t in leaf_types if t["parent"] == "Controllers"]
    other_types = [
        t for t in leaf_types if t["parent"] not in ("Sensors", "Controllers")
    ]

    return {
        "ts": lambda key: translate(key, lang=lang),
        "message": message,
        "message_type": message_type,
        "active_tab": active_tab,
        "open_modal": open_modal,
        "form_state": form_state,
        "can_manage": allow_mutations,
        "leaf_types": leaf_types,
        "sensor_types": sensor_types,
        "controller_types": controller_types,
        "other_types": other_types,
        "rooms": entities["rooms"],
        "modes": entities["modes"],
        "devices": entities["devices"],
        "devices_by_room": group_devices_by_room(
            entities["devices"],
            entities["rooms"],
            lang=lang,
        ),
    }
