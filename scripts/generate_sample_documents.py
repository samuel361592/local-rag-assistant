"""產生手動測試用的合成範例文件。

所有內容皆為虛構的「曜程科技」設備維修情境，不含機密或個人資料。
輸出至 samples/（已納入 Git，另一台電腦 clone 後即可使用），可隨時重新產生：

    .venv\\Scripts\\python.exe scripts/generate_sample_documents.py

產出檔案對應的處理路徑：

| 檔案 | 測試路徑 |
| --- | --- |
| 01_設備維護手冊.pdf | 原生文字 PDF、頁碼引用、識別字 BM25 |
| 02_保固條款_掃描版.pdf | 純圖片 PDF 頁面 → OCR |
| 03_季度巡檢報告.pdf | 原生文字 + 內嵌圖表 → VLM auto 模式 |
| 04_告警畫面截圖.png | 直接上傳圖片 → OCR + VLM |
| 05_零件報價單.jpg | JPG 表格圖片 → OCR + VLM |
| 06_設備與工單清單.xlsx | Excel 多工作表、隱藏工作表、合併儲存格、無快取公式 |
| 07_設備銘牌照片.jpeg | .jpeg 副檔名、傾斜模糊的照片 OCR |
| 08_年度大保養SOP.pdf | 長文字切成多個 Chunk（overlap）、同檔原生文字頁 + OCR 頁 |
| 09_運轉日誌與異常事件.xlsx | Excel Row Packer：多列打包多 Chunk、超長單列 oversized、不跨工作表 |
| 測試問題集.md | 每題的預期答案、來源位置與驗證目的 |
"""

from __future__ import annotations

import random
from pathlib import Path

import pymupdf
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFilter, ImageFont

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "samples"
FONT_CANDIDATES = (
    Path("C:/Windows/Fonts/msjh.ttc"),
    Path("C:/Windows/Fonts/mingliu.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/System/Library/Fonts/PingFang.ttc"),
)


def find_cjk_font() -> Path:
    for candidate in FONT_CANDIDATES:
        if candidate.is_file():
            return candidate
    raise SystemExit("找不到可用的中文字型，請在 FONT_CANDIDATES 加入本機字型路徑。")


FONT_PATH = find_cjk_font()


def pil_font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size, index=0)


# ---------------------------------------------------------------------------
# PDF helpers
# ---------------------------------------------------------------------------

PAGE_RECT = pymupdf.paper_rect("a4")
MARGIN = 56


def new_page(doc: pymupdf.Document) -> pymupdf.Page:
    page = doc.new_page(width=PAGE_RECT.width, height=PAGE_RECT.height)
    page.insert_font(fontname="cjk", fontfile=str(FONT_PATH))
    return page


def measure_block(text: str, size: float) -> float:
    """在暫存頁面試排，取得文字實際需要的高度。"""
    scratch = pymupdf.open()
    page = scratch.new_page(width=PAGE_RECT.width, height=5000)
    page.insert_font(fontname="cjk", fontfile=str(FONT_PATH))
    probe = pymupdf.Rect(MARGIN, 0, PAGE_RECT.width - MARGIN, 4900)
    remaining = page.insert_textbox(probe, text, fontname="cjk", fontsize=size, lineheight=1.5)
    scratch.close()
    return probe.height - remaining + 4


def write_block(page: pymupdf.Page, y: float, text: str, size: float = 11, height: float | None = None) -> float:
    """在 y 位置寫入文字區塊，回傳下一個可用的 y。"""
    box_height = height or measure_block(text, size)
    if y + box_height > PAGE_RECT.height - 40:
        raise RuntimeError(f"文字超出頁面：{text[:20]}…")
    rect = pymupdf.Rect(MARGIN, y, PAGE_RECT.width - MARGIN, y + box_height)
    overflow = page.insert_textbox(rect, text, fontname="cjk", fontsize=size, lineheight=1.5)
    if overflow < 0:
        raise RuntimeError(f"文字超出區塊：{text[:20]}…")
    return y + box_height + 4


def footer(page: pymupdf.Page, label: str) -> None:
    page.insert_text(
        (MARGIN, PAGE_RECT.height - 30), label, fontname="cjk", fontsize=8, color=(0.4, 0.4, 0.4)
    )


# ---------------------------------------------------------------------------
# 01 原生文字 PDF
# ---------------------------------------------------------------------------

MANUAL_PAGES = [
    (
        "第 1 章　產品概述",
        [
            "本手冊適用於曜程科技 HX-500 系列工業冷卻機台，包含 HX-500A（單迴路）與 HX-500B（雙迴路）兩種型號。"
            "機台出廠韌體版本為 v2.3.0，控制面板採用 7 吋觸控螢幕，支援繁體中文與英文介面。",
            "HX-500 系列的額定冷卻能力為 12.5 kW，建議操作環境溫度為攝氏 5 至 35 度，相對濕度不得超過 85%。"
            "機台應與牆面保持至少 60 公分的散熱間距，避免排風口受阻導致壓縮機過熱。",
            "本手冊所述之維護週期以每日運轉 16 小時為基準；若機台 24 小時連續運轉，所有保養週期應縮短為原本的三分之二。",
        ],
    ),
    (
        "第 2 章　日常操作與重新啟動",
        [
            "正常關機時，請先在控制面板選擇「停止循環」，待冷媒壓力降至 0.3 MPa 以下後，再切斷主電源。",
            "冷機重新啟動（Cold Restart）程序：切斷主電源後須等待至少 15 分鐘，讓壓縮機內部壓力平衡，"
            "之後才可重新送電。若在 15 分鐘內強制送電，系統會拒絕啟動並顯示錯誤碼 E-4017。",
            "熱機重新啟動（Warm Restart）僅重新載入控制程式，不需等待壓力平衡，可透過面板「系統 > 重新載入」執行，約需 90 秒完成。",
            "每日開機後的第一個循環為自我檢測循環，持續約 4 分鐘，期間冷卻輸出會限制在額定值的 50%。",
        ],
    ),
    (
        "第 3 章　錯誤碼說明",
        [
            "E-4017：壓縮機壓力未平衡即嘗試啟動。處理方式：切斷電源並等待 15 分鐘後重新啟動。",
            "E-5102：冷卻水流量低於 18 L/min。處理方式：檢查過濾網 FLT-220 是否堵塞，必要時更換。",
            "E-6230：控制板與感測器 TS-08 通訊逾時。處理方式：確認感測器排線連接，若反覆發生請聯絡原廠技術支援。",
            "W-1104：過濾網使用時數已超過 2,000 小時，屬於警告而非故障，機台仍可運轉，但應於 7 天內更換。",
            "COOLANT_LEVEL_LOW：冷卻液液位低於最低刻度。此為系統事件代碼，會同步寫入維修系統並自動建立工單。",
        ],
    ),
    (
        "第 4 章　保養週期",
        [
            "過濾網 FLT-220：每 2,000 運轉小時更換一次，料號為 PN-7720。",
            "冷卻液：每 12 個月全量更換，建議使用曜程原廠 HX-Coolant 50 冷卻液，一次更換量為 38 公升。",
            "壓縮機皮帶：每 6 個月檢查張力，每 24 個月更換，料號為 PN-3315。",
            "溫度感測器 TS-08：每年校正一次，校正誤差容許範圍為正負 0.5 度。",
        ],
    ),
    (
        "第 5 章　維修系統整合與版本紀錄",
        [
            "HX-500 可透過內建閘道將狀態回報至維修系統。建立工單使用 API /MNT/WorkOrder/Create，"
            "關閉工單使用 API /MNT/WorkOrder/Close，查詢機台即時狀態使用 /MNT/Device/Status?deviceId=HX500-0042。",
            "閘道每日 02:30 執行一次資料同步，將前一日的運轉紀錄上傳至維修系統。",
            "版本紀錄：v2.3.0（2026-03-15）為出廠版本；v2.4.0（2026-07-01）新增遠端診斷功能；"
            "v2.4.1（2026-09-22）修正 E-6230 在低溫環境下誤報的問題。",
            "韌體更新須在機台停止循環的狀態下進行，更新期間不可切斷電源，整個流程約需 12 分鐘。",
        ],
    ),
]


def build_manual(path: Path) -> None:
    doc = pymupdf.open()
    for index, (title, paragraphs) in enumerate(MANUAL_PAGES, start=1):
        page = new_page(doc)
        y = write_block(page, MARGIN, "曜程科技 HX-500 系列設備維護手冊", size=9)
        y = write_block(page, y + 4, title, size=16)
        for paragraph in paragraphs:
            y = write_block(page, y + 6, paragraph)
        footer(page, f"文件編號 DOC-HX500-MAN　第 {index} 頁")
    doc.set_metadata({"title": "HX-500 設備維護手冊", "author": "曜程科技（虛構）"})
    doc.subset_fonts()
    doc.save(path, garbage=4, deflate=True)


# ---------------------------------------------------------------------------
# 02 掃描版 PDF（頁面只有圖片，強制走 OCR）
# ---------------------------------------------------------------------------

WARRANTY_PAGES = [
    [
        "曜程科技 產品保固條款",
        "",
        "一、保固期間",
        "HX-500 系列機台自交機驗收日起享有 18 個月保固。",
        "壓縮機另享有延長保固，合計 36 個月。",
        "",
        "二、保固範圍",
        "保固期間內因材料或製造瑕疵所生之故障，",
        "原廠免費提供零件更換與到場維修服務。",
        "到場服務時間為週一至週五 08:30 至 17:30。",
    ],
    [
        "三、不在保固範圍之情形",
        "1. 未依手冊保養週期更換過濾網所致之損壞。",
        "2. 使用非原廠冷卻液所致之管路腐蝕。",
        "3. 自行拆解控制板或變更韌體。",
        "4. 天災、雷擊或電壓異常造成之損害。",
        "",
        "四、報修方式",
        "請撥打客服專線 0800-000-123，",
        "或於維修系統提交工單並註明機台序號。",
        "原廠將於 2 個工作天內回覆處理時程。",
    ],
]


def render_scanned_page(lines: list[str], seed: int) -> bytes:
    width, height = 1240, 1754  # 約 150 DPI 的 A4
    image = Image.new("L", (width, height), 246)
    draw = ImageDraw.Draw(image)
    title_font, body_font = pil_font(46), pil_font(36)
    y = 150
    for i, line in enumerate(lines):
        font = title_font if i == 0 else body_font
        draw.text((130, y), line, fill=25, font=font)
        y += 78 if i == 0 else 62
    rng = random.Random(seed)
    for _ in range(1800):  # 模擬掃描雜點
        x, yy = rng.randrange(width), rng.randrange(height)
        draw.point((x, yy), fill=rng.randrange(150, 220))
    image = image.rotate(0.6, resample=Image.Resampling.BICUBIC, fillcolor=246)
    image = image.filter(ImageFilter.GaussianBlur(0.5))
    from io import BytesIO

    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=80)
    return buffer.getvalue()


def build_scanned_warranty(path: Path) -> None:
    doc = pymupdf.open()
    for index, lines in enumerate(WARRANTY_PAGES):
        page = doc.new_page(width=PAGE_RECT.width, height=PAGE_RECT.height)
        page.insert_image(page.rect, stream=render_scanned_page(lines, seed=index))
    doc.save(path, garbage=4, deflate=True)


# ---------------------------------------------------------------------------
# 03 混合 PDF（原生文字 + 圖表圖片，數值只存在於圖片中）
# ---------------------------------------------------------------------------

QUARTER_FAULTS = {"Q1": 14, "Q2": 9, "Q3": 23, "Q4": 11}


def render_bar_chart() -> bytes:
    width, height = 1000, 600
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    draw.text((40, 24), "2026 年各季故障件數（HX-500 全部機台）", fill="black", font=pil_font(30))
    base_y, left = 520, 120
    draw.line((left, 90, left, base_y), fill="black", width=2)
    draw.line((left, base_y, width - 40, base_y), fill="black", width=2)
    scale = 16
    for i, (quarter, value) in enumerate(QUARTER_FAULTS.items()):
        x0 = left + 60 + i * 200
        top = base_y - value * scale
        color = "#c0392b" if value == max(QUARTER_FAULTS.values()) else "#2e86c1"
        draw.rectangle((x0, top, x0 + 110, base_y), fill=color)
        draw.text((x0 + 38, top - 40), str(value), fill="black", font=pil_font(28))
        draw.text((x0 + 35, base_y + 14), quarter, fill="black", font=pil_font(28))
    from io import BytesIO

    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def build_inspection_report(path: Path) -> None:
    doc = pymupdf.open()
    page = new_page(doc)
    y = write_block(page, MARGIN, "2026 年度 HX-500 巡檢報告", size=16)
    y = write_block(
        page,
        y + 6,
        "本報告彙整全廠 42 台 HX-500 機台於 2026 年的巡檢結果。巡檢由設備課負責，每季執行一次，"
        "檢查項目包含冷卻水流量、壓縮機溫度、過濾網狀態與感測器校正紀錄。各季故障件數請見下圖。",
    )
    chart_rect = pymupdf.Rect(MARGIN, y + 10, PAGE_RECT.width - MARGIN, y + 10 + 290)
    page.insert_image(chart_rect, stream=render_bar_chart())
    y = chart_rect.y1 + 16
    y = write_block(page, y, "圖 1　2026 年各季故障件數", size=9)
    write_block(
        page,
        y + 6,
        "主要發現：故障高峰季的故障多數與冷卻水流量不足有關，推測與夏季用水量上升及過濾網堵塞相關。"
        "建議於該季前將過濾網更換週期由 2,000 小時縮短為 1,500 小時。",
    )
    footer(page, "文件編號 RPT-2026-INSP　第 1 頁")

    page = new_page(doc)
    y = write_block(page, MARGIN, "改善行動與負責單位", size=16)
    for item in [
        "行動 A-01：全面清查過濾網 FLT-220 使用時數，由設備課陳組長負責，期限 2026-12-31。",
        "行動 A-02：評估加裝第二組流量感測器，由工程部負責提出方案，期限 2027-02-28。",
        "行動 A-03：將韌體統一升級至 v2.4.1，以消除低溫環境下 E-6230 誤報，由資訊課負責。",
    ]:
        y = write_block(page, y + 6, item)
    footer(page, "文件編號 RPT-2026-INSP　第 2 頁")
    doc.subset_fonts()
    doc.save(path, garbage=4, deflate=True)


# ---------------------------------------------------------------------------
# 04 PNG 告警截圖
# ---------------------------------------------------------------------------


def build_alert_screenshot(path: Path) -> None:
    width, height = 1280, 720
    image = Image.new("RGB", (width, height), "#1e2530")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, 64), fill="#11161d")
    draw.text((24, 14), "HX-500 控制面板　機台編號 HX500-0042", fill="#d0d6de", font=pil_font(28))
    draw.text((width - 250, 18), "2026-11-04 14:27", fill="#d0d6de", font=pil_font(24))
    draw.rounded_rectangle((240, 150, 1040, 560), radius=18, fill="#fdecea", outline="#c0392b", width=6)
    draw.text((290, 185), "【系統告警】", fill="#c0392b", font=pil_font(44))
    draw.text((290, 265), "錯誤碼：E-5102", fill="#222222", font=pil_font(40))
    draw.text((290, 330), "冷卻水流量偏低：目前 11.4 L/min", fill="#222222", font=pil_font(32))
    draw.text((290, 385), "請檢查過濾網 FLT-220 是否堵塞", fill="#222222", font=pil_font(32))
    draw.rounded_rectangle((290, 460, 520, 525), radius=10, fill="#c0392b")
    draw.text((335, 472), "確認告警", fill="white", font=pil_font(30))
    draw.rounded_rectangle((560, 460, 790, 525), radius=10, fill="#7f8c8d")
    draw.text((605, 472), "建立工單", fill="white", font=pil_font(30))
    image.save(path, format="PNG")


# ---------------------------------------------------------------------------
# 05 JPG 報價單
# ---------------------------------------------------------------------------

QUOTE_ROWS = [
    ("PN-7720", "過濾網 FLT-220", "4", "1,850", "7,400"),
    ("PN-3315", "壓縮機皮帶", "2", "2,600", "5,200"),
    ("PN-0890", "溫度感測器 TS-08", "1", "4,300", "4,300"),
    ("PN-5501", "HX-Coolant 50（20L）", "2", "3,150", "6,300"),
]


def build_quote_image(path: Path) -> None:
    width, height = 1400, 900
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    draw.text((60, 40), "零件報價單　QT-2026-1188", fill="black", font=pil_font(42))
    draw.text((60, 110), "客戶：曜程科技 設備課　報價日期：2026-11-10　有效期限：30 天", fill="#333", font=pil_font(26))
    columns = [60, 270, 720, 860, 1080, 1340]
    headers = ("料號", "品名", "數量", "單價（元）", "小計（元）")
    top, row_height = 190, 80
    for r in range(len(QUOTE_ROWS) + 2):
        y = top + r * row_height
        draw.line((columns[0], y, columns[-1], y), fill="black", width=2)
    for x in columns:
        draw.line((x, top, x, top + (len(QUOTE_ROWS) + 1) * row_height), fill="black", width=2)
    for c, header in enumerate(headers):
        draw.text((columns[c] + 14, top + 22), header, fill="black", font=pil_font(28))
    for r, row in enumerate(QUOTE_ROWS, start=1):
        for c, value in enumerate(row):
            draw.text((columns[c] + 14, top + r * row_height + 22), value, fill="black", font=pil_font(28))
    total_y = top + (len(QUOTE_ROWS) + 1) * row_height + 30
    draw.text((860, total_y), "未稅合計：23,200 元", fill="black", font=pil_font(30))
    draw.text((860, total_y + 50), "含稅總計：24,360 元", fill="#c0392b", font=pil_font(30))
    draw.text((60, height - 80), "備註：PN-0890 交期 3 週，其餘品項 5 個工作天內出貨。", fill="#333", font=pil_font(24))
    image.save(path, format="JPEG", quality=88)


# ---------------------------------------------------------------------------
# 06 Excel
# ---------------------------------------------------------------------------

TECHNICIANS = ["林志明", "王雅婷", "張家豪", "陳怡君"]
FAULTS = ["E-5102", "E-4017", "E-6230", "W-1104", "COOLANT_LEVEL_LOW"]
STATUSES = ["已結案", "處理中", "待料", "已結案", "已結案"]


def build_workbook(path: Path) -> None:
    rng = random.Random(20261104)
    wb = Workbook()

    devices = wb.active
    devices.title = "設備清單"
    devices.append(["機台編號", "型號", "安裝位置", "啟用日期", "韌體版本", "累計運轉小時"])
    for i in range(1, 13):
        devices.append(
            [
                f"HX500-{40 + i:04d}",
                "HX-500B" if i % 3 == 0 else "HX-500A",
                f"{'A' if i <= 6 else 'B'} 棟 {((i - 1) % 6) + 1} 號產線",
                f"2025-{(i % 12) + 1:02d}-15",
                "v2.4.1" if i % 4 else "v2.3.0",
                1200 + i * 317,
            ]
        )

    orders = wb.create_sheet("維修工單")
    orders.append(["工單編號", "機台編號", "錯誤碼", "負責人", "狀態", "工時", "時薪", "工單費用", "處理說明"])
    for i in range(1, 21):
        row = orders.max_row + 1
        fault = FAULTS[(i * 7) % len(FAULTS)]
        orders.append(
            [
                f"WO-202611{(i % 28) + 1:02d}-{i:03d}",
                f"HX500-{41 + (i * 5) % 12:04d}",
                fault,
                TECHNICIANS[i % len(TECHNICIANS)],
                STATUSES[i % len(STATUSES)],
                round(rng.uniform(0.5, 6), 1),
                850,
                f"=F{row}*G{row}",  # openpyxl 不寫入快取值 → 系統應顯示「無可用計算值」
                f"{fault} 已依手冊處理" if STATUSES[i % len(STATUSES)] == "已結案" else "等待零件或進一步檢查",
            ]
        )
    # 一筆特定、可精確查詢的工單
    row = orders.max_row + 1
    orders.append(
        ["WO-20261104-017", "HX500-0042", "E-5102", "王雅婷", "已結案", 2.5, 850, f"=F{row}*G{row}",
         "更換過濾網 FLT-220（料號 PN-7720）後流量恢復至 21.3 L/min"]
    )

    codes = wb.create_sheet("錯誤碼對照")
    codes.append(["類別", "代碼", "嚴重度", "說明"])
    code_rows = [
        ("壓縮機", "E-4017", "高", "壓力未平衡即嘗試啟動"),
        ("壓縮機", "E-4020", "高", "壓縮機排氣溫度超過 110 度"),
        ("冷卻水路", "E-5102", "中", "冷卻水流量低於 18 L/min"),
        ("冷卻水路", "COOLANT_LEVEL_LOW", "中", "冷卻液液位低於最低刻度"),
        ("通訊", "E-6230", "中", "控制板與感測器 TS-08 通訊逾時"),
        ("保養提醒", "W-1104", "低", "過濾網使用時數超過 2,000 小時"),
    ]
    for code_row in code_rows:
        codes.append(code_row)
    # 合併儲存格：只讀左上角，A3、A5 會是空白
    codes.merge_cells("A2:A3")
    codes.merge_cells("A4:A5")

    notes = wb.create_sheet("內部備註")
    notes.append(["項目", "內容"])
    notes.append(["備品庫存警戒", "過濾網 PN-7720 庫存低於 10 片時需向採購提出請購"])
    notes.append(["緊急聯絡窗口", "設備課值班分機 5520"])
    notes.sheet_state = "hidden"  # 隱藏工作表仍應被索引

    wb.create_sheet("空白工作表")  # 無資料列，應被略過

    wb.save(path)


# ---------------------------------------------------------------------------
# 07 JPEG（副檔名 .jpeg）設備銘牌照片
# ---------------------------------------------------------------------------


def build_nameplate_photo(path: Path) -> None:
    width, height = 1200, 800
    image = Image.new("RGB", (width, height), "#8a8f94")  # 模擬機殼底色
    rng = random.Random(7)
    draw = ImageDraw.Draw(image)
    for _ in range(6000):  # 金屬質感雜點
        x, y = rng.randrange(width), rng.randrange(height)
        shade = rng.randrange(120, 160)
        draw.point((x, y), fill=(shade, shade + 4, shade + 8))
    plate = (180, 140, 1020, 660)
    draw.rounded_rectangle(plate, radius=24, fill="#d9dde1", outline="#4d5359", width=6)
    for cx, cy in ((210, 170), (990, 170), (210, 630), (990, 630)):  # 螺絲
        draw.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), fill="#6c7278")
    lines = [
        ("曜程科技　工業冷卻機", 44),
        ("型號 MODEL：HX-500B", 34),
        ("序號 S/N：HX5B-2025-00731", 34),
        ("製造日期：2025-08-19", 34),
        ("電源：AC 380V 3Φ 60Hz", 34),
        ("額定冷卻能力：12.5 kW", 34),
        ("冷媒：R-410A　充填量 4.2 kg", 34),
    ]
    y = 185
    for text, size in lines:
        draw.text((240, y), text, fill="#1b1f23", font=pil_font(size))
        y += 72 if size == 44 else 62
    image = image.rotate(-2.5, resample=Image.Resampling.BICUBIC, fillcolor="#7d8287")
    image = image.filter(ImageFilter.GaussianBlur(0.8))
    image.save(path, format="JPEG", quality=82)


# ---------------------------------------------------------------------------
# 08 切分邊界 PDF：長文字跨多個 Chunk、同檔混合原生文字頁與 OCR 頁
# ---------------------------------------------------------------------------

SOP_SECTIONS = [
    (
        "一、作業目的與適用範圍",
        "本規範說明 HX-500 系列機台年度大保養的標準作業流程，適用於設備課全體技術人員及外包維修廠商。"
        "大保養每年執行一次，原則上安排於每年第四季的計畫停機期間，單台作業時間約為 6 小時，需兩名技術人員共同執行。"
        "作業前須確認機台已依手冊完成冷機停機程序，並於控制面板掛上「保養中」電子標籤，避免他人誤啟動。"
        "所有更換下來的零件須貼上拆卸日期並集中放置於回收區，由倉管人員於當週五統一清點。",
    ),
    (
        "二、安全注意事項",
        "進行任何拆卸作業前，必須執行上鎖掛牌程序：切斷主電源後將斷路器鎖定，並在鎖具上掛上個人識別牌，鑰匙由作業人員本人保管。"
        "冷媒管路作業須配戴防凍手套與護目鏡；若發現冷媒洩漏，應立即停止作業、開啟通風設備並撤離至上風處，"
        "待環安人員以偵測器確認濃度低於 1,000 ppm 後方可返回。"
        "壓縮機外殼在停機後 30 分鐘內仍可能高於攝氏 60 度，觸碰前須以紅外線溫度計確認。"
        "高處作業超過 1.5 公尺時應使用合格合梯並由第二人扶持，嚴禁站立於機台頂蓋上作業。"
        "作業區域地面若有冷卻液殘留，應立即以吸液棉清除，避免人員滑倒；"
        "使用過的吸液棉屬於工業廢棄物，須投入紅色廢棄物桶，不得與一般垃圾混合。",
    ),
    (
        "三、作業步驟",
        "步驟一：記錄保養前數據，包含冷卻水流量、進出水溫差、壓縮機運轉電流與累計運轉小時，填入保養紀錄表。"
        "步驟二：拆下前側面板，以壓縮空氣由內向外清潔冷凝器鰭片，氣壓不得超過 0.4 MPa，避免鰭片變形。"
        "步驟三：更換過濾網 FLT-220，並檢查濾網座的 O 型環是否老化，O 型環料號為 PN-1142，建議每次大保養一併更換。"
        "步驟四：排空並更換冷卻液，排放時應以集液桶回收，不得直接排入一般排水系統；新冷卻液加注至液位窗上緣下方 2 公分處。"
        "步驟五：檢查壓縮機皮帶張力，以手指按壓皮帶中段，下沉量應在 8 至 12 毫米之間，超出範圍須調整或更換。"
        "步驟六：以標準溫度計校正感測器 TS-08，記錄校正前後讀值，誤差超過正負 0.5 度時須更換感測器。"
        "步驟七：復歸所有面板，解除上鎖掛牌，執行冷機重新啟動並觀察自我檢測循環是否正常完成。",
    ),
    (
        "四、驗收標準",
        "保養完成後，機台須連續運轉 2 小時並符合下列條件方可驗收：冷卻水流量不低於 20 L/min；"
        "進出水溫差介於攝氏 4 至 7 度；壓縮機運轉電流不超過額定值的 90%；控制面板 24 小時內無任何 E 開頭的錯誤碼。"
        "驗收由設備課組長簽核，保養紀錄表正本保存 5 年，電子檔上傳至維修系統並以工單編號作為檔名。"
        "若驗收未通過，應於 3 個工作天內完成複查，複查仍未通過者須提報工程部進行原因分析。",
    ),
]

CALIBRATION_ROWS = [
    ("TS-08 #01", "25.0", "25.3", "+0.3", "合格"),
    ("TS-08 #02", "25.0", "24.4", "-0.6", "不合格"),
    ("TS-08 #03", "25.0", "25.1", "+0.1", "合格"),
]


def render_calibration_table() -> bytes:
    width, height = 1240, 900
    image = Image.new("L", (width, height), 248)
    draw = ImageDraw.Draw(image)
    draw.text((100, 60), "感測器校正紀錄表（2026-11-20）", fill=20, font=pil_font(44))
    columns = [100, 360, 560, 800, 980, 1160]
    headers = ("感測器", "標準值", "量測值", "誤差", "判定")
    top, row_height = 170, 90
    for r in range(len(CALIBRATION_ROWS) + 2):
        draw.line((columns[0], top + r * row_height, columns[-1], top + r * row_height), fill=30, width=3)
    for x in columns:
        draw.line((x, top, x, top + (len(CALIBRATION_ROWS) + 1) * row_height), fill=30, width=3)
    for c, header in enumerate(headers):
        draw.text((columns[c] + 16, top + 24), header, fill=20, font=pil_font(34))
    for r, row in enumerate(CALIBRATION_ROWS, start=1):
        for c, value in enumerate(row):
            draw.text((columns[c] + 16, top + r * row_height + 24), value, fill=20, font=pil_font(34))
    draw.text((100, 600), "校正人員：張家豪　覆核：陳怡君", fill=20, font=pil_font(34))
    draw.text((100, 660), "不合格感測器已於當日更換並重新校正。", fill=20, font=pil_font(34))
    from io import BytesIO

    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def build_long_sop(path: Path) -> None:
    doc = pymupdf.open()
    # 第 1、2 頁：長篇原生文字，每頁都遠超過 CHUNK_SIZE=500，必須被切成多個 Chunk
    for page_number, sections in enumerate((SOP_SECTIONS[:2], SOP_SECTIONS[2:]), start=1):
        page = new_page(doc)
        y = write_block(page, MARGIN, "HX-500 年度大保養標準作業規範（SOP-HX500-PM）", size=14)
        for title, body in sections:
            y = write_block(page, y + 8, title, size=12)
            y = write_block(page, y + 2, body, size=10.5)
        footer(page, f"文件編號 SOP-HX500-PM　第 {page_number} 頁")
    # 第 3 頁：原生文字少於 OCR_MIN_TEXT_CHARS=30，表格只存在圖片中 → 該頁應改走 OCR
    page = new_page(doc)
    write_block(page, MARGIN, "附件 A　校正紀錄", size=14)
    page.insert_image(
        pymupdf.Rect(MARGIN, 110, PAGE_RECT.width - MARGIN, 110 + 360), stream=render_calibration_table()
    )
    doc.subset_fonts()
    doc.save(path, garbage=4, deflate=True)


# ---------------------------------------------------------------------------
# 09 Excel 切分邊界：多列打包成多個 Chunk、超長單列、不跨工作表
# ---------------------------------------------------------------------------


def build_excel_packing_workbook(path: Path) -> None:
    wb = Workbook()

    logs = wb.active
    logs.title = "運轉日誌"
    logs.append(["日期", "機台編號", "運轉小時", "平均流量", "最高溫度", "值班人員"])
    rng = random.Random(1120)
    for day in range(1, 31):  # 30 列，預設 CHUNK_SIZE=500 下會被打包成多個 Chunk
        logs.append(
            [
                f"2026-11-{day:02d}",
                "HX500-0042",
                round(rng.uniform(15.5, 16.5), 1),
                f"{rng.uniform(19.0, 22.5):.1f} L/min",
                f"{rng.uniform(31.0, 36.0):.1f} 度",
                TECHNICIANS[day % len(TECHNICIANS)],
            ]
        )
    # 指定一列含可查詢的特殊事件
    logs["F18"] = "林志明（當日發生 E-5102，已更換過濾網）"

    incidents = wb.create_sheet("異常事件")
    incidents.append(["事件編號", "摘要", "詳細描述"])
    incidents.append(["INC-2026-031", "短暫斷電", "廠區於 2026-11-08 10:12 發生 3 秒電壓驟降，機台自動停機後依程序重啟，無損壞。"])
    long_description = (
        "2026-11-17 夜班巡檢時發現 HX500-0042 冷卻水流量由 21 L/min 逐步下降至 12 L/min，"
        "控制面板於 23:41 發出 E-5102 告警。值班人員依手冊第 3 章程序檢查，"
        "確認過濾網 FLT-220 表面附著大量白色水垢，推測與上週更換的冷卻水源硬度偏高有關。"
    ) * 3 + "最終處置：更換過濾網並加裝前置軟水器，後續每週抽驗水質硬度，連續四週低於 120 ppm 後恢復正常巡檢頻率。"
    incidents.append(["INC-2026-047", "過濾網水垢堵塞", long_description])  # 超過 500 字元 → 單列 oversized Chunk
    incidents.append(["INC-2026-052", "感測器誤差", "TS-08 #02 校正誤差 -0.6 度超出容許範圍，已更換。"])

    wb.save(path)


# ---------------------------------------------------------------------------
# 測試問題集
# ---------------------------------------------------------------------------

QUESTION_SET = """# 範例文件測試問題集

所有文件皆為虛構的合成資料（曜程科技 HX-500 設備維修情境）。
請一次上傳 `samples/` 內全部 9 份檔案建立知識庫後逐題測試。
可在 Chunk 預覽中依檔案、工作表與關鍵字篩選，比對下方「切分預期」。

| # | 問題 | 預期答案重點 | 預期來源 | 驗證目的 |
| --- | --- | --- | --- | --- |
| 1 | 冷機重新啟動前要等多久？ | 至少 15 分鐘 | 01_設備維護手冊.pdf 第 2 頁 | 原生 PDF、語意檢索、頁碼引用 |
| 2 | 錯誤碼 E-4017 是什麼意思？ | 壓縮機壓力未平衡即嘗試啟動 | 手冊第 2、3 頁；Excel「錯誤碼對照」第 2 列 | 識別字精確匹配（hyphen）、跨檔案來源 |
| 3 | COOLANT_LEVEL_LOW 發生時系統會做什麼？ | 同步寫入維修系統並自動建立工單 | 手冊第 3 頁 | 底線識別字 BM25 |
| 4 | 關閉工單要呼叫哪個 API？ | /MNT/WorkOrder/Close | 手冊第 5 頁 | API 路徑識別字 |
| 5 | 查詢機台即時狀態的 API 完整路徑是什麼？ | /MNT/Device/Status?deviceId=HX500-0042 | 手冊第 5 頁 | API query string |
| 6 | v2.4.1 修正了什麼問題？何時發布？ | 低溫環境下 E-6230 誤報；2026-09-22 | 手冊第 5 頁 | 版本號、日期識別字 |
| 7 | 閘道每天幾點同步資料？ | 02:30 | 手冊第 5 頁 | 時間識別字 |
| 8 | HX-500 機台本體保固幾個月？壓縮機呢？ | 本體 18 個月；壓縮機合計 36 個月 | 02_保固條款_掃描版.pdf 第 1 頁 | 掃描 PDF → OCR |
| 9 | 使用非原廠冷卻液造成的損壞有保固嗎？ | 不在保固範圍 | 保固條款第 2 頁 | OCR 第 2 頁、否定條件 |
| 10 | 2026 年哪一季故障件數最多？幾件？ | Q3，23 件 | 03_季度巡檢報告.pdf 第 1 頁（視覺分析） | 數值只在圖表中 → VLM |
| 11 | 巡檢報告建議把過濾網更換週期改成多少？ | 由 2,000 小時縮短為 1,500 小時 | 巡檢報告第 1 頁 | 同頁文字 + 圖片混合 |
| 12 | 告警截圖中的機台編號與錯誤碼是什麼？當時流量多少？ | HX500-0042、E-5102、11.4 L/min | 04_告警畫面截圖.png | PNG OCR / VLM |
| 13 | 料號 PN-7720 的單價是多少？報價單號是？ | 1,850 元；QT-2026-1188 | 05_零件報價單.jpg | JPG 表格 OCR |
| 14 | 報價單含稅總計多少？ | 24,360 元 | 05_零件報價單.jpg | 表格外數值 |
| 15 | 工單 WO-20261104-017 由誰處理？處理結果？ | 王雅婷；更換過濾網後流量恢復至 21.3 L/min | Excel「維修工單」第 22 列 | Excel 列號引用、精確代號 |
| 16 | 工單 WO-20261104-017 的工單費用是多少？ | 應回答無可用計算值（公式未快取），不可自行計算 | Excel「維修工單」第 22 列 H 欄 | 無快取公式標記 |
| 17 | 錯誤碼 E-4020 屬於哪個類別？ | 合併儲存格只讀左上角，A3 為空；正確行為是不臆測或標示類別未知 | Excel「錯誤碼對照」第 3 列 | 合併儲存格行為 |
| 18 | 過濾網庫存低於多少需要請購？ | 10 片 | Excel「內部備註」（隱藏工作表）第 2 列 | 隱藏工作表仍被索引 |
| 19 | 機台 HX500-0044 的韌體版本與啟用日期？ | v2.3.0；2025-05-15 | Excel「設備清單」第 5 列 | Excel 設備查找 |
| 20 | 文件中有提到退貨退款政策嗎？ | 應回答文件中找不到相關資訊 | — | 無答案時不幻覺 |
| 21 | 銘牌上的機台序號與冷媒充填量？ | HX5B-2025-00731；R-410A 4.2 kg | 07_設備銘牌照片.jpeg | .jpeg 副檔名、傾斜模糊照片 OCR |
| 22 | 拆卸前要執行什麼安全程序？鑰匙由誰保管？ | 上鎖掛牌；作業人員本人保管 | 08_年度大保養SOP.pdf 第 1 頁 | 長文字切分後的第 1 個 Chunk |
| 23 | 用過的吸液棉要丟到哪裡？ | 紅色廢棄物桶，不得與一般垃圾混合 | 08 第 1 頁 | 句子被切在 Chunk 邊界，需靠 overlap／第 2 個 Chunk |
| 24 | 壓縮機皮帶下沉量的標準範圍？ | 8 至 12 毫米 | 08 第 2 頁 | 長頁面中段內容 |
| 25 | 大保養驗收時冷卻水流量最低要多少？紀錄表保存幾年？ | 不低於 20 L/min；5 年 | 08 第 2 頁 | 驗收段落橫跨兩個 Chunk（overlap 區） |
| 26 | 哪一支 TS-08 感測器校正不合格？誤差多少？ | TS-08 #02，-0.6 度 | 08 第 3 頁（OCR）；09「異常事件」第 4 列 | 同檔 OCR 頁、跨 PDF/Excel |
| 27 | 2026-11-17 是誰值班？當天發生什麼事？ | 林志明；發生 E-5102 並更換過濾網 | 09「運轉日誌」第 18 列 | Excel 多 Chunk 打包後的中段列 |
| 28 | INC-2026-047 最終如何處置？ | 更換過濾網並加裝前置軟水器，每週抽驗水質，連續四週低於 120 ppm 後恢復 | 09「異常事件」第 3 列 | 超長單列 oversized Chunk 的尾端內容 |
| 29 | 2026-11-08 的斷電持續多久？ | 3 秒電壓驟降 | 09「異常事件」第 2 列 | 小型工作表不與其他工作表合併 |

## 建庫時應觀察的現象

- 「空白工作表」應顯示為略過；Excel 統計中無快取公式數應為 21（維修工單 H2:H22）。
- 02_保固條款_掃描版.pdf 兩頁的解析方式應為 OCR。
- 啟用 VLM（`VLM_MODE=auto`）時，03 第 1 頁（含內嵌圖片）、04、05 應產生 Visual Chunk；
  03 第 2 頁為純文字，不應送 VLM。關閉 VLM 時第 10 題預期答不出精確數字。
- 07_設備銘牌照片.jpeg 應被接受並以 OCR 解析（驗證 `.jpeg` 與 `.jpg` 都支援）。
- 08 第 3 頁原生文字只有 9 字（低於 `OCR_MIN_TEXT_CHARS=30`），應改走 OCR；第 1、2 頁維持原生文字。

## 切分預期（預設 CHUNK_SIZE=500、CHUNK_OVERLAP=80）

| 檔案 | 位置 | 預期 Chunk | 說明 |
| --- | --- | --- | --- |
| 01_設備維護手冊.pdf | 每頁 | 各 1 個 | 每頁 233–384 字，未達 500 不切 |
| 08_年度大保養SOP.pdf | 第 1 頁（568 字） | 2 個（start_index 0、418） | 第 2 個 Chunk 從「觸碰前須以紅外線溫度計確認」附近開始，與第 1 個重疊 |
| 08_年度大保養SOP.pdf | 第 2 頁（638 字） | 2 個（start_index 0、404） | 「驗收標準」段落起點落在重疊區 |
| 08_年度大保養SOP.pdf | 第 3 頁 | 依 OCR 結果，通常 1 個 | OCR 頁 |
| 09_運轉日誌與異常事件.xlsx | 運轉日誌 2–31 列 | 6 個：2–6、7–11、12–16、17–21、22–26、27–31 | 不拆單列、無 overlap |
| 09_運轉日誌與異常事件.xlsx | 異常事件 | 3 個：第 2 列、第 3 列（oversized，546 字）、第 4 列 | 第 3 列單獨超過 500 字成為 oversized Chunk，前後列不併入 |

PDF 原生文字在每個視覺換行處都有 `\n`，因此實際切點多落在換行而非句號；
中文標點分隔符主要作用於 VLM 描述等較少換行的文字。

## 失敗情境（另行測試）

- 同批次上傳兩份檔名只差大小寫的檔案（例如複製一份改名為 `06_設備與工單清單.XLSX`）應整批拒絕。
- 上傳 `tests/fixtures/excel/failure_*.xlsx` 應建庫失敗並保留舊索引。
"""


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    builders = [
        ("01_設備維護手冊.pdf", build_manual),
        ("02_保固條款_掃描版.pdf", build_scanned_warranty),
        ("03_季度巡檢報告.pdf", build_inspection_report),
        ("04_告警畫面截圖.png", build_alert_screenshot),
        ("05_零件報價單.jpg", build_quote_image),
        ("06_設備與工單清單.xlsx", build_workbook),
        ("07_設備銘牌照片.jpeg", build_nameplate_photo),
        ("08_年度大保養SOP.pdf", build_long_sop),
        ("09_運轉日誌與異常事件.xlsx", build_excel_packing_workbook),
    ]
    for name, builder in builders:
        builder(OUTPUT_DIR / name)
        print(f"已產生：{OUTPUT_DIR / name}")
    (OUTPUT_DIR / "測試問題集.md").write_text(QUESTION_SET, encoding="utf-8")
    print(f"已產生：{OUTPUT_DIR / '測試問題集.md'}")


if __name__ == "__main__":
    main()
