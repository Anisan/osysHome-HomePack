# HomePack — Home Device Blueprint

![HomePack Icon](static/HomePack.png)

Device class tree, rooms, house modes, and a simple object wizard for osysHome.

## Description

`HomePack` syncs YAML profiles from `profiles/` into classes and objects on startup. The admin UI lists devices/rooms/modes and provides an object editor (properties, reactions, image upload).

Category: **Devices**. Author: Eraser. Version: **0.41**.

## Main Features

- Sync class and seed-object profiles from YAML during `initialization()`
- Device tree: `Devices` → `Sensors` / `Controllers` / `Counter`
- Separate roots: `Room`, `Mode`
- Admin tabs: Devices / Rooms / Modes
- Create devices, rooms, and modes
- Object editor: profile-driven fields, reactions, image upload
- Auto-start `DarkTime` after profiles load
- UI and system string translations (12 locales)

## Class Tree

```
Devices
├── Sensors
│   ├── Button, OpenClose, Motion, Leak, Smoke
│   ├── CO2, Climat, Light, Power, Plant
├── Controllers
│   ├── Relay, Dimmer, RGB, TV, Curtains
│   ├── Thermostats, Fan, Valve, Lock, Siren
└── Counter

Room   (separate root)
Mode   (separate root)
```

## Seed Mode Objects

Synced objects of class `Mode`:

| Object     | Purpose                    |
|------------|----------------------------|
| `Night`    | Night mode                 |
| `Away`     | Away mode                  |
| `Economy`  | Economy mode               |
| `Alarm`    | Alarm / security           |
| `Presence` | Presence simulation        |
| `DarkTime` | Dark hours (by sun)        |

After plugin start, `DarkTime.start` is called (sun schedule; depends on `suntime`).

## Admin Panel

Route: `/admin/HomePack`

### Tabs

- **Devices** — devices grouped by room; add by profile type
- **Rooms** — `Room` objects
- **Modes** — `Mode` objects

### Object Editor

`/admin/HomePack?view=editor&object=<Name>`

- properties with UI params from the profile
- reactions (call other objects’ methods)
- image upload
- delete object (except protected seed modes)

## Module Layout

```
plugins/HomePack/
├── __init__.py              # HomePack(BasePlugin)
├── requirements.txt         # suntime
├── profiles/
│   ├── classes/             # class YAML profiles
│   └── objects/             # seed object YAML profiles
├── services/
│   ├── profiles.py          # ensure_profiles / YAML → DB sync
│   ├── devices.py           # admin, create & editor
│   └── i18n.py              # plugin translations
├── templates/
│   ├── devices.html
│   └── object_editor.html
├── static/
│   ├── HomePack.png
│   └── device-cards.css
└── translations/            # en + 11 locales
```

## YAML Profiles

### Class (`profiles/classes/*.yaml`)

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
      # method code (exec block)
```

Fields:

- `name`, `parent`, `version` — identity, parent, profile version
- `device_profile` — type key for the device wizard
- `params` — icon, color, group, `sort_order`; DB also gets `profile_owner=HomePack` and `profile_version`
- `template` — Jinja device/mode card
- `properties` / `methods` — class properties and methods

Bump `version` in YAML to push profile changes into the DB (respecting `protected` properties).

### Object (`profiles/objects/*.yaml`)

```yaml
name: Night
class: Mode
version: 1
description: Night
properties: { ... }
methods: { ... }
template: |   # optional
  ...
```

## Usage

For beginners: [docs/USER_GUIDE.md](docs/USER_GUIDE.md) (index: [docs/index.md](docs/index.md)). Russian: [docs/USER_GUIDE.ru.md](docs/USER_GUIDE.ru.md).

1. Install dependency: `pip install -r plugins/HomePack/requirements.txt` (or via the modules installer).
2. Restart osysHome — `ensure_profiles` runs and `DarkTime` auto-starts.
3. Open **HomePack** in the admin UI.
4. Create rooms, then devices of the desired types.
5. Add custom modes or edit properties in the object editor as needed.

Wire devices to MQTT/Zigbee via property binding in other plugins (not inside HomePack).

## Technical Notes

- Sync entrypoint: `plugins.HomePack.services.profiles.ensure_profiles`
- Profile owner: `profile_owner = HomePack`
- Protected properties (`params.protected`) keep their type on sync
- Descriptions/groups are translated from `translations/` using the system language
- Dependency: **suntime** (sunrise/sunset for `DarkTime`)

## Requirements

- osysHome (Flask, SQLAlchemy)
- `suntime`

## License

See the main osysHome project license.
