# HomePack — домашняя модель устройств

![HomePack Icon](static/HomePack.png)

Пакет профилей для osysHome: дерево классов устройств, комнаты, режимы дома и мастер объектов.

## Описание

Модуль `HomePack` при старте синхронизирует YAML-профили из `profiles/` с классами и объектами в БД. В админке — список устройств/комнат/режимов и редактор объекта (свойства, реакции, изображение).

Категория: **Devices**. Автор: Eraser. Версия: **0.41**.

## Основные возможности

- Синхронизация классов и seed-объектов из YAML при `initialization()`
- Дерево устройств: `Devices` → `Sensors` / `Controllers` / `Counter`
- Отдельные корни: `Room`, `Mode`
- Админка с вкладками Devices / Rooms / Modes
- Создание устройств, комнат и режимов
- Редактор объекта: поля по params, реакции, загрузка картинки
- Автозапуск объекта `DarkTime` после загрузки профилей
- Переводы UI и системных строк (12 локалей)

## Дерево классов

```
Devices
├── Sensors
│   ├── Button, OpenClose, Motion, Leak, Smoke
│   ├── CO2, Climat, Light, Power, Plant
├── Controllers
│   ├── Relay, Dimmer, RGB, TV, Curtains
│   ├── Thermostats, Fan, Valve, Lock, Siren
└── Counter

Room   (отдельный корень)
Mode   (отдельный корень)
```

## Seed-объекты режимов

При синхронизации создаются/обновляются объекты класса `Mode`:

| Объект     | Назначение              |
|------------|-------------------------|
| `Night`    | Ночной режим            |
| `Away`     | Режим «не дома»         |
| `Economy`  | Экономный режим         |
| `Alarm`    | Охрана / тревога        |
| `Presence` | Имитация присутствия    |
| `DarkTime` | Тёмное время суток (по солнцу) |

`DarkTime` после старта плагина вызывает метод `start` (расписание по координатам, зависимость `suntime`).

## Панель администратора

Маршрут: `/admin/HomePack`

### Вкладки

- **Devices** — устройства по комнатам, добавление по типу профиля
- **Rooms** — комнаты (`Room`)
- **Modes** — режимы дома (`Mode`)

### Редактор объекта

`/admin/HomePack?view=editor&object=<Name>`

- свойства с UI-параметрами из профиля
- реакции (вызов методов других объектов)
- загрузка изображения
- удаление объекта (кроме защищённых seed-режимов)

## Структура модуля

```
plugins/HomePack/
├── __init__.py              # HomePack(BasePlugin)
├── requirements.txt         # suntime
├── profiles/
│   ├── classes/             # YAML-профили классов
│   └── objects/             # YAML-профили seed-объектов
├── services/
│   ├── profiles.py          # ensure_profiles / синхронизация YAML → БД
│   ├── devices.py           # админка, создание и редактор объектов
│   └── i18n.py              # переводы плагина
├── templates/
│   ├── devices.html
│   └── object_editor.html
├── static/
│   ├── HomePack.png
│   └── device-cards.css
└── translations/            # en + 11 локалей
```

## Профили YAML

### Класс (`profiles/classes/*.yaml`)

```yaml
name: Button
title: Button
parent: Sensors
version: 7
device_profile: button
description: Button
params:
  icon: fas fa-hand-pointer
  color: "#9C27B0"
  group: sensors
  sort_order: 5
template: |
  {% extends "Sensors" %}
  ...
properties:
  status:
    type: int
    history: 7
    method: onChangeStatus
    description: Status
    params:
      group: state
methods:
  onChangeStatus:
    description: Status changed
    code: |
      # код метода (exec-блок)
```

Поля:

- `name`, `parent`, `version` — имя, родитель, версия профиля
- `device_profile` — ключ типа для мастера устройств
- `params` — иконка, цвет, группа, `sort_order`; в БД добавляются `profile_owner=HomePack` и `profile_version`
- `template` — Jinja-карточка устройства/режима
- `properties` / `methods` — свойства и методы класса

При повышении `version` в YAML профиль перезаписывает соответствующий класс в БД (с учётом `protected` у свойств).

### Объект (`profiles/objects/*.yaml`)

```yaml
name: Night
class: Mode
version: 1
description: Night
properties: { ... }
methods: { ... }
template: |   # опционально
  ...
```

## Использование

Для начинающих: [docs/USER_GUIDE.ru.md](docs/USER_GUIDE.ru.md) (индекс — [docs/index.ru.md](docs/index.ru.md)). English: [docs/USER_GUIDE.md](docs/USER_GUIDE.md).

1. Установите зависимость: `pip install -r plugins/HomePack/requirements.txt` (или через установщик модулей).
2. Перезапустите osysHome — при старте вызовутся `ensure_profiles` и автозапуск `DarkTime`.
3. Откройте **HomePack** в админке.
4. Создайте комнаты, затем устройства нужных типов.
5. При необходимости добавьте свои режимы или отредактируйте свойства в редакторе.

Связь с MQTT/Zigbee и т.п. — через binding свойств в других плагинах (не через HomePack).

## Технические детали

- Синхронизация: `plugins.HomePack.services.profiles.ensure_profiles`
- Владелец профиля: `profile_owner = HomePack`
- Защищённые свойства (`params.protected`) не меняют тип при синхронизации
- Переводы описаний/групп берутся из `translations/` по системному языку
- Зависимость: **suntime** (расчёт восхода/заката для `DarkTime`)

## Требования

- osysHome (Flask, SQLAlchemy)
- `suntime`

## Лицензия

См. лицензию основного проекта osysHome.
