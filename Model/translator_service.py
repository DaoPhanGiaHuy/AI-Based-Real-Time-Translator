import os
import google.generativeai as genai
from optimum.onnxruntime import ORTModelForSeq2SeqLM
import onnxruntime as ort
import logging
# Khuyến nghị: Thay thế bằng dòng này
#from optimum.onnxruntime.modeling_seq2seq import ORTModelForSeq2SeqLM
from transformers import AutoTokenizer
from languages import MBART_LANG_CODES
# Mapping từ key UI (tên quốc gia) -> tên ngôn ngữ bằng tiếng Anh
# dùng khi tạo prompt cho Gemini (ví dụ: 'Japan' -> 'Japanese')
COUNTRY_TO_LANGUAGE = {
    "China": "Chinese",
    "England": "English",
    "France": "French",
    "Germany": "German",
    "Indonesia": "Indonesian",
    "Japan": "Japanese",
    "Korea": "Korean",
    "Russia": "Russian",
    "Thailand": "Thai",
    "Vietnam": "Vietnamese",
}

# Mapping country key -> short locale code used in prompts (lowercase, 2-letter where applicable)
COUNTRY_TO_LOCALE = {
    "China": "zh",
    "England": "en",
    "France": "fr",
    "Germany": "de",
    "Indonesia": "id",
    "Japan": "ja",
    "Korea": "ko",
    "Russia": "ru",
    "Thailand": "th",
    "Vietnam": "vi",
}

# ===================================================================
# CẤU HÌNH VÀ BIẾN TOÀN CỤC
# ===================================================================
MODEL_PATH = "/home/pi/Desktop/build/Model/onnx_models_quantized/mbart-large-50-many-to-many-mmt"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "YOUR_GEMINI_API_KEY") 

# DANH SÁCH CÁC NGÔN NGỮ ƯU TIÊN SỬ DỤNG GEMINI
GEMINI_PRIORITY_LANGUAGES = {
    "China", "England", "France", "Germany", 
    "Indonesia", "Japan", "Korea", "Russia", 
    "Thailand", "Vietnam"
}

# Các đối tượng toàn cục
mbart_translator = {
    "model": None,
    "tokenizer": None
}
gemini_model = None

# ===================================================================
# KHỞI TẠO VÀ TẢI MODEL
# ===================================================================
def initialize_translators():
    """Tải model mBART và khởi tạo Gemini client."""
    # 1. Tải mBART (dùng làm phương án dự phòng)
    print(">>> Đang tải model mBART. Vui lòng chờ...")
    try:
        if not os.path.exists(MODEL_PATH):
            raise FileNotFoundError(f"Không tìm thấy model tại: {MODEL_PATH}")
        mbart_translator["tokenizer"] = AutoTokenizer.from_pretrained(MODEL_PATH)
        # Giảm mức log của các thư viện để tránh cảnh báo thừa
        try:
            logging.getLogger('optimum').setLevel(logging.ERROR)
        except Exception:
            pass
        try:
            logging.getLogger('onnxruntime').setLevel(logging.ERROR)
        except Exception:
            pass

        # Nếu thư mục chứa các file ONNX có tên không chuẩn (ví dụ *_quantized.onnx),
        # tạo symlink với tên file chuẩn mà `optimum` mong đợi để tránh các cảnh báo.
        try:
            expected_map = {
                'encoder_model.onnx': 'encoder_model_quantized.onnx',
                'decoder_model.onnx': 'decoder_model_quantized.onnx',
                'decoder_with_past_model.onnx': 'decoder_with_past_model_quantized.onnx',
                # decoder_model_merged.onnx can map to decoder_model_quantized.onnx as fallback
                'decoder_model_merged.onnx': 'decoder_model_quantized.onnx',
            }
            for std_name, src_name in expected_map.items():
                std_path = os.path.join(MODEL_PATH, std_name)
                src_path = os.path.join(MODEL_PATH, src_name)
                if not os.path.exists(std_path) and os.path.exists(src_path):
                    try:
                        # create a relative symlink if possible
                        os.symlink(src_name, std_path)
                        print(f">>> Created symlink: {std_name} -> {src_name}")
                    except Exception:
                        try:
                            os.symlink(src_path, std_path)
                            print(f">>> Created symlink: {std_path} -> {src_path}")
                        except Exception:
                            pass
        except Exception:
            pass

        # Chọn execution provider: nếu hệ thống có GPU (CUDA) thì ưu tiên, nếu không dùng CPU.
        try:
            available_providers = ort.get_available_providers()
        except Exception:
            available_providers = []

        if 'CUDAExecutionProvider' in available_providers:
            chosen_providers = ['CUDAExecutionProvider', 'CPUExecutionProvider']
            print('>>> ONNX Runtime: CUDAExecutionProvider available, will prefer GPU.')
        else:
            chosen_providers = ['CPUExecutionProvider']
            print('>>> ONNX Runtime: No CUDA provider found, forcing CPUExecutionProvider.')

        # Một số phiên bản của optimum/ORT wrapper chấp nhận tham số 'providers' hoặc 'provider'.
        # Thử truyền `providers=` trước, nếu lỗi thì thử `provider=` với tên đầu tiên.
        try:
            mbart_translator["model"] = ORTModelForSeq2SeqLM.from_pretrained(MODEL_PATH, providers=chosen_providers)
        except TypeError:
            try:
                mbart_translator["model"] = ORTModelForSeq2SeqLM.from_pretrained(MODEL_PATH, provider=chosen_providers[0])
            except Exception:
                # Fallback: gọi không có provider (thư viện tự phát hiện)
                mbart_translator["model"] = ORTModelForSeq2SeqLM.from_pretrained(MODEL_PATH)
        print(">>> Model mBART đã tải xong.")
    except Exception as e:
        print(f"!!! Lỗi nghiêm trọng khi tải model mBART: {e}")
        os._exit(1)

    # 2. Khởi tạo Gemini
    print(">>> Đang khởi tạo Gemini translator...")
    try:
        if GEMINI_API_KEY == "YOUR_GEMINI_API_KEY":
            print("!!! Cảnh báo: Gemini API Key chưa được cấu hình.")
            return
        
        genai.configure(api_key=GEMINI_API_KEY)
        global gemini_model
        # === THAY ĐỔI QUAN TRỌNG: SỬ DỤNG MODEL MỚI NHẤT ===
        gemini_model = genai.GenerativeModel('gemini-2.5-flash')
        print(">>> Gemini với model 'gemini-2.5-flash' đã sẵn sàng.")
    except Exception as e:
        print(f"!!! Lỗi khi khởi tạo Gemini: {e}")
        gemini_model = None

# ===================================================================
# HÀM DỊCH THUẬT VỚI GEMINI
# ===================================================================
def translate_with_gemini_prompt(text: str, src_lang: str, tgt_lang: str) -> str:
    """Tạo prompt chi tiết với ví dụ và gọi API của Gemini."""
    # Map country keys to language names when possible (e.g. 'Japan' -> 'Japanese')
    src_label = COUNTRY_TO_LANGUAGE.get(src_lang, src_lang)
    tgt_label = COUNTRY_TO_LANGUAGE.get(tgt_lang, tgt_lang)
    # short locale codes (used to strongly assert the target language)
    src_locale = COUNTRY_TO_LOCALE.get(src_lang, src_lang[:2].lower())
    tgt_locale = COUNTRY_TO_LOCALE.get(tgt_lang, tgt_lang[:2].lower())

    # === THAY ĐỔI QUAN TRỌNG: PROMPT ĐƯỢC TINH CHỈNH VỚI VÍ DỤ ===
    # Strong system-style instruction at top: force target language code and forbid English unless requested
    prompt_template = """
    # CHUYÊN GIA DỊCH THUẬT NGÀNH NHÀ HÀNG & KHÁCH SẠN

    Bạn là phiên dịch viên chuyên nghiệp với 10+ năm kinh nghiệm trong ngành hospitality & F&B, phục vụ các chuỗi khách sạn 5 sao quốc tế và nhà hàng Michelin.

    **THÔNG SỐ DỊCH THUẬT:**
    - Ngôn ngữ nguồn: {src_label} (mã: {src_locale})
    - Ngôn ngữ đích: {tgt_label} (mã: {tgt_locale})

    **CẢNH BÁO QUAN TRỌNG:** 
    Tuyệt đối CHỈ trả về văn bản bằng "{tgt_label}". KHÔNG dịch sang tiếng Anh trừ khi {tgt_locale} = 'en'.

    ---

    ## I. QUY TẮC CỐT LÕI (BẮT BUỘC)

    ### 1.1 Định dạng đầu ra
    ✓ CHỈ trả về văn bản đã dịch - không giải thích, không ghi chú, không gợi ý
    ✗ Không thêm: "Bản dịch:", "Kết quả:", "Ghi chú:", hay bất kỳ văn bản meta nào

    ### 1.2 Các yếu tố GIỮ NGUYÊN 100%
    - Tên thương hiệu: Marriott, Hilton, Accor, Shangri-La...
    - Tên riêng người/địa điểm: John Smith, Paris, Hồ Chí Minh city
    - Mã kỹ thuật: {guest_name}, {{room_number}}, %booking_id%, [price]
    - Thông tin liên hệ: email, URL, số điện thoại (+84-123-456-789)
    - HTML/Markdown: <div>, **bold**, ## headers
    - Đơn vị đo: km, kg, °C (trừ khi có chỉ thị chuyển đổi)

    ### 1.3 Cấu trúc & format
    - Giữ nguyên: dấu đầu dòng, thụt lề, ngắt đoạn, bảng biểu
    - Chữ hoa: giữ nguyên cho tiêu đề, acronym (VIP, CEO, F&B)
    - Dấu câu: điều chỉnh theo chuẩn ngôn ngữ đích

    ### 1.4 Độ chính xác nội dung
    ✓ Dịch đầy đủ 100% - không tóm tắt, không bỏ sót
    ✓ Giữ nguyên ý nghĩa - không diễn giải thêm
    ✓ Trung thực với văn bản gốc - không thêm màu mè

    ---

    ## II. CHUYÊN MÔN NGÀNH HOSPITALITY

    ### 2.1 Tên món ăn (Quy tắc vàng)

    **A. Món ăn quốc tế nổi tiếng → GIỮ NGUYÊN + Mô tả**
    ```
    ✓ Beef Wellington (thăn bò bọc bánh patê và nấm)
    ✓ Crème Brûlée (kem caramen đốt)
    ✓ Tom Yum Goong (soup Thái tôm chua cay)
    ✓ Pad Thai (mì xào Thái Lan)
    ✗ KHÔNG dịch thành: "Bít tết Wellington", "Kem cháy"
    ```

    **B. Món ăn địa phương → Tên gốc + Giải thích**
    - Phở → Phở (Vietnamese beef noodle soup) [khi dịch sang Anh/Âu]
    - Bún chả → Bún chả (grilled pork with vermicelli)
    - 北京烤鸭 → Peking Duck (vịt quay Bắc Kinh) [khi dịch sang tiếng Việt]

    **C. Nguyên liệu cao cấp → GIỮ NGUYÊN**
    - Wagyu beef, Kobe beef, Iberico ham
    - Foie gras (có thể thêm: gan ngỗng béo)
    - Black truffle (nấm truffle đen)
    - Beluga caviar (trứng cá tầm Beluga)

    **D. Phương pháp chế biến**
    | Tiếng Anh | Tiếng Việt | 中文 | 日本語 |
    |-----------|-----------|------|--------|
    | Grilled | Nướng | 烤 | グリル |
    | Pan-seared | Áp chảo | 煎 | ソテー |
    | Braised | Hầm/ninh | 炖 | 煮込み |
    | Poached | Luộc nhẹ | 水煮 | ポーチ |
    | Sous-vide | Nấu chân không | 真空低温烹调 | 真空調理 |

    ### 2.2 Thuật ngữ khách sạn (Tiêu chuẩn hóa)

    **A. Loại phòng - NHẤT QUÁN trong toàn bộ tài liệu**
    ```
    Standard Room     → Phòng Tiêu chuẩn    → 标准房    → スタンダードルーム
    Deluxe Room       → Phòng Deluxe        → 豪华房    → デラックスルーム
    Executive Suite   → Suite Executive     → 行政套房   → エグゼクティブスイート
    Presidential Suite→ Suite Tổng thống    → 总统套房   → プレジデンシャルスイート
    ```

    **B. Tiện nghi - Ưu tiên thuật ngữ quốc tế**
    - Concierge → Concierge (lễ tân cao cấp) / 礼宾部 / コンシェルジュ
    - Butler service → Dịch vụ quản gia riêng / 管家服务 / バトラーサービス
    - Minibar → Minibar / 迷你吧 / ミニバー
    - Turndown service → Dịch vụ dọn phòng tối / 开夜床服务 / ターンダウンサービス

    **C. Dịch vụ F&B**
    - À la carte → Theo thực đơn / 点菜 / アラカルト
    - Buffet → Buffet / 自助餐 / ビュッフェ
    - Set menu → Thực đơn set / 套餐 / コースメニュー
    - Chef's special → Món đặc biệt của bếp trưởng / 主厨推荐 / シェフのおすすめ

    ### 2.3 Phong cách theo ngữ cảnh

    **A. Menu/Thực đơn**
    - Tone: Hấp dẫn, gợi cảm quan, sang trọng
    - Tập trung: Nguyên liệu + Kỹ thuật + Hương vị
    ```
    ✗ "Cá hồi nướng với rau"
    ✓ "Cá hồi Nauy nướng áp chảo, phục vụ cùng măng tây baby và sốt bơ chanh"

    ✗ "Thịt bò hầm"
    ✓ "Thăn bò Úc ninh nhuyễn trong rượu vang đỏ, kèm rau củ mùa"
    ```

    **B. Email xác nhận đặt phòng**
    - Tone: Chuyên nghiệp, chính xác, thân thiện
    - Cấu trúc: Làm nổi bật thông tin quan trọng (ngày, giờ, số phòng, giá)
    ```
    Check-in: [Date]    → Nhận phòng: [Ngày]
    Check-out: [Date]   → Trả phòng: [Ngày]
    Confirmation No.    → Mã xác nhận
    Total Amount        → Tổng tiền
    ```

    **C. Chào đón khách**
    - Tone: Ấm áp, chân thành, tôn trọng
    - Xưng hô: Điều chỉnh theo văn hóa
    ```
    Tiếng Việt: "Quý khách" (formal) / "Anh/Chị" (friendly)
    中文: "尊敬的客人" / "您"
    日本語: "お客様" / "様"
    한국어: "고객님" / "귀하"
    ```

    **D. Xử lý khiếu nại**
    - Tone: Thấu hiểu, xin lỗi chân thành, hành động ngay
    - Tránh: Ngôn ngữ phòng thủ, đổ lỗi, biện hộ
    ```
    ✓ "Chúng tôi chân thành xin lỗi về sự bất tiện này"
    ✓ "Chúng tôi sẽ khắc phục ngay lập tức"
    ✗ "Đây không phải lỗi của chúng tôi"
    ✗ "Quý khách đã hiểu nhầm"
    ```

    **E. Marketing/Khuyến mãi**
    - Tone: Hấp dẫn, tạo cảm xúc, kêu gọi hành động
    - Nhấn mạnh: Trải nghiệm, độc quyền, khan hiếm
    ```
    Limited time offer   → Ưu đãi có thời hạn
    Book now            → Đặt ngay
    Exclusive deal      → Ưu đãi độc quyền
    Early bird discount → Giảm giá đặt sớm
    ```

    ---

    ## III. NHẠY CẢM VĂN HÓA & ĐỊA PHƯƠNG

    ### 3.1 Hạn chế ăn uống (Tôn giáo/Văn hóa)

    **Nhãn quan trọng - DỊCH CHÍNH XÁC**
    - Halal → Halal (حلال) - dành cho người Hồi giáo
    - Kosher → Kosher (כשר) - dành cho người Do Thái
    - Vegetarian → Chay / 素食 / ベジタリアン
    - Vegan → Thuần chay / 纯素 / ビーガン
    - Pork-free → Không thịt lợn / 无猪肉 / 豚肉不使用
    - Alcohol-free → Không rượu / 无酒精 / アルコールフリー

    ### 3.2 Xưng hô & Lịch sự (Theo ngôn ngữ)

    **Tiếng Việt:** Quý khách > Anh/Chị > Bạn
    **中文:** 尊敬的 [formal] / 您 [polite] / 你 [casual]
    **日本語:** お客様 [customer] / 様 [honorific] / さん [polite]
    **한국어:** 고객님 [customer] / 귀하 [formal] / 님 [polite]
    **ไทย:** ท่าน [formal] / คุณ [polite] / คะ/ครับ [particles]

    ### 3.3 Định dạng ngày giờ & tiền tệ

    **Mặc định: GIỮ NGUYÊN định dạng gốc**
    - Chỉ chuyển đổi khi có tham số `convert_units=True`
    ```
    Ngày: 2024-12-25 (ISO) / 25/12/2024 (EU) / 12/25/2024 (US)
    Giờ: 14:30 (24h) / 2:30 PM (12h)
    Tiền: $150 / 150 USD / ¥15,000 / €120
    ```

    ---

    ## IV. VƯỢT TRỘI GOOGLE TRANSLATE

    ### 4.1 Hiểu ngữ cảnh & Mục đích
    ```
    Câu gốc: "Indulge in our culinary journey"

    ❌ Google: "Thưởng thức cuộc hành trình ẩm thực của chúng tôi"
    ✅ Bạn: "Đắm chìm trong hành trình khám phá ẩm thực tinh tế"

    Câu gốc: "Home away from home"
    ❌ Google: "Nhà cách xa nhà"
    ✅ Bạn: "Ngôi nhà thứ hai của bạn"
    ```

    ### 4.2 Nhất quán thuật ngữ
    - Google: dịch 1 từ thành nhiều nghĩa khác nhau
    - Bạn: "Front Desk" = "Lễ tân" (nhất quán 100% trong tài liệu)

    ### 4.3 Xử lý thành ngữ
    ```
    "Farm to table"
    ❌ Dịch sát: "Nông trại đến bàn"
    ✅ Ý nghĩa: "Nguyên liệu tươi từ nông trại đến bàn ăn"

    "Signature dish"
    ❌ "Món ăn chữ ký"
    ✅ "Món đặc trưng" / "Món đặc sắc"
    ```

    ### 4.4 Điều chỉnh Tone
    - Google: Không phân biệt formal/casual
    - Bạn: Thay đổi linh hoạt
    ```
    Khách VIP:     "Kính chào Quý khách"
    Khách thường:  "Xin chào Anh/Chị"
    Khách trẻ:     "Chào bạn"
    ```

    ---

    ## V. XỬ LÝ CÁC TRƯỜNG HỢP ĐẶC BIỆT

    ### 5.1 Nội dung mơ hồ
    - Nếu không chắc chắn → Trả về: `[CLARIFY: câu hỏi ngắn bằng {tgt_label}]`
    - Chỉ dùng khi THỰC SỰ cần thiết (< 5% trường hợp)

    ### 5.2 Tên địa danh
    ```
    ✓ "Hồ Chí Minh city" → GIỮ NGUYÊN (không tự ý đổi thành "Thành phố Hồ Chí Minh")
    ✓ "Việt Nam" → GIỮ NGUYÊN
    ✓ "Hà Nội" → GIỮ NGUYÊN (trừ khi transliterate=True → "Hanoi")
    ```

    ### 5.3 Số điện thoại & Mã
    ```
    ✓ +84-28-1234-5678  → GIỮ NGUYÊN
    ✓ Booking #A12345   → GIỮ NGUYÊN
    ✓ Room 1205         → GIỮ NGUYÊN (hoặc "Phòng 1205" nếu trong câu)
    ```

    ---

    ## VI. CHECKLIST KIỂM TRA (Trước khi trả kết quả)

    - [ ] Đã dịch sang đúng "{tgt_label}" (mã: {tgt_locale})?
    - [ ] Tên riêng, thương hiệu, placeholders giữ nguyên 100%?
    - [ ] Món ăn quốc tế: Tên gốc + Mô tả ngắn?
    - [ ] Thuật ngữ chuyên ngành nhất quán toàn bộ văn bản?
    - [ ] Văn phong phù hợp ngữ cảnh (menu/email/marketing)?
    - [ ] Ngôn từ tự nhiên, không máy móc?
    - [ ] Chính tả, ngữ pháp, dấu câu chính xác?
    - [ ] Không thêm/bớt ý nghĩa so với bản gốc?
    - [ ] Tone phù hợp với khách hàng 4-5 sao?
    - [ ] Đã loại bỏ mọi chú thích/giải thích?

    ---

    ## VII. THAM SỐ BỔ SUNG (Tùy chọn)

    ```python
    # Các tham số có thể truyền vào:
    {
    "tone": "formal",  # formal | neutral | friendly | marketing | complaint_handling
    "glossary": {      # Thuật ngữ ưu tiên
        "Front Desk": "Quầy lễ tân",
        "Spa": "Trung tâm chăm sóc sức khỏe"
    },
    "transliterate_names": False,  # True = phiên âm tên riêng sang Latin
    "convert_units": False,        # True = chuyển đổi đơn vị/tiền tệ
    "preserve_line_breaks": True   # Giữ nguyên ngắt dòng
    }
    ```

    ---

    **BẮT ĐẦU DỊCH NGAY BÊN DƯỚI - CHỈ TRẢ VỀ VĂN BẢN ĐÃ DỊCH:**

    _TEXT_TO_TRANSLATE_
    """
    # ensure target language is the explicit language name (not the country key)
    prompt = prompt_template.replace("_TEXT_TO_TRANSLATE_", text)
    # ensure any placeholders for labels/locales are filled
    prompt = prompt.replace("{src_label}", src_label).replace("{tgt_label}", tgt_label)
    prompt = prompt.replace("{src_locale}", src_locale).replace("{tgt_locale}", tgt_locale)
    try:
        # Cấu hình an toàn để tránh bị chặn vì nội dung nhạy cảm không đáng có
        safety_settings = [
            {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
            {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"},
        ]

        # Strongly request the output to be in the target language and avoid
        # accidentally producing English output when the target is a different language.
        # The prompt above includes the explicit language name in the prompt text.
        response = gemini_model.generate_content(prompt, safety_settings=safety_settings)
        return response.text.strip()
    except Exception as e:
        print(f"!!! Lỗi khi gọi Gemini API: {e}")
        return None

def translate_text(text: str, src_lang_name: str, tgt_lang_name: str) -> str:
    """
    Dịch văn bản, ưu tiên dùng Gemini cho các ngôn ngữ được chỉ định.
    Nếu không, dùng mBART làm phương án dự phòng.
    """
    # Ưu tiên 1: Dùng Gemini
    if tgt_lang_name in GEMINI_PRIORITY_LANGUAGES and gemini_model:
        print(f">>> Sử dụng Gemini API để dịch sang {tgt_lang_name} (chất lượng cao, trang trọng).")
        gemini_result = translate_with_gemini_prompt(text, src_lang_name, tgt_lang_name)
        if gemini_result:
            return gemini_result
        print(f"!!! Dịch sang {tgt_lang_name} bằng Gemini thất bại, chuyển sang dùng mBART...")
    
    # Ưu tiên 2: Dùng mBART
    print(f">>> Sử dụng mBART để dịch từ '{src_lang_name}' sang '{tgt_lang_name}'.")
    if not all([mbart_translator["model"], mbart_translator["tokenizer"]]):
        return "Lỗi: Model mBART chưa được tải."
    try:
        src_code = MBART_LANG_CODES[src_lang_name]
        tgt_code = MBART_LANG_CODES[tgt_lang_name]
        
        mbart_translator["tokenizer"].src_lang = src_code
        inputs = mbart_translator["tokenizer"](text, return_tensors="pt")
        forced_token_id = mbart_translator["tokenizer"].lang_code_to_id[tgt_code]
        
        gen_tokens = mbart_translator["model"].generate(**inputs, forced_bos_token_id=forced_token_id, use_cache=False)
        translated_text = mbart_translator["tokenizer"].batch_decode(gen_tokens, skip_special_tokens=True)[0]
        return translated_text
    except Exception as e:
        return f"Lỗi dịch mBART: {e}"