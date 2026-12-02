# HomePack — beginner’s guide

A short guide to first steps: rooms, devices, modes, and UI cards. YAML and API details are not covered here — see [README.md](../README.md).

## 1. Why HomePack

`HomePack` defines a **home model** in osysHome:

- rooms where you group equipment;
- devices (sensors and actuators) with ready-made cards;
- house modes (night, away, alarm, and so on).

After the plugin is installed, startup loads standard device types and several seed modes. Manage everything in the admin UI at `/admin/HomePack`; cards are also available on `/page/HomePack`.

## 2. Three entities in plain words

### Room (`Room`)

A place in the home: “Living room”, “Kitchen”, “Hallway”. Devices are usually assigned to a room so the list stays clear.

### Device

An object of a ready-made type: motion sensor, relay, dimmer, climate, and so on. Each type has its own card and property set (state, battery, online status, etc.).

### Mode (`Mode`)

A house scenario or state: night, away, economy, alarm. Modes can be turned on/off and configured for which devices they affect.

## 3. First run

1. Open **HomePack** in the browser: `/admin/HomePack`.
2. Go to the **Rooms** tab and create one or two rooms (name and description).
3. Open the **Devices** tab and add a device:
   - pick a type (sensor or controller);
   - set a name/description;
   - choose a room.
4. Open the editor from the device card and adjust the description, room, or upload an image if needed.

Recommended order: **rooms first, then devices**. That way equipment is placed in rooms from the start.

## 4. Object editor

The editor opens from a card: `/admin/HomePack?view=editor&object=<Name>`.

Beginners usually change:

- **description** — the friendly name on the card;
- **room** (location property) — which room the device belongs to;
- **basic properties** — thresholds, timeouts, device lists on modes;
- **image** — background or picture for a room/object (when the field is available).

### Reactions

Some devices (for example buttons) support **reactions**: an event (press, hold) calls a method on another object — “turn on light”, “toggle relay”, and so on. In the editor these are rows “event → object → method”. One or two reactions are enough to start; add more automation later.

## 5. Built-in modes

On install, these `Mode` objects already exist:

| Object | Purpose |
| :--- | :--- |
| `Night` | Night mode — usually turns selected devices off; may turn others on when night ends |
| `Away` | Away / not at home |
| `Economy` | Economy mode |
| `Alarm` | Alarm / security |
| `Presence` | Presence simulation |
| `DarkTime` | Dark hours (by sunrise/sunset) |

Open a mode on the **Modes** tab and check device lists and parameters in the editor — for example, `Night` lets you choose what to turn off at night and what to turn on when night ends. Seed modes are protected from deletion; custom modes can be created and removed.

## 6. Viewing: admin vs user page

| Page | URL | What you can do |
| :--- | :--- | :--- |
| Admin | `/admin/HomePack` | Create, edit, and delete objects |
| User page | `/page/HomePack` | View cards and control without CRUD |

You can set `/page/HomePack` as the user’s home page for quick access to devices.

## 7. Hardware binding

HomePack builds a **logical model**: objects, properties, and cards. Sensors and relays are connected by other plugins (MQTT, Zigbee, etc.) via **property binding**.

Flow: create the object in HomePack first, then link a property to a topic or device in the matching plugin. More on binding in the project docs (`docs/binding.md`).

## 8. FAQ

**Start with devices or rooms?**  
Rooms first. Otherwise devices end up unassigned or you have to re-link them later.

**Why can’t I delete Night / Away and other seed modes?**  
They are protected seed objects. You can configure them, but not delete them. Custom modes can be removed freely.

**Is a device without a room OK?**  
Yes — it appears in the unassigned group. For clarity, set a room in the editor right away.

**What do the online indicator and battery on the card mean?**  
`alive` means the device responded recently; battery is the charge level when the sensor reports it. Values appear after binding to a real data source.

**Where to read next?**  
Module overview, type tree, and profile layout — [README.md](../README.md).
