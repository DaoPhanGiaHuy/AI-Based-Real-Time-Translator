# SPREC.py (Speech Recognition) - PHIÊN BẢN NÂNG CẤP
import os
import wave
import numpy as np
import speech_recognition as sr
from langdetect import detect, LangDetectException


def recognize_and_detect_role(wav_path, staff_lang_config, guest_lang_config):
    """
    Nhận diện giọng nói bằng cách thử cả hai ngôn ngữ, sau đó dùng bộ phát hiện
    ngôn ngữ để quyết định kết quả nào chính xác hơn.

    Args:
        wav_path (str): Đường dẫn tới file .wav.
        staff_lang_config (dict): {'name': 'Tên ngôn ngữ Staff', 'code': 'mã nhận diện'}
        guest_lang_config (dict): {'name': 'Tên ngôn ngữ Guest', 'code': 'mã nhận diện'}

    Returns:
        dict: Kết quả chứa 'role', 'lang_name', 'text' hoặc 'error'.
    """
    # Diagnostic: file stats (size, duration, channels, samplerate, RMS)
    try:
        fsize = os.path.getsize(wav_path)
    except Exception:
        fsize = None

    try:
        with wave.open(wav_path, 'rb') as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            duration = nframes / float(framerate) if framerate else 0.0
            wf.rewind()
            raw = wf.readframes(nframes)
            if sampwidth == 2:
                dtype = np.int16
            elif sampwidth == 4:
                dtype = np.int32
            else:
                dtype = np.int16
            try:
                audio_data = np.frombuffer(raw, dtype=dtype)
                if nchannels > 1:
                    audio_mono = audio_data.reshape(-1, nchannels).mean(axis=1)
                else:
                    audio_mono = audio_data
                rms = float(np.sqrt(np.mean(audio_mono.astype(np.float64) ** 2)))
            except Exception:
                rms = None
    except Exception as e:
        nchannels = sampwidth = framerate = nframes = duration = None
        rms = None

    print(f">>> SPREC diagnostics: path={wav_path} size={fsize} bytes duration={duration}s channels={nchannels} rate={framerate} sampwidth={sampwidth} RMS={rms}")

    r = sr.Recognizer()
    staff_text = None
    customer_text = None

    with sr.AudioFile(wav_path) as source:
        audio = r.record(source)

    # --- Giai đoạn 1: Cố gắng nhận diện ở CẢ HAI ngôn ngữ ---

    # Thử nhận diện ngôn ngữ của Staff
    try:
        staff_text = r.recognize_google(audio, language=staff_lang_config['code'])
        print(f">>> SPREC Staff ({staff_lang_config['code']}): OK - '{staff_text[:100]}'")
    except sr.UnknownValueError:
        print(f">>> SPREC Staff ({staff_lang_config['code']}): UnknownValue - Could not understand audio")
    except sr.RequestError as e:
        print(f">>> SPREC Staff ({staff_lang_config['code']}): RequestError - {e}")
    except Exception as e:
        print(f">>> SPREC Staff ({staff_lang_config['code']}): Unexpected error - {type(e).__name__}: {e}")

    # Thử nhận diện ngôn ngữ của Customer
    try:
        customer_text = r.recognize_google(audio, language=guest_lang_config['code'])
        print(f">>> SPREC Customer ({guest_lang_config['code']}): OK - '{customer_text[:100]}'")
    except sr.UnknownValueError:
        print(f">>> SPREC Customer ({guest_lang_config['code']}): UnknownValue - Could not understand audio")
    except sr.RequestError as e:
        print(f">>> SPREC Customer ({guest_lang_config['code']}): RequestError - {e}")
    except Exception as e:
        print(f">>> SPREC Customer ({guest_lang_config['code']}): Unexpected error - {type(e).__name__}: {e}")

    # --- Giai đoạn 2: Phân tích kết quả và ra quyết định ---

    # Trường hợp không nhận diện được gì cả
    if not staff_text and not customer_text:
        return {'error': "Không thể nhận diện giọng nói ở cả hai ngôn ngữ đã chọn."}

    # Trường hợp chỉ nhận diện được giọng của Staff
    if staff_text and not customer_text:
        return {'role': 'staff', 'lang_name': staff_lang_config['name'], 'text': staff_text}

    # Trường hợp chỉ nhận diện được giọng của Customer
    if customer_text and not staff_text:
        return {'role': 'customer', 'lang_name': guest_lang_config['name'], 'text': customer_text}

    # --- Trường hợp phức tạp: Cả hai đều nhận diện được một văn bản nào đó ---
    # Bây giờ chúng ta cần một "trọng tài" để quyết định cái nào đúng.
    if staff_text and customer_text:
        try:
            # Lấy mã ngôn ngữ 2 ký tự (ví dụ: 'vi' từ 'vi-VN')
            staff_lang_code_short = staff_lang_config['code'][:2]
            guest_lang_code_short = guest_lang_config['code'][:2]

            # Dùng langdetect để phát hiện ngôn ngữ của từng đoạn văn bản
            detected_lang_for_staff_text = detect(staff_text)
            detected_lang_for_guest_text = detect(customer_text)

            # Ưu tiên kết quả nào có ngôn ngữ khớp với ngôn ngữ gốc
            if detected_lang_for_staff_text == staff_lang_code_short:
                # Văn bản nhận dạng là tiếng Staff, và bộ phát hiện cũng nói vậy -> Đây là kết quả đúng
                return {'role': 'staff', 'lang_name': staff_lang_config['name'], 'text': staff_text}
            
            elif detected_lang_for_guest_text == guest_lang_code_short:
                # Văn bản nhận dạng là tiếng Customer, và bộ phát hiện cũng nói vậy -> Đây là kết quả đúng
                return {'role': 'customer', 'lang_name': guest_lang_config['name'], 'text': customer_text}
            
            else:
                # Cả hai đều không khớp, trả về lỗi
                return {'error': "Phát hiện không rõ ràng, không thể xác định ngôn ngữ."}

        except LangDetectException:
            # Lỗi từ thư viện langdetect (thường do văn bản quá ngắn)
            return {'error': "Văn bản quá ngắn để xác định ngôn ngữ."}

    # Fallback an toàn
    return {'error': "Lỗi không xác định trong quá trình nhận diện."}