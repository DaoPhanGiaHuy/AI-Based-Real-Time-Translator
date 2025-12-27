PHÁT TRIỂN THIẾT BỊ PHIÊN DỊCH THỜI GIAN THỰC DỰA TRÊN AI

<p align="">
  <img src="https://ia800309.us.archive.org/12/items/img_iuh/iuh.png" alt="IUH Logo" width="600">
  <br>
  <em>Hệ thống phiên dịch thời gian thực - Trường Đại học Công nghiệp TP. Hồ Chí Minh (IUH)</em>
</p>

Một bộ giải pháp cho phép phiên dịch thoại hai chiều thời gian thực trên thiết bị nhúng (Raspberry Pi hoặc Linux). Dự án tích hợp giao diện LVGL cho UI và một backend Python (Flask) xử lý nhận dạng giọng nói, dịch máy và TTS, tối ưu cho môi trường sử dụng hai tai nghe USB (agent/customer).

---

## 📸 Minh họa giao diện

<p align="">
  <img src="https://ia800309.us.archive.org/12/items/img_iuh/b%C3%A1o%20c%C3%A1o.png" alt="Main Menu Interface" width="700">
  <br>
  <em>Giao diện điều khiển chính trên màn hình cảm ứng</em>
</p>

---

Prerequisites

Before you continue, ensure you meet the following requirements:

* Python 3.8+ with `venv` (for backend).
* `cmake`, `gcc`, `make`, and development packages for SDL2/Wayland/X11 (for UI build).
* `ffmpeg`, `alsa-utils` (aplay/arecord), `libasound2`.
* Optional: `pulseaudio` if you use PulseAudio.
* A Linux environment (Raspberry Pi recommended). Windows is not officially supported.
* Basic familiarity with systemd (for service management) and ALSA device names (hw:X,0).

Quick Project Layout

- `lv_port_linux/` : LVGL-based UI source and build (binary at `lv_port_linux/build/bin/rasp_ui`).
- `Model/` : Backend Flask server, TTS/translation helpers, `backend_server.py`, `main2.py`, and `audio_config.json`.

Installation — full (numbered)

1. Clone repository and fetch submodules (if needed):

```bash
git clone <repo-url> my-translator-device
cd my-translator-device
git submodule update --init --recursive
```

2. Build UI (LVGL) — on the target (Raspberry Pi):

```bash
cd lv_port_linux
rm -rf build
cmake -B build .
cmake --build build
```

3. Prepare backend Python environment:

```bash
cd Model
python3 -m venv env
source env/bin/activate
pip install -r requirements.txt
```

4. Configure environment (example):

```bash
export GEMINI_API_KEY="<YOUR_API_KEY>"
```

5. Start backend (development):

```bash
source env/bin/activate
python backend_server.py
```

Running UI and Backend (examples)

- Run UI manually (stop display manager first if necessary):

```bash
cd lv_port_linux
sudo service lightdm stop
EVDEV_DEV_NAME=/dev/input/touchscreen0 ./build/bin/rasp_ui
# when finished
sudo service lightdm start
```

- Run backend (dev):

```bash
cd Model
source env/bin/activate
export GEMINI_API_KEY="<YOUR_API_KEY>"
python backend_server.py
```

Testing playback endpoint

- Create or use an mp3 at `/tmp/test.mp3` and call:

```bash
curl -X POST http://localhost:9999/play_test \
  -H "Content-Type: application/json" \
  -d '{"path":"/tmp/test.mp3"}'
```

Audio device management and checks

- The backend persists audio mapping in `Model/audio_config.json` with keys:
  - `audio_device_agent` (e.g. `hw:3,0`)
  - `audio_device_customer` (e.g. `hw:4,0`)
  - `audio_device` (pipe-separated list `hw:3,0|hw:4,0` for shared playback)

- Typical commands to inspect ALSA devices:

```bash
aplay -l
arecord -l
aplay -l | awk '/^card [0-9]+:/{gsub(/:/,"",$2); printf "hw:%s,0\n", $2}'
arecord -l | awk '/^card [0-9]+:/{gsub(/:/,"",$2); printf "hw:%s,0\n", $2}'
```

- See which process holds audio devices:

```bash
sudo lsof /dev/snd/pcm*
```

Endpoints of note (backend)

- `POST /process` — stop recording, run ASR/SPREC, translate, synthesize TTS, play to target headset.
- `POST /play_test` — play an MP3 path to configured devices.
- `GET/POST /logs` — fetch recent logs from `journalctl` (default unit `rasp-backend.service`) or from a file.

How to disable auto-start services

If you previously enabled auto-start systemd units, disable them:

```bash
sudo systemctl stop rasp-backend.service rasp-ui.service
sudo systemctl disable rasp-backend.service rasp-ui.service
# optional: mask to prevent accidental start
sudo systemctl mask rasp-backend.service rasp-ui.service
```

How to shut down the device safely

```bash
sudo shutdown -h now
# or
sudo poweroff
```

Usage examples and flags

- UI binary reads `EVDEV_DEV_NAME` to find the touchscreen input device. Example: `EVDEV_DEV_NAME=/dev/input/event4 ./build/bin/rasp_ui`.
- Backend uses `audio_config.json` and environment `AUDIO_DEVICE`, `AUDIO_DEVICE_AGENT`, `AUDIO_DEVICE_CUSTOMER` for overrides.

Contributing

1. Fork the repo and create a descriptive branch (e.g. `feat/tts-cache`).
2. Run tests and linting locally.
3. Open a PR with a clear description, testing steps, and any required hardware notes.
4. Keep PR changes focused; avoid unrelated reformatting.

Developer quick commands

```bash
# Build UI
cd lv_port_linux
rm -rf build
cmake -B build .
cmake --build build

# Run UI example
sudo service lightdm stop
EVDEV_DEV_NAME=/dev/input/touchscreen0 ./build/bin/rasp_ui
sudo service lightdm start

# Start backend
cd Model
source env/bin/activate
export GEMINI_API_KEY="<YOUR_API_KEY>"
python backend_server.py
```

Files I added/updated

- `lv_port_linux/SETUP.md` — focused setup for UI.
- `Model/README.md` — backend and model-specific docs.
- `README.md` (this file) — top-level project README.


