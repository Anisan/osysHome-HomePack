"""Загрузка YAML-профилей и синхронизация дерева стандартных классов."""
from __future__ import annotations

import json
import os
from typing import Any

import yaml

from app.core.lib.constants import PropertyType
from app.core.lib.entity_params import is_params_protected
from app.core.lib.object import addClass
from app.core.lib.object_tree import invalidate_objects_tree_cache
from app.core.main.ObjectsStorage import objects_storage
from app.core.models.Clasess import Class, Method, Object, Property
from app.database import session_scope
from flask import current_app
from app import translate, get_current_language
from app.logging_config import getLogger

_default_logger = getLogger("HomePack.profiles")

PROFILE_OWNER = "HomePack"
DEVICES_ROOT_CLASS = "Devices"
ROOM_CLASS = "Room"
MODE_CLASS = "Mode"

_PROPERTY_TYPES: dict[str, PropertyType] = {
    "": PropertyType.Empty,
    "empty": PropertyType.Empty,
    "str": PropertyType.String,
    "string": PropertyType.String,
    "int": PropertyType.Integer,
    "integer": PropertyType.Integer,
    "float": PropertyType.Float,
    "datetime": PropertyType.Datetime,
    "dict": PropertyType.Dictionary,
    "dictionary": PropertyType.Dictionary,
    "list": PropertyType.List,
    "bool": PropertyType.Bool,
    "boolean": PropertyType.Bool,
    "enum": PropertyType.Enum,
    "color": PropertyType.Color,
}


def get_profiles_dir() -> str:
    """Возвращает корневой каталог YAML-профилей плагина."""
    return os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "profiles")
    )


def get_classes_dir(profiles_dir: str | None = None) -> str:
    """Каталог профилей классов: profiles/classes."""
    root = profiles_dir or get_profiles_dir()
    return os.path.join(root, "classes")


def get_objects_dir(profiles_dir: str | None = None) -> str:
    """Каталог профилей объектов: profiles/objects."""
    root = profiles_dir or get_profiles_dir()
    return os.path.join(root, "objects")


def _translate_group(raw_group: str, lang: str) -> str:
    """Переводит params.group: в YAML ключ (system), в переводах — Title Case (System)."""
    group = raw_group.strip()
    if not group:
        return group
    # Ключи вроде system/battery → System/Battery для словаря переводов
    label = group.replace("_", " ").capitalize() if ("_" in group or group.islower()) else group
    return translate(label, lang=lang)


def _clean_params(raw_params: dict[str, Any] | None, lang: str) -> dict[str, Any]:
    """Копирует params из YAML без ключа protected; переводит enum_values и group."""
    if not isinstance(raw_params, dict):
        return {}
    cleaned: dict[str, Any] = {}
    for key, value in raw_params.items():
        if key == "protected":
            continue
        if key == "enum_values" and isinstance(value, dict):
            cleaned[key] = {
                str(enum_key): translate(str(enum_label), lang=lang)
                for enum_key, enum_label in value.items()
            }
        elif key == "group" and isinstance(value, str):
            cleaned[key] = _translate_group(value, lang=lang)
        else:
            cleaned[key] = value
    return cleaned


def _with_preserved_protected(params: dict[str, Any], raw_db_params: str | None) -> dict[str, Any]:
    """Сохраняет флаг protected, если он уже выставлен на строке в БД (требование триггера)."""
    result = dict(params)
    if is_params_protected(raw_db_params):
        result["protected"] = True
    return result


def _iter_yaml_files(folder: str) -> list[str]:
    """Возвращает пути YAML-файлов в каталоге (без рекурсии)."""
    if not os.path.isdir(folder):
        return []
    result: list[str] = []
    for filename in sorted(os.listdir(folder)):
        if filename.endswith((".yaml", ".yml")):
            result.append(os.path.join(folder, filename))
    return result


def load_profile_specs(profiles_dir: str | None = None) -> list[dict[str, Any]]:
    """Читает профили классов из profiles/classes и сортирует от корней к потомкам."""
    folder = get_classes_dir(profiles_dir)
    by_name: dict[str, dict[str, Any]] = {}
    for filepath in _iter_yaml_files(folder):
        with open(filepath, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        name = str(data.get("name") or "").strip()
        if not name:
            continue
        parent = data.get("parent")
        parent_name = str(parent).strip() if parent else None
        data["name"] = name
        data["parent"] = parent_name or None
        data["_file"] = os.path.basename(filepath)
        by_name[name] = data

    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()
    visiting: set[str] = set()

    def _sort_key(item: dict[str, Any]) -> tuple[int, str]:
        raw_params = item.get("params")
        order = 9999
        if isinstance(raw_params, dict) and isinstance(raw_params.get("sort_order"), int):
            order = raw_params["sort_order"]
        return (order, item["name"])

    def _visit(class_name: str) -> None:
        if class_name in visited or class_name not in by_name:
            return
        if class_name in visiting:
            raise ValueError(f"Циклическое наследование в YAML-профилях: {class_name}")
        visiting.add(class_name)
        spec = by_name[class_name]
        parent_name = spec.get("parent")
        if parent_name and parent_name in by_name:
            _visit(parent_name)
        visiting.remove(class_name)
        visited.add(class_name)
        ordered.append(spec)

    for spec in sorted(by_name.values(), key=_sort_key):
        _visit(spec["name"])

    return ordered


def load_object_profile_specs(profiles_dir: str | None = None) -> list[dict[str, Any]]:
    """Читает профили объектов из profiles/objects."""
    folder = get_objects_dir(profiles_dir)
    specs: list[dict[str, Any]] = []
    for filepath in _iter_yaml_files(folder):
        with open(filepath, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        name = str(data.get("name") or "").strip()
        class_name = str(data.get("class") or data.get("class_name") or "").strip()
        if not name or not class_name:
            continue
        data["name"] = name
        data["class"] = class_name
        data["_file"] = os.path.basename(filepath)
        specs.append(data)

    def _sort_key(item: dict[str, Any]) -> tuple[int, str]:
        raw_params = item.get("params")
        order = 9999
        if isinstance(raw_params, dict) and isinstance(raw_params.get("sort_order"), int):
            order = raw_params["sort_order"]
        return (order, item["name"])

    return sorted(specs, key=_sort_key)


def _resolve_property_type(raw_type: Any, log) -> PropertyType:
    key = str(raw_type or "").strip().lower()
    if key in _PROPERTY_TYPES:
        return _PROPERTY_TYPES[key]
    log.warning("Неизвестный тип свойства '%s', используется строка", raw_type)
    return PropertyType.String


def _find_method_in_hierarchy(session, class_id: int, method_name: str) -> Method | None:
    """Ищет метод по имени в самом классе и вверх по цепочке родителей."""
    current_id: int | None = class_id
    seen: set[int] = set()
    while current_id and current_id not in seen:
        seen.add(current_id)
        method = (
            session.query(Method)
            .filter(Method.class_id == current_id, Method.object_id.is_(None), Method.name == method_name)
            .one_or_none()
        )
        if method is not None:
            return method
        cls = session.query(Class).filter(Class.id == current_id).one_or_none()
        current_id = cls.parent_id if cls else None
    return None


def _parse_params_dict(raw_params: str | None) -> dict[str, Any]:
    """Безопасно разбирает JSON params из БД в словарь."""
    if not raw_params:
        return {}
    try:
        parsed = json.loads(raw_params)
    except Exception:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _params_equal(raw_db: str | None, desired: dict[str, Any]) -> bool:
    """Сравнивает params в БД с желаемым словарём."""
    return _parse_params_dict(raw_db) == desired


def _dump_params(params: dict[str, Any]) -> str:
    """Сериализует params для записи в БД."""
    return json.dumps(params, ensure_ascii=False)


def _stamp_profile_owner(params: dict[str, Any]) -> dict[str, Any]:
    """Помечает params свойста/метода как принадлежащие профилю HomePack."""
    result = dict(params)
    result["profile_owner"] = PROFILE_OWNER
    return result


def _is_profile_owned_entity(raw_params: str | None, *, parent_is_profile: bool) -> bool:
    """True, если prop/method считается частью профиля и может быть удалён при отсутствии в YAML.

    - явный profile_owner=HomePack;
    - либо родитель (класс/объект) профильный и owner у сущности не задан (хвост до штампа).
    Чужой profile_owner не трогаем.
    """
    params = _parse_params_dict(raw_params)
    owner = params.get("profile_owner")
    if owner == PROFILE_OWNER:
        return True
    if owner not in (None, ""):
        return False
    return bool(parent_is_profile)


def _delete_orphan_profile_entities(
    session,
    *,
    existing_props: dict[str, Property],
    existing_methods: dict[str, Method],
    props_spec: dict[str, Any],
    methods_spec: dict[str, Any],
    parent_is_profile: bool,
    log,
    label: str,
) -> bool:
    """Удаляет профильные props/methods, которых больше нет в YAML. Возвращает True при удалениях."""
    changed = False

    orphan_props = sorted(set(existing_props.keys()) - set(props_spec.keys()))
    for prop_name in orphan_props:
        prop_row = existing_props.get(prop_name)
        if prop_row is None:
            continue
        if is_params_protected(prop_row.params):
            log.warning("%s: свойство '%s' protected — пропуск удаления (нет в YAML)", label, prop_name)
            continue
        if not _is_profile_owned_entity(prop_row.params, parent_is_profile=parent_is_profile):
            log.info("%s: свойство '%s' вне YAML сохранено (не профиль HomePack)", label, prop_name)
            continue
        session.delete(prop_row)
        existing_props.pop(prop_name, None)
        changed = True
        log.info("%s: удалено профильное свойство '%s' (нет в YAML)", label, prop_name)

    # Сбросить method_id у оставшихся свойств, ссылающихся на удаляемые методы
    orphan_methods = sorted(set(existing_methods.keys()) - set(methods_spec.keys()))
    orphan_method_ids = {
        existing_methods[name].id
        for name in orphan_methods
        if name in existing_methods and getattr(existing_methods[name], "id", None) is not None
    }
    if orphan_method_ids:
        for prop_row in existing_props.values():
            if prop_row.method_id in orphan_method_ids:
                prop_row.method_id = None
                changed = True

    for method_name in orphan_methods:
        method_row = existing_methods.get(method_name)
        if method_row is None:
            continue
        if is_params_protected(method_row.params):
            log.warning("%s: метод '%s' protected — пропуск удаления (нет в YAML)", label, method_name)
            continue
        if not _is_profile_owned_entity(method_row.params, parent_is_profile=parent_is_profile):
            log.info("%s: метод '%s' вне YAML сохранён (не профиль HomePack)", label, method_name)
            continue
        session.delete(method_row)
        existing_methods.pop(method_name, None)
        changed = True
        log.info("%s: удалён профильный метод '%s' (нет в YAML)", label, method_name)

    return changed


def _sync_single_profile(spec: dict[str, Any], lang: str, log) -> None:
    """Синхронизирует один класс с YAML. Перезагружает объекты класса только при реальных изменениях и только один раз."""
    class_name: str = spec["name"]
    parent_name: str | None = spec.get("parent")
    raw_desc = spec.get("description") or spec.get("title") or class_name
    translated_desc = translate(str(raw_desc), lang=lang)
    template_val = spec.get("template")
    template_str = str(template_val) if template_val is not None else None

    base_class_params = _clean_params(spec.get("params"), lang=lang)
    base_class_params["profile_owner"] = PROFILE_OWNER
    base_class_params["device_profile"] = str(
        spec.get("device_profile") or class_name.lower()
    )
    base_class_params["profile_version"] = int(spec.get("version", 1))

    methods_spec: dict[str, Any] = spec.get("methods") or {}
    props_spec: dict[str, Any] = spec.get("properties") or {}
    changed = False
    class_id: int | None = None
    parent_id: int | None = None

    with session_scope() as session:
        if parent_name:
            parent_cls = session.query(Class).filter(Class.name == parent_name).one_or_none()
            if parent_cls is None:
                log.error(
                    "Родительский класс '%s' для профиля '%s' не найден в БД",
                    parent_name,
                    class_name,
                )
                return
            parent_id = parent_cls.id

        cls = session.query(Class).filter(Class.name == class_name).one_or_none()
        if cls is None:
            # Новый класс — через API ядра (внутри addClass уже один reload).
            pass
        else:
            class_id = cls.id
            cls_protected = is_params_protected(cls.params)
            if cls.parent_id != parent_id:
                if cls_protected:
                    log.warning(
                        "Класс '%s' защищён (protected): пропуск смены родителя (%s -> %s)",
                        class_name,
                        cls.parent_id,
                        parent_id,
                    )
                else:
                    cls.parent_id = parent_id
                    changed = True

            if (cls.description or "") != translated_desc:
                cls.description = translated_desc
                changed = True
            if (cls.template or None) != template_str:
                cls.template = template_str
                changed = True

            effective_params = _with_preserved_protected(base_class_params, cls.params)
            if not _params_equal(cls.params, effective_params):
                cls.params = _dump_params(effective_params)
                changed = True

    if class_id is None:
        addClass(
            name=class_name,
            description=translated_desc,
            parentId=parent_id if parent_name else None,
            params=base_class_params,
            update=False,
        )
        with session_scope() as session:
            cls = session.query(Class).filter(Class.name == class_name).one_or_none()
            if cls is None:
                return
            if (cls.template or None) != template_str:
                cls.template = template_str
                session.commit()
            class_id = cls.id
        changed = True

    # Методы и свойства — в одной сессии без промежуточных reload
    with session_scope() as session:
        existing_methods = {
            m.name: m
            for m in session.query(Method)
            .filter(Method.class_id == class_id, Method.object_id.is_(None))
            .all()
        }
        existing_props = {
            p.name: p
            for p in session.query(Property)
            .filter(Property.class_id == class_id, Property.object_id.is_(None))
            .all()
        }

        # Методы сначала — свойства ссылаются на них по имени
        for method_name, m_spec in methods_spec.items():
            m_data = m_spec or {}
            m_desc_key = m_data.get("description") or ""
            m_desc = translate(str(m_desc_key), lang=lang) if m_desc_key else ""
            m_code = str(m_data.get("code") or "")
            m_call_parent = int(m_data.get("call_parent", 0))
            m_params = _stamp_profile_owner(_clean_params(m_data.get("params"), lang=lang))

            method_row = existing_methods.get(method_name)
            if method_row is None:
                method_row = Method()
                method_row.name = method_name
                method_row.class_id = class_id
                method_row.description = m_desc
                method_row.code = m_code
                method_row.call_parent = m_call_parent
                method_row.params = _dump_params(m_params)
                session.add(method_row)
                existing_methods[method_name] = method_row
                changed = True
                continue

            m_params = _with_preserved_protected(m_params, method_row.params)
            if (method_row.description or "") != m_desc:
                method_row.description = m_desc
                changed = True
            if (method_row.code or "") != m_code:
                method_row.code = m_code
                changed = True
            if int(method_row.call_parent or 0) != m_call_parent:
                method_row.call_parent = m_call_parent
                changed = True
            if not _params_equal(method_row.params, m_params):
                method_row.params = _dump_params(m_params)
                changed = True

        # flush, чтобы новые методы получили id до привязки свойств
        session.flush()

        for prop_name, p_spec in props_spec.items():
            p_data = p_spec or {}
            p_desc_key = p_data.get("description") or ""
            p_desc = translate(str(p_desc_key), lang=lang) if p_desc_key else ""
            p_history = int(p_data.get("history", 0))
            p_type = _resolve_property_type(p_data.get("type", ""), log)
            p_method_raw = p_data.get("method")
            p_method = str(p_method_raw).strip() if p_method_raw else ""
            p_params = _stamp_profile_owner(_clean_params(p_data.get("params"), lang=lang))

            desired_method_id: int | None = None
            if p_method:
                found_method = _find_method_in_hierarchy(session, class_id, p_method)
                if found_method is not None:
                    desired_method_id = found_method.id
                else:
                    log.warning(
                        "Метод '%s' для свойства '%s.%s' не найден в цепочке классов",
                        p_method,
                        class_name,
                        prop_name,
                    )

            prop_row = existing_props.get(prop_name)
            if prop_row is None:
                prop_row = Property()
                prop_row.name = prop_name
                prop_row.class_id = class_id
                prop_row.description = p_desc
                prop_row.history = p_history
                prop_row.type = p_type.value
                prop_row.params = _dump_params(p_params)
                prop_row.method_id = desired_method_id
                session.add(prop_row)
                existing_props[prop_name] = prop_row
                changed = True
                continue

            p_params = _with_preserved_protected(p_params, prop_row.params)
            prop_protected = is_params_protected(prop_row.params)

            if (prop_row.description or "") != p_desc:
                prop_row.description = p_desc
                changed = True
            if int(prop_row.history or 0) != p_history:
                prop_row.history = p_history
                changed = True
            if (prop_row.type or "") != p_type.value:
                if prop_protected:
                    log.warning(
                        "Свойство '%s.%s' защищено (protected): пропуск смены типа (%s -> %s)",
                        class_name,
                        prop_name,
                        prop_row.type,
                        p_type.value,
                    )
                else:
                    prop_row.type = p_type.value
                    changed = True
            if not _params_equal(prop_row.params, p_params):
                prop_row.params = _dump_params(p_params)
                changed = True
            if prop_row.method_id != desired_method_id:
                prop_row.method_id = desired_method_id
                changed = True

        # Профильный класс: удалить props/methods, которых больше нет в YAML
        parent_is_profile = True  # sync только для YAML HomePack
        if _delete_orphan_profile_entities(
            session,
            existing_props=existing_props,
            existing_methods=existing_methods,
            props_spec=props_spec,
            methods_spec=methods_spec,
            parent_is_profile=parent_is_profile,
            log=log,
            label=f"Класс '{class_name}'",
        ):
            changed = True

        if changed:
            session.commit()

    if changed:
        objects_storage.reload_objects_by_class(class_id)
        invalidate_objects_tree_cache()
        log.debug("Класс '%s': профиль обновлён, объекты перезагружены один раз", class_name)
    else:
        log.debug("Класс '%s': профиль без изменений, reload пропущен", class_name)


def _find_object_or_class_method(
    session,
    object_id: int,
    class_id: int | None,
    method_name: str,
) -> Method | None:
    """Ищет метод объекта, затем метод в иерархии классов."""
    method = (
        session.query(Method)
        .filter(Method.object_id == object_id, Method.name == method_name)
        .one_or_none()
    )
    if method is not None:
        return method
    if class_id is None:
        return None
    return _find_method_in_hierarchy(session, class_id, method_name)


def _sync_single_object_profile(spec: dict[str, Any], lang: str, log) -> None:
    """Создаёт/обновляет объект и его object-level методы/свойства по YAML."""
    from app.core.lib.object import addObject

    object_name: str = spec["name"]
    class_name: str = spec["class"]
    raw_desc = spec.get("description") or spec.get("title") or object_name
    translated_desc = translate(str(raw_desc), lang=lang)
    template_val = spec.get("template")
    template_str = str(template_val) if template_val is not None else None

    base_params = _clean_params(spec.get("params"), lang=lang)
    base_params["profile_owner"] = PROFILE_OWNER
    base_params["object_profile"] = str(spec.get("object_profile") or object_name.lower())
    base_params["profile_version"] = int(spec.get("version", 1))

    methods_spec: dict[str, Any] = spec.get("methods") or {}
    props_spec: dict[str, Any] = spec.get("properties") or {}
    changed = False

    # Создание/обновление объекта (описание, класс, params)
    with session_scope() as session:
        cls = session.query(Class).filter(Class.name == class_name).one_or_none()
        if cls is None:
            log.error(
                "Класс '%s' для профиля объекта '%s' не найден в БД",
                class_name,
                object_name,
            )
            return
        class_id = cls.id
        obj = session.query(Object).filter(Object.name == object_name).one_or_none()
        created = obj is None

    if created:
        addObject(
            name=object_name,
            class_name=class_name,
            description=translated_desc,
            params=base_params,
            update=False,
        )
        changed = True
        log.info("Создан объект '%s' класса '%s' (%s)", object_name, class_name, translated_desc)
    else:
        with session_scope() as session:
            obj = session.query(Object).filter(Object.name == object_name).one_or_none()
            if obj is None:
                return
            if obj.class_id != class_id:
                obj_protected = is_params_protected(obj.params)
                if obj_protected:
                    log.warning(
                        "Объект '%s' защищён (protected): пропуск смены класса",
                        object_name,
                    )
                else:
                    obj.class_id = class_id
                    changed = True
            if (obj.description or "") != translated_desc:
                obj.description = translated_desc
                changed = True
            if template_str is not None and (obj.template or None) != template_str:
                obj.template = template_str
                changed = True
            effective_params = _with_preserved_protected(base_params, obj.params)
            if not _params_equal(obj.params, effective_params):
                obj.params = _dump_params(effective_params)
                changed = True
            if changed:
                session.commit()

    with session_scope() as session:
        obj = session.query(Object).filter(Object.name == object_name).one_or_none()
        if obj is None:
            return
        object_id = obj.id
        class_id = obj.class_id

        if template_str is not None and created and (obj.template or None) != template_str:
            obj.template = template_str
            changed = True

        existing_methods = {
            m.name: m
            for m in session.query(Method).filter(Method.object_id == object_id).all()
        }
        existing_props = {
            p.name: p
            for p in session.query(Property).filter(Property.object_id == object_id).all()
        }

        for method_name, m_spec in methods_spec.items():
            m_data = m_spec or {}
            m_desc_key = m_data.get("description") or ""
            m_desc = translate(str(m_desc_key), lang=lang) if m_desc_key else ""
            m_code = str(m_data.get("code") or "")
            m_call_parent = int(m_data.get("call_parent", 0))
            m_params = _stamp_profile_owner(_clean_params(m_data.get("params"), lang=lang))

            method_row = existing_methods.get(method_name)
            if method_row is None:
                method_row = Method()
                method_row.name = method_name
                method_row.object_id = object_id
                method_row.description = m_desc
                method_row.code = m_code
                method_row.call_parent = m_call_parent
                method_row.params = _dump_params(m_params)
                session.add(method_row)
                existing_methods[method_name] = method_row
                changed = True
                continue

            m_params = _with_preserved_protected(m_params, method_row.params)
            if (method_row.description or "") != m_desc:
                method_row.description = m_desc
                changed = True
            if (method_row.code or "") != m_code:
                method_row.code = m_code
                changed = True
            if int(method_row.call_parent or 0) != m_call_parent:
                method_row.call_parent = m_call_parent
                changed = True
            if not _params_equal(method_row.params, m_params):
                method_row.params = _dump_params(m_params)
                changed = True

        session.flush()

        for prop_name, p_spec in props_spec.items():
            p_data = p_spec or {}
            p_desc_key = p_data.get("description") or ""
            p_desc = translate(str(p_desc_key), lang=lang) if p_desc_key else ""
            p_history = int(p_data.get("history", 0))
            p_type = _resolve_property_type(p_data.get("type", ""), log)
            p_method_raw = p_data.get("method")
            p_method = str(p_method_raw).strip() if p_method_raw else ""
            p_params = _stamp_profile_owner(_clean_params(p_data.get("params"), lang=lang))

            desired_method_id: int | None = None
            if p_method:
                found_method = _find_object_or_class_method(
                    session, object_id, class_id, p_method
                )
                if found_method is not None:
                    desired_method_id = found_method.id
                else:
                    log.warning(
                        "Метод '%s' для свойства объекта '%s.%s' не найден",
                        p_method,
                        object_name,
                        prop_name,
                    )

            prop_row = existing_props.get(prop_name)
            if prop_row is None:
                prop_row = Property()
                prop_row.name = prop_name
                prop_row.object_id = object_id
                prop_row.description = p_desc
                prop_row.history = p_history
                prop_row.type = p_type.value
                prop_row.params = _dump_params(p_params)
                prop_row.method_id = desired_method_id
                session.add(prop_row)
                existing_props[prop_name] = prop_row
                changed = True
                continue

            p_params = _with_preserved_protected(p_params, prop_row.params)
            prop_protected = is_params_protected(prop_row.params)
            if (prop_row.description or "") != p_desc:
                prop_row.description = p_desc
                changed = True
            if int(prop_row.history or 0) != p_history:
                prop_row.history = p_history
                changed = True
            if (prop_row.type or "") != p_type.value:
                if prop_protected:
                    log.warning(
                        "Свойство объекта '%s.%s' защищено: пропуск смены типа",
                        object_name,
                        prop_name,
                    )
                else:
                    prop_row.type = p_type.value
                    changed = True
            if not _params_equal(prop_row.params, p_params):
                prop_row.params = _dump_params(p_params)
                changed = True
            if prop_row.method_id != desired_method_id:
                prop_row.method_id = desired_method_id
                changed = True

        if _delete_orphan_profile_entities(
            session,
            existing_props=existing_props,
            existing_methods=existing_methods,
            props_spec=props_spec,
            methods_spec=methods_spec,
            parent_is_profile=True,
            log=log,
            label=f"Объект '{object_name}'",
        ):
            changed = True

        if changed:
            session.commit()

    if changed:
        with session_scope() as session:
            obj = session.query(Object).filter(Object.name == object_name).one_or_none()
            if obj is not None:
                objects_storage.reload_object(obj.id)
        invalidate_objects_tree_cache()
        log.debug("Объект '%s': профиль обновлён, reload выполнен", object_name)
    else:
        log.debug("Объект '%s': профиль без изменений, reload пропущен", object_name)


def ensure_object_profiles(profiles_dir: str | None = None, logger=None) -> list[dict[str, Any]]:
    """Синхронизирует объекты по YAML из profiles/objects."""
    log = logger or _default_logger
    lang = current_app.config.get("DEFAULT_LANGUAGE", "en")
    specs = load_object_profile_specs(profiles_dir=profiles_dir)
    log.info("Синхронизация %s профилей объектов Devices", len(specs))
    for spec in specs:
        _sync_single_object_profile(spec, lang=lang, log=log)
    return specs


def ensure_seed_objects(logger=None, profiles_dir: str | None = None) -> None:
    """Совместимость: синхронизирует профили объектов (раньше — только seed Night)."""
    ensure_object_profiles(profiles_dir=profiles_dir, logger=logger)


def ensure_profiles(profiles_dir: str | None = None, logger=None) -> list[dict[str, Any]]:
    """Приводит классы и объекты в БД к YAML-профилям плагина Devices."""
    log = logger or _default_logger
    lang = current_app.config.get("DEFAULT_LANGUAGE", "en")
    specs = load_profile_specs(profiles_dir=profiles_dir)
    log.info("Синхронизация %s профилей классов Devices (язык=%s)", len(specs), lang)
    for spec in specs:
        _sync_single_profile(spec, lang=lang, log=log)
    ensure_object_profiles(profiles_dir=profiles_dir, logger=log)
    log.info("Синхронизация профилей Devices завершена")
    return specs


def _is_descendant_of(name: str, root: str, parent_map: dict[str, str | None]) -> bool:
    cur = parent_map.get(name)
    seen: set[str] = set()
    while cur and cur not in seen:
        if cur == root:
            return True
        seen.add(cur)
        cur = parent_map.get(cur)
    return False


def get_leaf_device_types(
    profiles_dir: str | None = None,
    lang: str | None = None,
) -> list[dict[str, Any]]:
    """Возвращает карточки конечных типов устройств из поддерева Devices."""
    target_lang = lang or get_current_language()
    specs = load_profile_specs(profiles_dir=profiles_dir)
    parent_map = {s["name"]: s.get("parent") for s in specs}
    parents_with_children = {
        s.get("parent") for s in specs if s.get("parent")
    }

    leaves: list[dict[str, Any]] = []
    for spec in specs:
        name = spec["name"]
        if name in (ROOM_CLASS, MODE_CLASS, DEVICES_ROOT_CLASS):
            continue
        if not _is_descendant_of(name, DEVICES_ROOT_CLASS, parent_map):
            continue
        if name in parents_with_children:
            continue
        raw_params = spec.get("params") if isinstance(spec.get("params"), dict) else {}
        title_key = str(spec.get("title") or spec.get("description") or name)
        leaves.append(
            {
                "name": name,
                "title": translate(title_key, lang=target_lang),
                "parent": spec.get("parent") or DEVICES_ROOT_CLASS,
                "icon": raw_params.get("icon", "fas fa-microchip"),
                "color": raw_params.get("color", "#2196F3"),
                "device_profile": spec.get("device_profile", name.lower()),
            }
        )
    return leaves


def get_profile_titles_map(
    profiles_dir: str | None = None,
    lang: str | None = None,
) -> dict[str, str]:
    """Возвращает словарь {имя_класса: переведённый title} по всем YAML-профилям."""
    target_lang = lang or get_current_language()
    specs = load_profile_specs(profiles_dir=profiles_dir)
    return {
        s["name"]: translate(
            str(s.get("title") or s.get("description") or s["name"]),
            lang=target_lang,
        )
        for s in specs
    }
