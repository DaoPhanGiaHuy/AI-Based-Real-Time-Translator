import subprocess
import os

WAV_FILE = "/home/pi/Desktop/Model/my_song.wav"
#WAV_FILE = "/home/pi/Desktop/Model/christmas-loop.wav"

if not os.path.exists(WAV_FILE):
    print(f"Lỗi: Không tìm thấy file âm thanh tại '{WAV_FILE}'")
else:
    try:
        print(f"Đang phát file: {WAV_FILE} bằng aplay...")
        
        # Lệnh này chạy aplay và chờ cho đến khi nó phát xong
        subprocess.run(['aplay', WAV_FILE], check=True)
        
        print("Phát xong.")
    except Exception as e:
        print(f"Đã xảy ra lỗi: {e}")