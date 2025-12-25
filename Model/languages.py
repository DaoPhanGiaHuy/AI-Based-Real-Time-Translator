# languages.py

# ===================================================================
# ĐỊNH NGHĨA MÃ NGÔN NGỮ CHO MÔ HÌNH DỊCH MBART
# Key: Tên quốc gia (hiển thị trên giao diện)
# Value: Mã ngôn ngữ theo chuẩn của mBART-50
# ===================================================================
MBART_LANG_CODES = {
    "China": "zh_CN",
    "England": "en_XX",
    "France": "fr_XX",
    "Germany": "de_DE",
    "Indonesia": "id_ID",
    "Japan": "ja_XX",
    "Korea": "ko_KR",
    "Russia": "ru_RU",
    "Thailand": "th_TH",
    "Vietnam": "vi_VN",
}

# ===================================================================
# ĐỊNH NGHĨA MÃ NGÔN NGỮ CHO GOOGLE SPEECH RECOGNITION API
# Key: Tên quốc gia (phải giống hệt key ở trên)
# Value: Mã ngôn ngữ theo chuẩn IETF (vi-VN, en-US,...)
# ===================================================================
RECOGNITION_CODES = {
    "China": "zh-CN",
    "England": "en-US",
    "France": "fr-FR",
    "Germany": "de-DE",
    "Indonesia": "id-ID",
    "Japan": "ja-JP",
    "Korea": "ko-KR",
    "Russia": "ru-RU",
    "Thailand": "th-TH",
    "Vietnam": "vi-VN",
}