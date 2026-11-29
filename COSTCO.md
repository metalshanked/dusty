# Costco QX Revo compatibility

Choose the retail name printed on the box or shown in the Roborock phone app. An ID below identifies a reported unit. Regional versions and firmware can differ.

These entries describe the Roborock mobile app. Dusty has hardware verification for maps and live video on the Saros 20. All six QX variants still need independent Dusty tests for maps, selected-room jobs, routine write/readback, recurring schedules and streaming.

## Which models offer live view?

The first-generation Ultra advertises video calling. An Ultra 2 owner used live video, driving and voice. The original, Plus, Arc and MAX document obstacle sensing without a documented user-viewable video feed. A floor map works independently of Remote Viewing.

## QX Revo

- **Maps.** Floor mapping is documented.
- **Room cleaning.** The app supports selecting individual rooms.
- **Routines and schedules.** Custom routines and scheduled cleaning are listed. The listing does not specify multi-step limits.
- **Live view.** No documented Remote Viewing. The manual describes a Reactive Tech obstacle sensor.

[Roborock manual](https://support.roborock.com/hc/en-us/articles/42020930374553-Roborock-QX-Revo-FCC-User-Manual) · [App features in retailer listing](https://www.target.com/p/-/A-1014289258)

## QX Revo Arc

- **Maps.** Costco documents LiDAR navigation. An owner describes creating a room map.
- **Room cleaning.** An owner selected a kitchen and set water and mop settings for that room.
- **Routines and schedules.** An owner edited an existing routine and added a second, kitchen-only mopping step.
- **Live view.** No documented Remote Viewing. The manual describes a Reactive Tech obstacle sensor.

[Roborock manual](https://support.roborock.com/hc/en-us/articles/48513136757273-Roborock-QX-Revo-Arc-FCC-User-Manual) · [Costco specifications](https://www.costco.com/p/-/4000400650) · [Owner’s room-routine walkthrough](https://www.reddit.com/r/Roborock/comments/1phfrbd/mopping_boost_for_one_room_and_modifying_the_map/)

## QX Revo MAX

Reported device ID `roborock.vacuum.a294`.

- **Maps.** Costco documents LiDAR navigation. An owner recorded room IDs and zones on the active map.
- **Room cleaning.** The official app sent selected rooms in order, with per-room cleaning settings.
- **Routines and schedules.** An owner recorded the official app creating and editing room and zone steps against a local test server. Cloud schedule sync in Dusty is unverified.
- **Live view.** No documented Remote Viewing. Costco specifies Reactive Tech obstacle avoidance.

[Costco specifications](https://www.costco.ca/p/-/roborock-qx-revo-max-robot-vacuum-and-mop-with-25000-pa-suction-power/4201023166) · [Owner’s official-app observations](https://github.com/DonSidro/LocalRock/issues/144)

## QX Revo Plus

Reported device ID `roborock.vacuum.a168`.

- **Maps.** Costco specifies PreciSense LiDAR mapping.
- **Room cleaning.** Selected-room cleaning is unconfirmed in the exact-model sources reviewed.
- **Routines and schedules.** An owner who used both the Plus and Ultra 2 reports creating routines and schedules on both. Per-step settings on the Plus are unconfirmed.
- **Live view.** No documented Remote Viewing. The manual describes a Reactive Tech obstacle sensor.

[Costco specifications](https://www.costco.com/p/-/4000431693) · [Manufacturer manual via Costco](https://cdn.bfldr.com/U447IH35/as/xw9tng9j6zbktm29rm3nvjj/2791279_2791279_Roborcock_QX_Revo_Plus_User_Guide) · [Plus and Ultra 2 owner report](https://www.reddit.com/r/Roborock/comments/1u8rghc/first_day_with_costco_qx_revo_ultra_2/) · [Reported device ID](https://github.com/Python-roborock/local_roborock_server/issues/248)

## QX Revo Ultra

- **Maps.** The first-generation Ultra listing describes quick, multi-level and 3D mapping.
- **Room cleaning.** An owner reports selecting individual rooms for cleaning.
- **Routines and schedules.** The manual confirms scheduled cleaning. Multi-step room routines are unconfirmed in the first-generation sources reviewed.
- **Live view.** Yes, advertised. The first-generation Ultra listing specifies real-time video calls and two-way audio.

[Roborock manual](https://support.roborock.com/hc/en-us/articles/48801253293721-Roborock-QX-Revo-Ultra-FCC-User-Manual) · [Woot product listing](https://home.woot.com/offers/roborock-qx-revo-ultra-1-robot-vac-mop) · [Owner’s room selection report](https://www.reddit.com/r/Roborock/comments/1rr0ze2/qx_revo_ultra_curvx_new_quirks/)

## QX Revo Ultra 2

Reported device ID `roborock.vacuum.a298`.

- **Maps.** Owners describe mapped rooms, floor maps and no-go zones.
- **Room cleaning.** An owner reports running a routine that vacuums and mops the kitchen before the other rooms.
- **Routines and schedules.** Owners report setting up room-by-room routines and schedules.
- **Live view.** Yes, owner-tested in the Roborock app. An owner used live video, remote driving and voice.

[Costco specifications](https://www.costco.com/p/-/2064561) · [Owner’s live video test](https://www.reddit.com/r/Roborock/comments/1u8rghc/first_day_with_costco_qx_revo_ultra_2/) · [Owners’ room and routine reports](https://www.reddit.com/r/Roborock/comments/1w1k5zm/more_information_needed/) · [Reported device ID](https://github.com/Python-roborock/local_roborock_server/issues/193)
