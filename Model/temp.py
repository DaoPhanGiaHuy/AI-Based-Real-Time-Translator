import os
import threading
import tempfile
from datetime import datetime
import numpy as np
import sounddevice as sd
from scipy.io.wavfile import write
from flask import Flask, request, jsonify
import json
import subprocess
import shlex
import os
import time
import shutil
import asyncio
import signal

# optional Edge TTS import (async API). If not installed we fall back to espeak.
try:
    import edge_tts
    HAS_EDGE_TTS = True
except Exception:
    HAS_EDGE_TTS = False

# ===================================================================
# IMPORT CÁC MODULE LOGIC VÀ DỮ LIỆU CỦA BẠN
# ===================================================================
# Dịch vụ dịch thuật đã được nâng cấp với Gemini
import translator_service 
# Module nhận dạng giọng nói và vai trò
import SPREC
# Dữ liệu mã ngôn ngữ cho việc nhận dạng
from languages import RECOGNITION_CODES

# Edge TTS voice mapping: map UI country keys to recommended Edge neural voices
EDGE_VOICE_MAP = {
    "China": "zh-CN-XiaoxiaoNeural",
    "England": "en-GB-MiaNeural",
    "France": "fr-FR-DeniseNeural",
    "Germany": "de-DE-KatjaNeural",
    "Indonesia": "id-ID-ArdiNeural",
    "Japan": "ja-JP-NanamiNeural",
    "Korea": "ko-KR-SunHiNeural",
    "Russia": "ru-RU-SvetlanaNeural",
    "Thailand": "th-TH-NiwatNeural",
    "Vietnam": "vi-VN-HoaiMyNeural",
}

# ===================================================================
# CẤU HÌNH VÀ BIẾN TOÀN CỤC
# ===================================================================
SAMPLERATE = 16000
WEEKDAY_MAP_VI = { 0: 'T2', 1: 'T3', 2: 'T4', 3: 'T5', 4: 'T6', 5: 'T7', 6: 'CN' }

# Khởi tạo Flask App
app = Flask(__name__)

# Đối tượng toàn cục quản lý việc ghi âm
recorder = {
    "is_recording": False,
    # for arecord mode we store subprocess and path
    "process": None,
    "wav_path": None,
}

# ===================================================================
# CHỨC NĂNG GHI ÂM VÀ LOG
# ===================================================================

def get_usb_audio_devices():
    """Return a dict with lists of input and output ALSA hw addresses found on the system.
    Example: { 'inputs': ['hw:4,0'], 'outputs': ['hw:3,0', 'hw:4,0'] }
    """
    inputs = []
    outputs = []
    try:
        aplay_out = subprocess.check_output(['aplay', '-l'], stderr=subprocess.STDOUT, text=True)
    except Exception:
        aplay_out = ''
    try:
        arecord_out = subprocess.check_output(['arecord', '-l'], stderr=subprocess.STDOUT, text=True)
    except Exception:
        arecord_out = ''

    # parse aplay for outputs
    card = None
    for line in aplay_out.splitlines():
        line = line.strip()
        if line.startswith('card'):
            parts = line.split()
            try:
                idx = parts.index('card')
                cardnum = parts[idx+1].rstrip(':')
                card = cardnum
            except Exception:
                card = None
        if card is not None and 'device' in line and ('USB' in line or 'usb' in line or 'Headset' in line):
            parts = line.split()
            try:
                idx = parts.index('device')
                devnum = parts[idx+1].rstrip(':')
                outputs.append(f'hw:{card},{devnum}')
            except Exception:
                pass

    # parse arecord for inputs
    card = None
    for line in arecord_out.splitlines():
        line = line.strip()
        if line.startswith('card'):
            parts = line.split()
            try:
                idx = parts.index('card')
                cardnum = parts[idx+1].rstrip(':')
                card = cardnum
            except Exception:
                card = None
        if card is not None and 'device' in line and ('USB' in line or 'usb' in line or 'Microphone' in line or 'Input' in line):
            parts = line.split()
            try:
                idx = parts.index('device')
                devnum = parts[idx+1].rstrip(':')
                inputs.append(f'hw:{card},{devnum}')
            except Exception:
                pass

    # dedupe
    inputs = list(dict.fromkeys(inputs))
    outputs = list(dict.fromkeys(outputs))
    return {'inputs': inputs, 'outputs': outputs}


def start_recording_thread():
    """Start a background arecord process to record until stopped.
    We prefer a USB input device if available. The process writes to a temp wav file
    and recorder['wav_path'] is set so stop_and_save_audio can return it.
    """
    # prepare temp file path
    tmp = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
    tmp_path = tmp.name
    tmp.close()

    # choose input device: env override -> detected USB inputs -> default
    env_dev = os.environ.get('AUDIO_INPUT')
    device = None
    if env_dev:
        device = env_dev
    else:
        devs = get_usb_audio_devices()
        if devs['inputs']:
            device = devs['inputs'][0]

    # If device is an 'hw:x,y' address, prefer using the ALSA plug plugin so
    # ALSA can do rate conversion (avoids "rate is not accurate" warnings).
    if device and device.startswith('hw:'):
        try:
            device = f'plughw:{device[3:]}'
        except Exception:
            # if anything unexpected, leave device as-is
            pass

    # build arecord command
    cmd = ['arecord', '-f', 'S16_LE', '-c', '1', '-r', str(SAMPLERATE), tmp_path]
    if device:
        cmd = ['arecord', '-D', device, '-f', 'S16_LE', '-c', '1', '-r', str(SAMPLERATE), tmp_path]

    try:
        p = subprocess.Popen(cmd)
        recorder['process'] = p
        recorder['wav_path'] = tmp_path
        recorder['is_recording'] = True
        print(f">>> Bắt đầu ghi âm... arecord pid={p.pid}, path={tmp_path}, device={device or 'default'}")
    except Exception as e:
        recorder['is_recording'] = False
        recorder['process'] = None
        recorder['wav_path'] = None
        print(f"!!! Lỗi khi bắt đầu luồng ghi âm (arecord): {e}")

def stop_and_save_audio():
    """Stop the arecord subprocess and return the wav path.
    Returns None on failure.
    """
    if not recorder.get('is_recording') or not recorder.get('process'):
        return None

    try:
        p = recorder['process']
        print(f">>> Stopping arecord pid={p.pid}...")
        # Send SIGTERM and give the process a short moment to flush buffers.
        try:
            # prefer sending SIGTERM explicitly
            p.send_signal(signal.SIGTERM)
        except Exception:
            try:
                p.terminate()
            except Exception:
                pass

        # Small sleep to allow arecord to flush internal buffers and close file
        # increase to 0.5s to reduce Interrupted system call on slower devices
        time.sleep(0.5)

        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
            except Exception:
                pass

        recorder['is_recording'] = False
        wav_path = recorder.get('wav_path')
        recorder['process'] = None
        recorder['wav_path'] = None
        print('>>> Đã dừng ghi âm.')
        if not wav_path or not os.path.exists(wav_path):
            print('!!! Không có dữ liệu âm thanh để lưu hoặc file không tồn tại.')
            return None

        # Wait a short while for file size to stabilize to avoid truncated files
        try:
            prev_size = -1
            for _ in range(10):
                size = os.path.getsize(wav_path)
                if size == prev_size:
                    break
                prev_size = size
                time.sleep(0.05)
            # If file is suspiciously small, consider it a failed capture
            if prev_size < 2048:
                print(f"!!! Captured wav too small ({prev_size} bytes) - likely truncated or silent.")
                return None
        except Exception as e:
            print(f"!!! Warning while checking wav file size: {e}")

        print(f">>> Âm thanh đã được lưu vào: {wav_path} (size={prev_size})")
        return wav_path
    except Exception as e:
        print(f"!!! Lỗi khi dừng và lưu âm thanh (arecord): {e}")
        return None
        return None

def log_to_file(source_text, translated_text):
    """Ghi kết quả vào file log.txt với header ngày tháng."""
    try:
        log_path = os.path.join(os.path.dirname(__file__), 'log.txt')
        now = datetime.now()
        day_of_week = WEEKDAY_MAP_VI[now.weekday()]
        date_str = now.strftime("%d-%m-%Y")
        header = f"--------{day_of_week}-{date_str}----------\n"
        
        # Kiểm tra sự tồn tại của header một cách hiệu quả hơn
        header_needed = not os.path.exists(log_path)
        if not header_needed:
            with open(log_path, "r", encoding="utf-8") as f:
                content = f.read()
                if header not in content:
                    header_needed = True

        with open(log_path, "a", encoding="utf-8") as f:
            if header_needed:
                f.write(header)
            f.write(f"Bạn nói: {source_text}\nDịch ra: {translated_text}\n\n")
            
        print(">>> Đã ghi log thành công.")
    except Exception as e:
        print(f"!!! Lỗi khi ghi log: {e}")


# -------------------------------------------------------------------
# AUDIO PLAYBACK HELPERS
# - Detect a USB audio card using `aplay -l` and pick the first USB device.
# - Play a WAV file to that device using `aplay -D <device>` (plughw card,device)
# - Generate a simple TTS WAV using `espeak` (lightweight, offline). If
#   espeak is not available you can replace this with another TTS engine.
# -------------------------------------------------------------------

def find_usb_alsa_device():
    """Return an ALSA device string like 'plughw:1,0' for the first USB audio device.
    If none found, return 'default'."""
    try:
        out = subprocess.check_output(['aplay', '-l'], stderr=subprocess.STDOUT, text=True)
    except Exception:
        return 'default'

    # Parse lines like: card 1: Device [USB PnP Sound Device], device 0: USB Audio
    card = None
    device = None
    for line in out.splitlines():
        if 'card' in line and ('USB' in line or 'Headset' in line or 'Microphone' in line):
            # try to extract card number
            parts = line.split()
            try:
                idx = parts.index('card')
                card = parts[idx+1].strip(':')
                # card token might be like '1:' -> remove trailing ':'
                card = card.rstrip(':')
            except Exception:
                continue
            # Look ahead for a device line following this card
            # Keep scanning following lines for 'device X:'
            continue
        if card is not None and 'device' in line:
            parts = line.split()
            try:
                idx = parts.index('device')
                device = parts[idx+1].strip(':')
                device = device.rstrip(':')
                # got both card and device
                return f'plughw:{card},{device}'
            except Exception:
                continue

    return 'default'


def check_alsa_device_available(device, test_duration=0.1):
    """Quickly test whether an ALSA device can be opened for playback.
    Returns True if aplay can open the device and play a tiny chunk from /dev/zero.
    """
    if not device or device == 'default':
        return True
    # normalize hw: -> plughw:
    if device.startswith('hw:'):
        device = f'plughw:{device[3:]}'

    aplay = shutil.which('aplay')
    if not aplay:
        # If aplay missing, we can't test; assume available
        return True

    cmd = [aplay, '-D', device, '-q', '/dev/zero', '-d', str(test_duration)]
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2)
        return p.returncode == 0
    except Exception:
        return False


def play_wav_to_device(wav_path, alsa_device=None):
    """Play the WAV file at wav_path to the specified ALSA device (or auto-detect).
    This spawns a subprocess and returns when playback finishes."""
    if not alsa_device:
        alsa_device = find_usb_alsa_device()

    if alsa_device == 'default':
        cmd = ['aplay', wav_path]
    else:
        cmd = ['aplay', '-D', alsa_device, wav_path]

    try:
        subprocess.run(cmd, check=False)
    except Exception as e:
        print(f"!!! Lỗi khi phát audio: {e}")


def play_wav_to_devices(wav_path, alsa_devices=None):
    """Play wav to multiple ALSA devices simultaneously. If alsa_devices is None,
    try env AUDIO_DEVICE (comma separated) then auto-detect USB outputs.
    This function waits for all players to finish before returning.
    """
    devices = []
    env = os.environ.get('AUDIO_DEVICE')
    if alsa_devices:
        devices = alsa_devices
    elif env:
        devices = [d.strip() for d in env.split(',') if d.strip()]
    else:
        detected = get_usb_audio_devices()
        devices = detected.get('outputs', [])

    print(f">>> play_wav_to_devices: devices={devices}")
    if not devices:
        # fallback to default single-play
        try:
            print(f">>> play_wav_to_devices: fallback -> aplay {wav_path}")
            r = subprocess.run(['aplay', wav_path], check=False, capture_output=True, text=True)
            print(f">>> fallback aplay returncode={r.returncode}, stderr={r.stderr.strip()}")
        except Exception as e:
            print(f"!!! Lỗi khi phát audio (fallback): {e}")
        return

    procs = []
    for dev in devices:
        # Determine a practical device string to use. For 'hw:x,y' prefer 'plughw:x,y'.
        try_device = None
        if dev.startswith('hw:'):
            try_device = f'plughw:{dev[3:]}'
        else:
            try_device = dev

        # Probe try_device; if unavailable, fall back to 'default'
        if not check_alsa_device_available(try_device):
            print(f">>> Output device {try_device} not available; falling back to 'default' for this play attempt")
            try_device = 'default'

        if try_device == 'default':
            cmd = ['aplay', wav_path]
        else:
            cmd = ['aplay', '-D', try_device, wav_path]
        # build safer: if dev like 'hw:3,0' use '-D plughw:3,0'
        if dev.startswith('hw:'):
            cmd = ['aplay', '-D', f'plughw:{dev[3:]}', wav_path]
        else:
            cmd = ['aplay', '-D', dev, wav_path]
        print(f">>> launching: {' '.join(cmd)}")
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            procs.append((p, cmd))
        except Exception as e:
            print(f"!!! Lỗi khi khởi chạy aplay cho {dev}: {e}")

    # wait for all to finish
    for p, cmd in procs:
        try:
            out, err = p.communicate(timeout=10)
            rc = p.returncode
            if rc != 0:
                print(f">>> aplay for {' '.join(cmd)} returned {rc}, stderr={err.strip()}")
            else:
                print(f">>> aplay for {' '.join(cmd)} finished OK")
        except Exception as e:
            print(f"!!! Error waiting for aplay process for {' '.join(cmd)}: {e}")


def convert_wav_to_mp3(wav_path, mp3_path):
    """Convert WAV to MP3 using ffmpeg if available. Returns (ok, stderr_message)."""
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        return False, 'ffmpeg not installed'
    cmd = [ffmpeg, '-y', '-i', wav_path, '-codec:a', 'libmp3lame', '-qscale:a', '2', mp3_path]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode == 0:
            return True, p.stderr
        else:
            return False, p.stderr
    except Exception as e:
        return False, str(e)


def ensure_wav_compatible(wav_path, target_samplerate=16000):
    """Ensure WAV is mono 16kHz. If ffmpeg is available, convert to a temp file and
    return that path. Otherwise return the original path.
    The caller should remove the returned temp file if it's different from the input.
    """
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        return wav_path, False

    tmp = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
    out_path = tmp.name
    tmp.close()
    cmd = [ffmpeg, '-y', '-i', wav_path, '-ar', str(target_samplerate), '-ac', '1', out_path]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode == 0:
            return out_path, True
        else:
            try:
                os.remove(out_path)
            except Exception:
                pass
            return wav_path, False
    except Exception:
        try:
            os.remove(out_path)
        except Exception:
            pass
        return wav_path, False


async def _edge_synthesize_to_mp3(text, voice, out_mp3_path):
    """Use edge_tts to synthesize text to an mp3 file (async)."""
    communicator = edge_tts.Communicate(text, voice)
    # Communicate.save exists in common edge_tts usage; fall back to stream if needed.
    try:
        await communicator.save(out_mp3_path)
        return True
    except Exception:
        # fallback: stream chunks to file
        try:
            with open(out_mp3_path, 'wb') as f:
                async for chunk in communicator.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
            return True
        except Exception:
            return False


def synthesize_with_edge_tts(text, mp3_out_path, country_key=None):
    """Synthesize text to mp3 using Edge TTS if available. Returns True on success."""
    if not HAS_EDGE_TTS:
        return False

    voice = EDGE_VOICE_MAP.get(country_key) if country_key else None
    if not voice:
        # pick a default based on first two letters of locale fallback
        voice = 'en-GB-MiaNeural'

    try:
        asyncio.run(_edge_synthesize_to_mp3(text, voice, mp3_out_path))
        return os.path.exists(mp3_out_path)
    except Exception as e:
        print(f"!!! Edge TTS failed: {e}")
        return False


def play_mp3_to_devices(mp3_path, alsa_devices=None):
    """Play MP3 to multiple ALSA devices. Tries ffmpeg->aplay streaming, then mpg123, then paplay.
    Prints debug and returns True if any playback succeeded.
    """
    devices = []
    env = os.environ.get('AUDIO_DEVICE')
    if alsa_devices:
        devices = alsa_devices
    elif env:
        devices = [d.strip() for d in env.split(',') if d.strip()]
    else:
        detected = get_usb_audio_devices()
        devices = detected.get('outputs', [])

    print(f">>> play_mp3_to_devices: devices={devices}")
    if not devices:
        # fallback: try paplay (Pulse) or aplay on file
        paplay = shutil.which('paplay')
        if paplay:
            try:
                p = subprocess.run([paplay, mp3_path], capture_output=True, text=True)
                print(f">>> paplay rc={p.returncode}, stderr={p.stderr.strip()}")
                return p.returncode == 0
            except Exception as e:
                print(f"!!! paplay error: {e}")
        # fallback to aplay on converted wav (not ideal)
        return play_wav_to_devices(mp3_path.replace('.mp3', '.wav'), None)

    procs = []
    for dev in devices:
        # Try ffmpeg -> aplay streaming to device
        # Determine effective device (prefer plughw for hw: devices)
        if dev.startswith('hw:'):
            effective_dev = f'plughw:{dev[3:]}'
        else:
            effective_dev = dev

        if not check_alsa_device_available(effective_dev):
            print(f">>> Output device {effective_dev} not available for mp3; falling back to 'default'")
            effective_dev = 'default'

        ffmpeg = shutil.which('ffmpeg')
        aplay = shutil.which('aplay')
        if ffmpeg and aplay:
            if dev.startswith('hw:'):
                target = f'plughw:{dev[3:]}'
            else:
                target = dev
            ff_cmd = [ffmpeg, '-v', 'error', '-i', mp3_path, '-f', 'wav', '-']
            ap_cmd = [aplay, '-D', target]
            print(f">>> launching pipeline: {' '.join(ff_cmd)} | {' '.join(ap_cmd)}")
            try:
                p_ff = subprocess.Popen(ff_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                p_ap = subprocess.Popen(ap_cmd, stdin=p_ff.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                p_ff.stdout.close()
                procs.append((p_ap, p_ff, 'ffmpeg->aplay', dev))
                continue
            except Exception as e:
                print(f"!!! pipeline launch failed for {dev}: {e}")

        # Fallback: mpg123 if available
        mpg123 = shutil.which('mpg123')
        if mpg123:
            if dev.startswith('hw:'):
                device = f'plughw:{dev[3:]}'
            else:
                device = dev
            cmd = [mpg123, '-a', device, mp3_path]
            print(f">>> launching: {' '.join(cmd)}")
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                procs.append((p, None, 'mpg123', dev))
                continue
            except Exception as e:
                print(f"!!! mpg123 launch failed for {dev}: {e}")

        # Last fallback: paplay (uses Pulse/PipeWire)
        paplay = shutil.which('paplay')
        if paplay:
            cmd = [paplay, mp3_path]
            print(f">>> launching: {' '.join(cmd)}")
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                procs.append((p, None, 'paplay', dev))
                continue
            except Exception as e:
                print(f"!!! paplay launch failed for {dev}: {e}")

        print(f"!!! No playback method available for device {dev}")

    # wait for procs
    any_ok = False
    for item in procs:
        p = item[0]
        child = item[1]
        method = item[2]
        dev = item[3]
        try:
            out, err = p.communicate(timeout=15)
            rc = p.returncode
            if rc == 0:
                print(f">>> {method} playback to {dev} finished OK")
                any_ok = True
            else:
                print(f">>> {method} playback to {dev} failed rc={rc}, stderr={err.strip()}")
        except Exception as e:
            print(f"!!! Error waiting for {method} on {dev}: {e}")
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
            except Exception:
                pass
    return any_ok


def synthesize_with_espeak(text, wav_out_path, lang_code=None):
    """Synthesize text to WAV using espeak (offline). lang_code is optional.
    Returns True on success, False otherwise."""
    # Determine desired voice prefix from lang_code (e.g., 'ja' from 'ja-JP')
    desired_voice = None
    if lang_code:
        desired_voice = lang_code.split('-')[0]

    espeak = shutil.which('espeak')
    if not espeak:
        print('espeak not found; please install espeak for offline TTS or provide another TTS engine.')
        return False

    # Try to detect available voices once by calling `espeak --voices`.
    available = set()
    try:
        out = subprocess.check_output([espeak, '--voices'], stderr=subprocess.STDOUT, text=True)
        # espeak --voices output typically contains a column with language code or name
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 4:
                # the language code/name is often in the 2nd or 4th column; be permissive
                for token in parts:
                    # accept tokens like 'en', 'en-us', 'ja'
                    if len(token) >= 2 and token.isalpha():
                        available.add(token.lower())
            else:
                for token in parts:
                    if len(token) >= 2 and token.isalpha():
                        available.add(token.lower())
    except Exception:
        # If listing voices fails, we'll still try to call espeak directly below
        available = set()

    # Decide which voice flag to use. Prefer exact match, then prefix match.
    voice_flag = None
    if desired_voice:
        if desired_voice.lower() in available:
            voice_flag = desired_voice.lower()
        else:
            # look for a voice that starts with desired_voice (e.g., 'en' matches 'en-us')
            for v in available:
                if v.startswith(desired_voice.lower()):
                    voice_flag = v
                    break

    # Build espeak command. If voice_flag not found, call espeak without -v to use default voice.
    base_cmd = [espeak, '-w', wav_out_path]
    if voice_flag:
        cmd = [espeak, '-v', voice_flag, '-w', wav_out_path]
    else:
        cmd = base_cmd

    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        p.communicate(input=text.encode('utf-8'))
        rc = p.returncode
        if rc == 0:
            return True
        # If voice-specific call failed and we had provided a voice, retry without -v
        if rc != 0 and voice_flag:
            try:
                p2 = subprocess.Popen(base_cmd, stdin=subprocess.PIPE)
                p2.communicate(input=text.encode('utf-8'))
                return p2.returncode == 0
            except Exception:
                return False
        return False
    except Exception as e:
        print(f"Error synthesizing with espeak: {e}")
        return False


def disable_pulseaudio():
    """Try multiple ways to stop PulseAudio so ALSA devices can be used directly.
    This function attempts user/systemctl commands, pactl, pulseaudio --kill, and pkill.
    It tolerates missing commands and continues. Returns True if it detected and tried to stop PA.
    Note: stopping system services may require appropriate permissions; using --user is preferred.
    """
    tried = False
    # 1) pulseaudio --kill
    try:
        subprocess.run(['pulseaudio', '--kill'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    # 2) pactl exit (if pactl available)
    try:
        subprocess.run(['pactl', 'exit'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    # 3) try systemctl --user stop pulseaudio
    try:
        subprocess.run(['systemctl', '--user', 'stop', 'pulseaudio.service'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    # 4) try systemctl stop pulseaudio (system)
    try:
        subprocess.run(['sudo', 'systemctl', 'stop', 'pulseaudio.service'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    # 5) fallback pkill
    try:
        subprocess.run(['pkill', '-9', 'pulseaudio'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    # small wait to let processes terminate
    if tried:
        time.sleep(0.2)
    return tried


def disable_pipewire():
    """Try multiple ways to stop PipeWire and pipewire-pulse so ALSA devices can be used.
    Attempts: systemctl --user stop pipewire, systemctl --user stop pipewire-pulse,
    sudo systemctl stop ..., pw-cli, and pkill. Returns True if any attempt was made.
    """
    tried = False
    # 1) pw-cli info (no-op) and pw-cli exit if available
    try:
        subprocess.run(['pw-cli', 'exit'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    # 2) systemctl --user stop pipewire and pipewire-pulse
    try:
        subprocess.run(['systemctl', '--user', 'stop', 'pipewire.service'], check=False)
        subprocess.run(['systemctl', '--user', 'stop', 'pipewire-pulse.service'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    # 3) sudo systemctl stop (system)
    try:
        subprocess.run(['sudo', 'systemctl', 'stop', 'pipewire.service'], check=False)
        subprocess.run(['sudo', 'systemctl', 'stop', 'pipewire-pulse.service'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    # 4) pkill fallback
    try:
        subprocess.run(['pkill', '-9', 'pipewire'], check=False)
        subprocess.run(['pkill', '-9', 'pipewire-pulse'], check=False)
        tried = True
    except FileNotFoundError:
        pass
    except Exception:
        pass

    if tried:
        time.sleep(0.2)
    return tried


# ===================================================================
# CÁC ĐIỂM TRUY CẬP (API ENDPOINTS) CỦA SERVER
# ===================================================================

@app.route('/start', methods=['POST'])
def handle_start():
    """Endpoint để bắt đầu quá trình ghi âm."""
    if recorder["is_recording"]:
        return jsonify({"status": "error", "message": "Đang trong quá trình ghi âm."}), 400
    
    # Chạy ghi âm trong một luồng riêng để không chặn server
    threading.Thread(target=start_recording_thread).start()
    return jsonify({"status": "ok", "message": "Đã bắt đầu ghi âm."})


@app.route('/audio_devices', methods=['GET'])
def handle_audio_devices():
    """Return detected USB ALSA input/output devices so UI can show choices.
    Response JSON: { inputs: [...], outputs: [...] }
    """
    try:
        devs = get_usb_audio_devices()
        return jsonify({"status": "ok", "devices": devs})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/set_audio', methods=['POST'])
def handle_set_audio():
    """Persist chosen audio device(s) for playback/record.
    Expected JSON body: { "audio_device": "hw:3,0" , "audio_input": "hw:4,0" }
    This sets environment variables in-process and writes a small config file
    so the choice survives server restarts.
    """
    try:
        data = request.get_json(force=True)
    except Exception:
        return jsonify({"status": "error", "message": "Invalid JSON"}), 400

    audio_device = data.get('audio_device') or data.get('audio_devices')
    audio_input = data.get('audio_input')

    cfg = {}
    if audio_device:
        # accept either a single string or a list
        if isinstance(audio_device, list):
            cfg['audio_device'] = ','.join(audio_device)
        else:
            cfg['audio_device'] = str(audio_device)
        os.environ['AUDIO_DEVICE'] = cfg['audio_device']
    if audio_input:
        cfg['audio_input'] = str(audio_input)
        os.environ['AUDIO_INPUT'] = cfg['audio_input']

    # persist to a small json file
    try:
        with open('audio_config.json', 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False)
    except Exception as e:
        print(f"!!! Warning: could not persist audio_config.json: {e}")

    return jsonify({"status": "ok", "config": cfg})


@app.route('/play_test', methods=['POST'])
def handle_play_test():
    """Trigger a test playback from a file path on the Pi to the configured devices.
    JSON body: { "path": "/path/to/file.mp3" }
    Returns success/failure and debug messages.
    """
    try:
        data = request.get_json(force=True)
    except Exception:
        return jsonify({"status": "error", "message": "Invalid JSON"}), 400

    path = data.get('path')
    if not path or not os.path.exists(path):
        return jsonify({"status": "error", "message": "path missing or not found"}), 400

    # load persisted config if present
    cfg = {}
    try:
        if os.path.exists('audio_config.json'):
            with open('audio_config.json', 'r', encoding='utf-8') as f:
                cfg = json.load(f)
    except Exception:
        cfg = {}

    devices = None
    if cfg.get('audio_device'):
        devices = [d.strip() for d in cfg['audio_device'].split(',') if d.strip()]

    # choose play routine based on file extension
    ext = os.path.splitext(path)[1].lower()
    ok = False
    msg = ''
    try:
        if ext in ('.mp3',):
            ok = play_mp3_to_devices(path, alsa_devices=devices)
            msg = 'mp3 path used'
        else:
            # wav or others -> try wav playback
            ok = play_wav_to_devices(path, alsa_devices=devices)
            msg = 'wav/other path used'
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

    return jsonify({"status": "ok" if ok else "error", "played": ok, "note": msg})

@app.route('/process', methods=['POST'])
def handle_process():
    """Endpoint để dừng ghi âm, xử lý và dịch thuật."""
    if not recorder["is_recording"]:
        return jsonify({"status": "error", "message": "Không có quá trình ghi âm nào đang chạy."}), 400

    # Lấy ngôn ngữ từ tham số của request
    agent_lang = request.args.get('agent')
    customer_lang = request.args.get('customer')
    if not all([agent_lang, customer_lang]):
        return jsonify({"status": "error", "message": "Thiếu thông tin ngôn ngữ agent hoặc customer."}), 400

    # Dừng ghi âm và lấy đường dẫn file wav
    wav_path = stop_and_save_audio()
    if not wav_path:
        return jsonify({"status": "error", "message": "Không ghi được âm thanh hoặc âm thanh rỗng."}), 500

    converted_path = None
    try:
        # Cấu hình ngôn ngữ cho việc nhận dạng
        agent_config = {'name': agent_lang, 'code': RECOGNITION_CODES.get(agent_lang)}
        customer_config = {'name': customer_lang, 'code': RECOGNITION_CODES.get(customer_lang)}

        # Ensure WAV is compatible (16k mono) for better recognition reliability
        converted_path, converted = ensure_wav_compatible(wav_path, target_samplerate=SAMPLERATE)
        use_path = converted_path if converted else wav_path
        if converted:
            print(f">>> Converted/Resampled audio for recognition: {use_path}")

        # Gọi module nhận dạng giọng nói (use converted/resampled file when available)
        detection_result = SPREC.recognize_and_detect_role(use_path, agent_config, customer_config)
    finally:
        # Luôn xóa file tạm sau khi xử lý xong để dọn dẹp
        try:
            if os.path.exists(wav_path):
                os.remove(wav_path)
        except Exception:
            pass
        try:
            if converted_path and os.path.exists(converted_path) and converted_path != wav_path:
                os.remove(converted_path)
        except Exception:
            pass
    
    # Xử lý trường hợp nhận dạng lỗi
    if 'error' in detection_result:
        error_message = detection_result['error']
        print(f"!!! Lỗi từ SPREC: {error_message}")
        error_result = {"source_text": "Lỗi nhận dạng", "translated_text": error_message}
        with open("/tmp/result.json", "w", encoding="utf-8") as f:
            json.dump(error_result, f, ensure_ascii=False)
        return jsonify({"status": "error", "message": error_message}), 500

    # Trích xuất kết quả nhận dạng
    source_text = detection_result['text']
    detected_role = detection_result['role'] # 'staff' (agent) hoặc 'customer'

    # Logic mới để xác định ngôn ngữ nguồn và đích một cách chính xác
    if detected_role == 'staff':
        source_lang_name = agent_lang
        target_lang_name = customer_lang
    elif detected_role == 'customer':
        source_lang_name = customer_lang
        target_lang_name = agent_lang
    else: # Trường hợp không xác định được vai trò
        source_lang_name = detection_result['lang_name']
        # Mặc định dịch từ agent -> customer nếu không rõ vai trò
        target_lang_name = customer_lang if source_lang_name == agent_lang else agent_lang
    
    # === GỌI DỊCH VỤ DỊCH THUẬT ĐÃ NÂNG CẤP ===
    print(f">>> Translating text. source='{source_lang_name}', target='{target_lang_name}', text='{source_text[:120]}')")
    translated_text = translator_service.translate_text(source_text, source_lang_name, target_lang_name)
    print(f">>> Translation result (first 200 chars): {translated_text[:200] if translated_text else '<None>'}")
    
    # Ghi log và kết quả ra file
    log_to_file(source_text, translated_text)
    
    result_data = {"source_text": source_text, "translated_text": translated_text}
    try:
        with open("/tmp/result.json", "w", encoding="utf-8") as f:
            json.dump(result_data, f, ensure_ascii=False)
        print(">>> Đã ghi kết quả vào /tmp/result.json")
    except Exception as e:
        print(f"!!! Lỗi khi ghi file kết quả: {e}")
    
    # --- Phát âm bản dịch tự động ra tai nghe USB (không chặn) ---
    def _playback_thread():
        try:
            # prefer Edge TTS when available (produce mp3), otherwise fall back to espeak -> mp3
            tmp_wav = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
            tmp_wav_path = tmp_wav.name
            tmp_wav.close()
            tmp_mp3_path = tmp_wav_path.replace('.wav', '.mp3')

            lang_code = RECOGNITION_CODES.get(target_lang_name)
            print(f">>> Attempt Edge TTS (preferred) for {target_lang_name} -> mp3 {tmp_mp3_path} (lang_hint={lang_code})")

            edge_ok = False
            if HAS_EDGE_TTS:
                try:
                    edge_ok = synthesize_with_edge_tts(translated_text, tmp_mp3_path, country_key=target_lang_name)
                    print(f">>> synthesize_with_edge_tts returned: {edge_ok}")
                    if edge_ok and (not os.path.exists(tmp_mp3_path) or os.path.getsize(tmp_mp3_path) < 1024):
                        print("!!! Edge TTS output too small or missing — fallback triggered.")
                        edge_ok = False
                except Exception as e:
                    print(f"!!! Edge TTS exception: {e}")

            #--------------------------------------------------------------------
            # --- Playback phase ---
            # if edge_ok:
            #     print(f">>> Playing Edge TTS MP3 {tmp_mp3_path}")
            #     played = play_mp3_to_devices(tmp_mp3_path, alsa_devices=devices if devices else None)
            #     try:
            #         os.remove(tmp_mp3_path)
            #     except Exception:
            #         pass
            #     if not played:
            #         print(f">>> Edge MP3 playback failed — fallback to espeak triggered.")
            #         edge_ok = False  # cho phép fallback
            # else:
            #     print(">>> Edge TTS failed or skipped — using espeak fallback.")

            # # --- Fallback phase (espeak) ---
            # if not edge_ok:
            #     print(f">>> Falling back to espeak for TTS to WAV: {tmp_wav_path} (lang_hint={lang_code})")
            #     ok = synthesize_with_espeak(translated_text, tmp_wav_path, lang_code)
            #     print(f">>> synthesize_with_espeak returned: {ok}")
            #     if ok and os.path.exists(tmp_wav_path):
            #         print(f">>> Starting playback for {tmp_wav_path} on {len(devices) or 1} device(s)")
            #         play_wav_to_devices(tmp_wav_path, alsa_devices=devices if devices else None)
            #     else:
            #         print(f">>> espeak fallback failed or no audio produced.")
            #--------------------------------------------------------------------

            # determine playback devices
            env = os.environ.get('AUDIO_DEVICE')
            if env:
                devices = [d.strip() for d in env.split(',') if d.strip()]
                print(f">>> AUDIO_DEVICE env override: {devices}")
            else:
                detected = get_usb_audio_devices()
                devices = detected.get('outputs', [])
                print(f">>> Detected USB output devices: {devices}")

            # --- Edge TTS synthesize phase already attempted above and edge_ok set ---
            # Validate Edge MP3 output and try playback; if it fails or file is invalid
            # automatically fallback to espeak.
            if edge_ok:
                # double-check file exists and isn't tiny
                if not os.path.exists(tmp_mp3_path) or os.path.getsize(tmp_mp3_path) < 1024:
                    print("!!! Edge TTS output missing or too small — fallback triggered.")
                    edge_ok = False

            if edge_ok:
                print(f">>> Playing Edge TTS MP3 {tmp_mp3_path}")
                played = False
                try:
                    played = play_mp3_to_devices(tmp_mp3_path, alsa_devices=devices if devices else None)
                except Exception as e:
                    print(f"!!! Error during Edge MP3 playback: {e}")
                    played = False
                finally:
                    try:
                        if os.path.exists(tmp_mp3_path):
                            os.remove(tmp_mp3_path)
                    except Exception:
                        pass

                if not played:
                    print(f">>> Edge MP3 playback failed — fallback to espeak triggered.")
                    edge_ok = False
            else:
                print(">>> Edge TTS failed or skipped — using espeak fallback.")

            # --- Fallback phase (espeak) if Edge TTS missing or playback failed ---
            if not edge_ok:
                print(f">>> Falling back to espeak for TTS to WAV: {tmp_wav_path} (lang_hint={lang_code})")
                try:
                    ok = synthesize_with_espeak(translated_text, tmp_wav_path, lang_code)
                except Exception as e:
                    print(f"!!! espeak synthesis exception: {e}")
                    ok = False

                print(f">>> synthesize_with_espeak returned: {ok}")
                if ok and os.path.exists(tmp_wav_path):
                    print(f">>> Starting playback for {tmp_wav_path} on {len(devices) or 1} device(s)")
                    # Prefer to convert to mp3 for more playback compatibility when possible
                    try:
                        mp3_tmp = tmp_wav_path.replace('.wav', '.mp3')
                        conv_ok, conv_msg = convert_wav_to_mp3(tmp_wav_path, mp3_tmp)
                        if conv_ok and os.path.exists(mp3_tmp):
                            print(f">>> Converted WAV to MP3: {mp3_tmp} (ffmpeg stderr: {conv_msg})")
                            played = play_mp3_to_devices(mp3_tmp, alsa_devices=devices if devices else None)
                            try:
                                os.remove(mp3_tmp)
                            except Exception:
                                pass
                            if not played:
                                print(f">>> MP3 playback failed, falling back to WAV aplay method for {tmp_wav_path}")
                                play_wav_to_devices(tmp_wav_path, alsa_devices=devices if devices else None)
                        else:
                            print(f">>> WAV->MP3 conversion failed or ffmpeg missing: {conv_msg if 'conv_msg' in locals() else 'no ffmpeg'}")
                            print(f">>> Falling back to WAV playback via aplay for {tmp_wav_path}")
                            play_wav_to_devices(tmp_wav_path, alsa_devices=devices if devices else None)
                    except Exception as e:
                        print(f"!!! Error during espeak playback/fallback: {e}")
                        try:
                            play_wav_to_devices(tmp_wav_path, alsa_devices=devices if devices else None)
                        except Exception as e2:
                            print(f"!!! Secondary playback error: {e2}")
                else:
                    print(f">>> espeak fallback failed or no audio produced.")
                print(f">>> Playback finished for TTS")
        except Exception as e:
            print(f"!!! Lỗi trong luồng phát âm: {e}")
        finally:
            try:
                if 'tmp_path' in locals() and os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass

    threading.Thread(target=_playback_thread, daemon=True).start()
    
    # Trả về kết quả JSON hoàn chỉnh cho client
    return jsonify({
        "status": "ok",
        "source_text": source_text,
        "translated_text": translated_text,
        "detected_role": detected_role,
        "source_lang": source_lang_name,
        "target_lang": target_lang_name
    })

# ===================================================================
# KHỞI CHẠY SERVER
# ===================================================================
if __name__ == '__main__':
    # Khởi tạo tất cả các translator (Gemini và mBART) cùng lúc khi server bắt đầu
    print("--- KHỞI ĐỘNG SERVER DỊCH THUẬT ---")
    # NOTE: previous versions attempted to stop PipeWire/PulseAudio automatically
    # which caused noisy warnings and permission errors. Stopping system services
    # may require elevated permissions and can break user audio. We no longer
    # attempt to stop them automatically; if you want ALSA devices opened
    # directly, please stop PipeWire/PulseAudio manually on your system.
    print('>>> To prefer direct ALSA access stop PipeWire/PulseAudio manually if needed (no automatic stop attempted).')

    translator_service.initialize_translators()
    print(f"--- SERVER SẴN SÀNG TẠI http://0.0.0.0:9999 ---")
    app.run(host='0.0.0.0', port=9999)