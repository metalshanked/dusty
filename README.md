# Dusty

Dusty controls compatible Roborock vacuums from a desktop window or a web browser. It uses the Roborock account from your phone for rooms, routines and schedules. The Saros 20 has been tested with maps and live video. Support on other models depends on the device's V1 protocol and available features.

## Downloads

From this repository’s **Releases** page, choose the Windows x64 installer, the Mac ZIP for Apple Silicon or Intel, or the Linux AMD64 Docker image archive. Each release includes SHA-256 checksums. For the Docker archive, use the load and run instructions below. Release preparation is documented in [RELEASING.md](RELEASING.md).

## Model compatibility

Open **Check model compatibility** on the sign-in screen, or **Settings → Model compatibility**. Search by retail name, store, or model ID. After sign-in the guide also shows the controller detected for each device on your Roborock account. The same guide ships with the web, Windows and Mac apps.

| Model or family | Evidence for Dusty 0.1.0 |
| --- | --- |
| Saros 20, `roborock.vacuum.a288` | Maps and live video verified. |
| Original Q Revo / Qrevo (P10), S4 Max, S5 Max, S6, S7, S8, Q5, Q7, Q7 Max and Q8 Max | Listed by python-roborock. Individual Dusty features still need testing on these models. |
| Costco QX Revo, Plus, Ultra, Ultra 2, Arc and MAX | Dusty hardware testing is pending for all six. Owners have reported Plus as a168, MAX as a294 and Ultra 2 as a298. Search “Costco” and expand **Roborock app features** beside the exact retail name. |
| B01 variants, including reported Q7 M5+ and Q7 TF+ units | Dusty 0.1.0 uses the SDK's V1 vacuum controls. B01 controls are unsupported. |
| Other regional models or bundles | Look up the exact model in the directory. An unlisted vacuum can still work when the SDK detects the supported controls. Maps, dock functions, room editing, recurring schedules and camera features depend on the hardware and firmware. |

The offline [model directory](static/models.json) draws retail names from [Roborock US](https://help.roborock.com/us/), [Roborock Germany](https://help.roborock.com/de/) and [Costco](https://www.costco.com/opt/robot-vacuums). SDK evidence comes from the [library's device list](https://python-roborock.readthedocs.io/en/latest/supported_devices.html) and the model constants in [python-roborock 7.33.0](https://pypi.org/project/python-roborock/7.33.0/). Additional retail IDs are attributed to [community device reports](https://github.com/Python-roborock/local_roborock_server/blob/main/docs/tested_vacuums.md). Coverage was reviewed on November 29, 2026.

See the [Costco QX Revo feature guide](COSTCO.md) for maps, room cleaning, routines and live view on each variant.

## Install the desktop app

On Windows x64, run the Dusty Setup installer and open Dusty from Start. On macOS, choose the ZIP for your processor (Apple Silicon or Intel), extract it, and drag **Dusty.app** into Applications. Open Dusty and sign in with your Roborock account. The desktop downloads include Python, the browser engine and the compiled interface. The app uses the network to reach Roborock and your vacuum.

Each desktop installation has a private local service and its own sign-in. Select **Remember me** to keep that installation signed in for up to 90 days. Upgrades reuse the same profile. Closing the window ends the local service and live camera session. To access Dusty from other devices on your LAN, use the Docker deployment below.

The initial desktop builds are for testing. The Windows installer has no publisher signature and the Mac builds are ad-hoc signed and unnotarized. See [Apple's guide to opening downloaded apps](https://support.apple.com/en-us/102445).

## Run the web app with Docker

The supplied Linux x64 image can be loaded with `docker load -i Dusty-0.1.0-docker-linux-amd64.tar.gz`. If you build from source, use the build command below. Run one container on the Docker host.

```powershell
# Run from the Dusty project directory
docker build -t dusty:0.1.0 .
docker run -d --name dusty -p 127.0.0.1:8765:8765 --mount type=volume,source=dusty_data,target=/data dusty:0.1.0
```

Open **http://127.0.0.1:8765** on the Docker host. If the container already exists, use `docker start dusty`. Sign in with the email code from Roborock, then select your vacuum. The robot and host need their normal access to Roborock.

Select **Remember me on this browser for 90 days** when entering the code. The browser holds a private cookie that unlocks the encrypted Roborock session in the named `/data` volume. Use the same browser profile and hostname after restarting or replacing the container, and mount the same volume. The 90 days start at sign-in. Signing out removes the saved session. Clearing cookies, switching from localhost to a LAN address, losing the volume, or Roborock revoking access requires pairing again. With the box unchecked, the app uses a browser-session cookie and restarting the container ends the sign-in.

## Serve to the home LAN

Set `$lanIp` to the Docker host's private IPv4 address. A DHCP reservation keeps the address in the certificate valid. On a fresh deployment, build the image and provision the TLS volume once. Then start the app with both host bindings. The first command that uses the TLS volume exits after generating the certificate.

```powershell
$lanIp = '192.168.1.20' # Replace with the host's LAN address.
docker build -t dusty:0.1.0 .
docker run --rm --network none --mount type=volume,source=dusty_tls,target=/run/dusty-tls --entrypoint python dusty:0.1.0 -m dusty.lan $lanIp
docker run -d --name dusty -e "DUSTY_LAN_IP=$lanIp" -p 127.0.0.1:8765:8765 -p "${lanIp}:8766:8766" --mount type=volume,source=dusty_data,target=/data --mount type=volume,source=dusty_tls,target=/run/dusty-tls,readonly dusty:0.1.0
docker cp dusty:/run/dusty-tls/identity/Dusty-LAN.cer .
```

Install the exported public certificate as a trusted root on each viewing device. Open `https://<host-LAN-IP>:8766/` from your home network and sign in from that browser. The localhost and LAN listeners share the same single-owner backend. If another browser already owns the session, sign out there first. Allow inbound TCP 8766 from the home subnet in the host firewall if required.

The TLS volume retains the server key across container replacement. The issuing key is discarded during setup. To change the LAN IP or renew the one-year server certificate, provision a new TLS volume and trust its new public certificate on your viewing devices.

## Test the map and camera

1. Check the current map and camera in the mobile app. End the mobile camera preview before testing the web camera.
2. Open **Settings → Device tools → Fetch current map** and compare the floor layout. The map test makes a fresh device request. Open **Camera** in the main navigation to test video.
3. Draw your Roborock Remote Viewing pattern across at least four dots, or tap them in order. For a numeric credential, choose **Numeric PIN**. When the form says **Ready to unlock**, select **Unlock & start video**. The viewer confirms the unlock and then waits for the first video frame. Move an object in front of the stationary robot and watch the decoded-frame counter advance for at least ten seconds. Stop, reopen and repeat, then stop again.
4. In the same browser tab, open **Settings → Device tools**, fetch the map, confirm what you saw and download the report. It includes firmware, SDK version and separate outcomes for map and video. Reports are stored in SQLite in the data volume. Household map caches live in temporary container memory on Linux. Video goes to the browser over WebRTC.

## Cleaning history

Open **History** on the dashboard to see the start, end, duration, area and completion status of the runs Dusty has imported from the robot. Expand **View cleaning map** when a floor plan and path are available. **Freshness** uses the paths Dusty can match to the selected floor. A run with **Path unavailable** still appears in history, and its room coverage is unverified.

Dusty keeps imported runs and their available coverage maps in its local data directory, or in the `dusty_data` volume for Docker. History is separate for each Roborock account and robot, survives restarts, and displays records from the last 120 days.

## Mobile synchronization

| Operation | Where it takes effect |
| --- | --- |
| Clear Message Center | Under **Settings → Roborock inbox**, choose **Open inbox**, select **Clear all** and confirm the account-wide count. The web app deletes device notifications, warnings, system and sharing messages by ID and checks the cloud inbox afterward. Promotions have a separate mobile feed. The phone may display a previously cached list until it fetches that category again. |
| Read floors and room names | **Refresh from Roborock** reads the current device mappings and cloud room names. |
| Rename a room | Open **Dashboard → Edit map → Rooms → Rename**, then pick a room from the map or list. Dusty checks the active floor and preserves the other room assignments. Renaming requires an editable room table from Roborock. |
| Split or merge rooms, edit invisible walls and zones | Use **Rooms** for split and merge, and **Walls & zones** for invisible walls, no-go zones and no-mop zones. The editor stays open after each save. Select **Done editing** to return to the dashboard map. To erase an area from the map, use **Remove** in the Roborock app if available on your model. |
| Run an existing routine | Refresh, then choose **Run**. The server checks that the routine belongs to the selected vacuum. |
| Create or edit a room routine | Open **Routines** in the main navigation. Choose **New routine** or **Edit** beside an existing routine. Add or reorder room-cleaning steps and choose suction, water level, mop route and passes. Available modes come from the selected vacuum. Steps can target different rooms or revisit the same room. |
| Schedule a routine | Add one or more **Recurring schedules**, select weekdays, local start time and IANA time zone, then **Save to Roborock**. A schedule has its own enable switch. The routine must also be enabled. Leaving the timer list empty gives you a manual routine. |
| Edit an existing schedule | Under **Routines**, select **Edit** beside the routine to change its recurring schedules. Schedule-only edits preserve the mobile action list. For jobs saved directly on the vacuum, choose **Device schedules** in the routine library. You can enable or pause a job, and change the days and time of a compatible weekly job. |

For example, add the kitchen to step one with the desired suction and water level. Add the hallway to step two with its own profile. Add a weekly Monday timer at 09:00 in the home's time zone. Save, then reopen the routine in the mobile app to check the room order, settings and time. For an initial compatibility check you can leave the timer paused. Recurring execution belongs to Roborock and does not depend on keeping this container running.

The editor registers new or changed room sets on the active floor, checks for concurrent mobile edits and reads the cloud scene back before reporting success. A rename or change to the routine's master enable switch uses a separate native write. If a request times out, refresh both apps before retrying. Cloud readback verifies the stored configuration. Phone display and scheduled execution still require validation on your firmware.

For a first write test, use a disposable routine or room name. If Roborock times out during a write, refresh both views before retrying. An intermediate cloud room or robot-side room selection can exist even if a later step fails. Dusty keeps Roborock as the source of truth and runs no independent scheduler.

The dashboard also exposes upstream cleaning and dock controls where available.

## Desktop camera

Open **Camera**, enter your Remote Viewing pattern or PIN, and choose **Unlock & start video**. **Navigation → Cruise** fits the active floor to the map. Select **Expand map** for a larger view. Scroll, pinch or use **+** and **−** to zoom. Drag to pan and select **Fit** to see the whole floor again. Click a spot or select a room, then choose **Go here** to send the vacuum there while the camera stays on. **Stop cruise** ends the trip. **End live view** beside **Full screen** closes the camera and requests a stop for a trip started in this viewer.

**Full screen** uses the browser's fullscreen mode and preserves the camera's aspect ratio. Select **Show controls** to open the side panel over the video. **Hide controls** clears the view. Use **Exit full screen** or Escape to return to the page.

**Robot voice volume** sets the vacuum's device-wide voice level. Release the slider to save, or use the speaker button to mute and restore the previous level. The camera viewer reads the setting back from the robot. In full screen, the same control is in **Show controls**.

The vacuum may still announce Remote Viewing when its voice volume is set to zero.

During playback, **Listen** plays the robot microphone and **Talk** sends audio from the selected browser microphone after permission. **Save photo** downloads a JPEG at the incoming resolution. **Record clip** starts a video-only recording and shows elapsed time on the picture. Choose **Stop & save clip** to download it. Ending live view or reaching five minutes also finishes the clip. The download status includes a link to download the latest clip or photo again while the page is open.

**Quality preset** requests Auto, SD, HD or Full HD at unlock or during playback. **Receiving** shows the actual decoded frame size. Firmware can accept a preset while continuing to send the same resolution. If a live switch fails, the viewer shows the last accepted preset and keeps your choice for the next unlock. Select HD again if a Full HD preview fails to open.

For manual driving, choose **Manual steering → Enable steering**, then click a direction or use the arrow keys with a direction button focused. Each input sends one short move. **End steering** releases manual control. **Return to dock** requests docking. **Find pet** appears for vacuums that advertise pet search and asks for confirmation before starting the search.

## Typed and spoken commands

Open **Assistant** on the Dashboard. Type **vacuum the kitchen**, **clean the kitchen**, or **return to the dock**, then select **Preview** and **Send command**. Use the exact name of one room on the active floor. **Vacuum** sets the robot to Vacuum-only mode and makes one pass. **Clean** makes one pass in the current mode.

On builds that bundle the offline speech model, select **Use mic** and allow microphone access to speak a command in US English. Select **Stop listening** when you finish, or let the eight-second recording end. Dusty transcribes the recording in the browser. Review or edit the transcript before previewing. Microphone input requires an HTTPS or localhost page and browser microphone support.

## Local API for scripts

Sign in and open **Settings → Local API tokens**. Give each script a name, choose **Read only** for monitoring, then select **Create token** and copy it once. **Read and control** also allows changes such as starting a clean, saving routines or clearing the inbox. Both permissions cover device and inbox HTTP endpoints. The camera’s live stream and account management use the interactive app.

Send the token in the `Authorization: Bearer` header. Tokens work after a restart with the same data volume. They expire after 90 days, and Roborock must still accept the saved account session. Select **Revoke** beside a token to disable it immediately. Explicitly signing out revokes the installation’s tokens, as does signing into a different account. Closing the browser or desktop window keeps them.

This Python example prints the state and battery for your Saros 20. It prompts privately for a token or reads `DUSTY_TOKEN` from your environment. For the desktop app, keep Dusty open and set `DUSTY_URL` to the API address shown in Settings. Each installation manages its own tokens.

```python
import json
import os
from getpass import getpass
from urllib.parse import quote
from urllib.request import Request, urlopen

base = os.getenv("DUSTY_URL", "http://127.0.0.1:8765").rstrip("/")
token = os.getenv("DUSTY_TOKEN") or getpass("Dusty API token: ")

def get(path):
    request = Request(base + path, headers={"Authorization": "Bearer " + token})
    with urlopen(request, timeout=45) as response:
        return json.load(response)

devices = get("/api/devices")
matches = [d for d in devices if d["supported"] and
           (d["name"].casefold() == "saros 20" or d["model"] == "roborock.vacuum.a288")]
if len(matches) != 1:
    raise SystemExit("Choose your vacuum by its duid from /api/devices.")
robot = matches[0]
status = get("/api/devices/" + quote(robot["duid"], safe="") + "/status")
print(robot["name"], status["state"], status["battery"], "%")
```

## Development

Docker and desktop packaging prepare the pinned English speech model automatically. When running directly from source, run `python tools/prepare_voice.py static/voice/model.tar.gz` to enable voice.

New device features can reuse the selected robot’s controller in `robot.py` and the existing authenticated API. Related routes live in feature modules such as `dusty/workflows.py` and `dusty/hardware.py`. Check the device’s reported capabilities before showing a new control, and test its request and response with a fixture. New Roborock firmware features need explicit support in Dusty or its Python SDK.

The Docker build type-checks and bundles the TypeScript dashboard. The camera test uses ordinary browser JavaScript. FastAPI serves both from port 8765. Run the regression tests against the built image from the project directory with:

```powershell
docker run --rm --mount "type=bind,source=$((Get-Location).Path)\tests,target=/tests,readonly" --entrypoint python dusty:0.1.0 -m unittest discover -s /tests -v
```

See [desktop build and test instructions](desktop/README.md) and [upstream credits](NOTICE).
