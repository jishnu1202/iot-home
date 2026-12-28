# IoT Home

A desktop monitor for one ESP32-CAM. It receives WebSocket images, detects people with a single-class YOLOv3 model and reads optional serial telemetry. Telegram alerts and ThingSpeak uploads require separate opt-ins. Serial access is **read-only** while the firmware command protocol remains unverified.

## Try the offline demo

Use Windows PowerShell with Python 3.12 installed. The existing local development environment also runs these tests on Python 3.10.5.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe detect.py --demo
```

The 18-second replay uses synthetic frames and a dummy serial record. Expect a confirmed empty room, one visit, a frozen camera that clears the image, then a second visit with a simulated alert timeout. Click **Replay** to repeat. This mode skips local settings, model loading, serial enumeration and networking.

The remaining examples assume an activated environment. You can substitute the full path to its Python executable.

| Command | What it does |
|---|---|
| `python detect.py --demo` | Runs offline with all outputs disabled. |
| `python detect.py --preview` | Shows the camera without a model, serial access, settings or cloud integrations. Enter the camera address and click **Start camera**. |
| `python detect.py` | Starts the monitor. Connect the serial port and camera independently. A settings file is optional. |
| `python -m unittest discover -v` | Runs offscreen tests including loopback WebSocket and HTTP servers. The local model test is skipped by default. |

## Connect a camera and model

1. The firmware must send one complete binary image per WebSocket message. Use JPEG, at most 2 MiB per message and no more than 4096 pixels on either side. Firmware source and version are unavailable in this repository. Confirm these requirements with your device. HTTP MJPEG streams need a different client.
2. Enter a hostname or IP with optional port and path, for example `192.168.1.25:81/video`. The editable default is `ws://esp32.local`. Use plaintext only on an isolated trusted network. For `wss://`, use a trusted certificate matching the host.
3. For detection, put authorized `yolov3_custom_final.weights` beside `yolov3_custom.cfg` and `obj.names` in the project directory or your configured `model_dir`. The weights are not in Git.
4. Start the monitor and click **Start camera**. Stop ends the camera session. Serial monitoring and uploads continue until you disconnect serial or close the window. Closing cancels outstanding requests.

### How visits are counted

- Each received image contributes at most one observation. The screen and presence logic use the same boxes after non-maximum suppression. The inference worker keeps only the newest waiting frame.
- Two positive observations in the last three within two seconds confirm a visit. At least three consecutive negatives spanning three seconds confirm absence. Both rules use the times the images arrived.
- Images expire two seconds after arrival. The display clears and shows Unknown until a fresh result arrives. Slow processing can briefly clear the image during a single visit. The app discards visit evidence when two seconds pass without an accepted result, when consecutive accepted images arrived at least two seconds apart, or when the camera reconnects.
- An alert requires a new visit and a fresh armed reading at confirmation. Arming mid-visit does not generate an alert. A newly confirmed visit after a reconnect can alert again after the 10-second cooldown. A pending alert suppresses further sends. Timeouts remain unconfirmed and never trigger automatic resends. Explicit Telegram rate limits can retry within 30 seconds.
- These are initial thresholds. Validate them on representative footage. The host can prevent reuse of a received frame. Detecting a camera that repeatedly transmits the same stale image requires firmware capture IDs or timestamps.

## Serial input and opt-in services

Select the COM port and choose **Connect serial**. Use 115200 baud, 8 data bits, no parity and one stop bit. Send a newline after each UTF-8 JSON object. For example

```json
{"Energy1":12.5,"Energy2":8,"Energy3":1,"EnergyFan":3,"humidity":52,"temperature":24,"security":true}
```

Partial records are accepted. Numeric fields expire individually after 60 seconds. `security` accepts JSON booleans or integers 0 and 1, expires independently and stays local. Invalid and oversized records over 4096 bytes are discarded. Confirm device units and update frequency before interpreting values. The old serial codes `1` and `4` are intentionally disabled pending confirmation of command meanings, acknowledgements, heartbeat requirements and fail-safe behavior.

Copy [local_settings.example.json](local_settings.example.json) to `local_settings.json` next to `detect.py` **only if you do not already have one**. Relative model directories resolve from that file's directory. Never commit secrets or photos.

| Setting | Behavior |
|---|---|
| `telegram_enabled` | Set to `true` with `telegram_bot_token` and `telegram_chat_id` as strings for text alerts. |
| `telegram_photos` | Also set to `true` to transmit the annotated image to that chat. JPEG data stays in memory on this computer. |
| `thingspeak_enabled` | Set to `true` with `thingspeak_write_key` for uploads to the ThingSpeak HTTPS update endpoint. |

**Migrating existing settings.** Credentials alone leave cloud services off. The old `api_url` is ignored. Put only the write key in `thingspeak_write_key` and explicitly enable each desired service. The app uses Qt for asynchronous serial, WebSocket and HTTPS operations. It no longer requires pySerial, websocket-client, Requests or the old Telegram library.

ThingSpeak fields 1–6 correspond to the first six keys in the example, in order. Every 20 seconds the scheduler checks for new data. It sends only the newest fresh snapshot, backs off after failures and requires a positive entry ID for success. Samples between uploads are coalesced. There is no offline archive.

For a deliberate manual photo test, `python data_work.py --send-photo example.jpg` sends that file to the configured chat. Both Telegram switches must be enabled.

## Troubleshooting and tests

- **Camera unavailable** — confirm the WebSocket path, port and binary image format in preview. A failed connection retries automatically. Stop cancels retries.
- **Processing delayed** — the image was already two seconds old when processing finished. It cannot count toward a visit. Try preview to check the feed without detection. The camera retries after five seconds without incoming binary image data, even if the socket remains open.
- **Missing model or LFS pointer** — supply the full weights file. Verify all three assets are in the same directory. Preview and demo remain available.
- **Security Unknown** — check the serial connection, framing, field type and the age of the last security reading.
- **Alert or upload unconfirmed** — check connectivity and the remote service before manually resending. The event history omits credentials and raw server messages.
- **Optional full model test** — set `$env:IOT_TEST_MODEL = "1"` in PowerShell and run `python -m unittest discover -v` with the local weights in the project root. This runs two monitor sessions against a loopback camera.
