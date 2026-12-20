#!/usr/bin/env python3
"""
觀音區地方知識 — 四組爬蟲資料整合與清洗腳本

功能：
1. 讀取 webfetch_database 四組原始資料：
   - A 組、B 組、C 組：output/index.jsonl
   - D 組（從 Git 分支 origin/D 救回被 PR #9 覆蓋的 21 筆完整紀錄）＋ output/knowledge_D.jsonl
   - 失敗／無法存取紀錄：從 Git commit f442364 還原與觀音區相關的真實爬取失敗與受限紀錄（據實記錄，不虛構）
   - 影片字幕與代表畫面：解析 output/videos/*.vtt、*.md 與代表畫面圖檔
2. 執行標準化與清洗：
   - 地理範圍過濾（移除五股觀音坑溪、大溪老街、經濟部總局/臺北分局、農業易遊網他區等非觀音區頁面）
   - 雜訊移除（網站導覽、隱私權政策、登入頁、空頁／極短雜訊、無關觀音的全國性轉知公文、分頁列表）
   - 網址與正文去重（含 URL-encoding 正規化去重與甘泉寺雙路徑去重）
   - 欄位統一、文字空白與無障礙導覽字串清理、日期格式統一（民國年/西元年 → YYYY-MM-DD）、空字串轉 NULL
   - 圖片路徑與圖說清理（統一 images/ 路徑、過濾無效檔案、空白圖說轉 NULL、去重）
   - 階層式主題分類（categories 兩層分類）
3. 產出純清洗資料（皆位於 cleaned_data/）：
   - csv/*.csv               7 份標準化 UTF-8 CSV（分類、文件、圖片、字幕、代表畫面、關鍵字、關聯）
   - cleaned_documents.jsonl 統一格式後的總覽 JSONL
   - removed_records_log.csv 每筆遭過濾資料的稽核紀錄
   - cleaning_report.md      清洗前後對照報告（供影片與 PDF 使用）
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import unquote

OUT_DIR = Path(__file__).resolve().parent
WEB_DIR = OUT_DIR.parent
CSV_DIR = OUT_DIR / "csv"

# ---------------------------------------------------------------------------
# 1. 階層式分類定義（5 大分類 + 9 次分類 = 14 筆，支援 Self Join 上下層查詢）
# ---------------------------------------------------------------------------
CATEGORIES: list[dict[str, Any]] = [
    # 頂層大分類 (parent_category_id = NULL)
    {"category_id": 1, "category_name": "自然生態與景觀", "parent_category_id": None, "category_desc": "觀音區海岸沙丘、藻礁生態、溪流埤塘與季節花海等自然景觀資料"},
    {"category_id": 2, "category_name": "歷史文化與宗教", "parent_category_id": None, "category_desc": "觀音區地名沿革、石門水庫移民史、客家文化、古蹟與宗教信仰資料"},
    {"category_id": 3, "category_name": "地方產業與設施", "parent_category_id": None, "category_desc": "觀音產業園區、大潭發電廠、休閒農業與蓮花產業等地方經濟設施資料"},
    {"category_id": 4, "category_name": "觀光遊憩與飲食", "parent_category_id": None, "category_desc": "觀音區旅遊景點介紹、一日遊行程、影音導覽與在地美食餐廳資料"},
    {"category_id": 5, "category_name": "區政與公共服務", "parent_category_id": None, "category_desc": "觀音區公所、戶政事務所等地方行政概況與公共服務資訊"},
    # 次分類 (parent_category_id 指向大分類)
    {"category_id": 11, "category_name": "海岸沙丘與藻礁", "parent_category_id": 1, "category_desc": "草漯沙丘地質公園、觀新藻礁保護區、觀音濱海與領海基點"},
    {"category_id": 12, "category_name": "溪流埤塘與花海", "parent_category_id": 1, "category_desc": "大堀溪水系、白千層林道、鐵炮百合花海與埤塘生態"},
    {"category_id": 21, "category_name": "地方沿革與移民史", "parent_category_id": 2, "category_desc": "觀音區歷史沿革、石門水庫遷村移民新村、卡拉社原民與客庄歷史"},
    {"category_id": 22, "category_name": "宗教信仰與古蹟", "parent_category_id": 2, "category_desc": "石觀音甘泉寺信仰、國定古蹟白沙岬燈塔與歷史建築"},
    {"category_id": 31, "category_name": "工業園區與能源", "parent_category_id": 3, "category_desc": "經濟部觀音產業園區、園區廠商、環保公衛與大潭發電廠"},
    {"category_id": 32, "category_name": "休閒農業與蓮花產業", "parent_category_id": 3, "category_desc": "蓮花園休閒農業區、蓮荷園、大王蓮體驗與在地農場"},
    {"category_id": 41, "category_name": "綜合景點與一日遊", "parent_category_id": 4, "category_desc": "崙坪文化地景園區、龍貓公車站、飛機打卡點與綜合旅遊影音"},
    {"category_id": 42, "category_name": "在地美食與景觀餐廳", "parent_category_id": 4, "category_desc": "觀音區特色餐廳、客家美食與在地小吃"},
    {"category_id": 51, "category_name": "行政概況與戶政資訊", "parent_category_id": 5, "category_desc": "觀音區行政區域、地理位置、戶政沿革與地方公部門資訊"},
]

# ---------------------------------------------------------------------------
# 2. 影片代表畫面中繼資料（依 output/videos/ 實際圖檔與 VTT 字幕核對，無時間軸者為 NULL）
# ---------------------------------------------------------------------------
VIDEO_FRAMES_META: dict[str, list[dict[str, Any]]] = {
    "page_026": [
        {"file": "videos/page_026_thumbnail_01.jpg", "frame_type": "影片縮圖", "time_point": None, "desc": "影片封面縮圖：桃園觀音區西海岸草漯沙丘、白沙岬燈塔與飛機探訪主題封面"},
        {"file": "videos/page_026_thumbnail_02.png", "frame_type": "代表畫面截圖", "time_point": "00:10:17", "desc": "崙坪文化地景園區：日治時期觀音崙坪受信所紅磚建築遺跡導覽畫面"},
        {"file": "videos/page_026_thumbnail_03.png", "frame_type": "代表畫面截圖", "time_point": "00:16:58", "desc": "觀音龍貓公車站：和美幼兒園旁彩繪外牆與造型郵筒打卡景點"},
        {"file": "videos/page_026_thumbnail_04.png", "frame_type": "代表畫面截圖", "time_point": "00:25:19", "desc": "國定古蹟白沙岬燈塔：純白磚造燈塔外觀與百年法國進口燈具介紹"},
    ],
    "page_027": [
        {"file": "videos/page_027_thumbnail_01.jpg", "frame_type": "影片縮圖", "time_point": None, "desc": "短影片封面縮圖：桃園觀音一日遊百合花海、綠色隧道與百年燈塔"},
        {"file": "videos/page_027_thumbnail_02.png", "frame_type": "代表畫面截圖", "time_point": "00:00:05", "desc": "白千層鐵炮百合花園：盛開的純白鐵炮百合花海與賞花遊客"},
        {"file": "videos/page_027_thumbnail_03.png", "frame_type": "代表畫面截圖", "time_point": "00:00:13", "desc": "崙坪文化地景園區：大草坪與仿生木構造龜殼劇場外觀"},
        {"file": "videos/page_027_thumbnail_04.png", "frame_type": "代表畫面截圖", "time_point": "00:00:16", "desc": "白沙岬燈塔：藍天下的白色燈塔塔身仰視特寫"},
    ],
    "page_030": [
        {"file": "videos/page_030_thumbnail_01.jpg", "frame_type": "影片縮圖", "time_point": None, "desc": "華視新聞雜誌封面縮圖：歷史那一刻石門水庫遷村故事"},
        {"file": "videos/page_030_thumbnail_02.png", "frame_type": "代表畫面截圖", "time_point": None, "desc": "石門水庫遷村計畫路線圖：標示 278 戶遷往觀音草漯、大潭、樹林、大崙尾等移民新村"},
        {"file": "videos/page_030_thumbnail_03.png", "frame_type": "代表畫面截圖", "time_point": None, "desc": "觀音沿海沙丘防風林與風力發電機：記錄移民遷村後的濱海故土風貌"},
    ],
    "page_032": [
        {"file": "videos/page_032_thumbnail_01.jpg", "frame_type": "影片縮圖", "time_point": None, "desc": "影片封面縮圖：桃園觀音一日遊景點串聯介紹"},
        {"file": "videos/page_032_thumbnail_02.png", "frame_type": "代表畫面截圖", "time_point": None, "desc": "觀音甘泉寺正殿內部：光明燈柱、香爐與信眾參拜實景"},
        {"file": "videos/page_032_thumbnail_03.png", "frame_type": "代表畫面截圖", "time_point": None, "desc": "觀音草漯沙丘夕陽：沙紋地形、海岸夕照與白色風力發電機"},
    ],
    "page_033": [
        {"file": "videos/page_033_thumbnail_01.jpg", "frame_type": "影片縮圖", "time_point": None, "desc": "影片封面縮圖：桃園觀音小城鎮自行車旅遊與大王蓮挑戰"},
        {"file": "videos/page_033_thumbnail_02.png", "frame_type": "代表畫面截圖", "time_point": None, "desc": "觀音區埤塘與農田空拍景觀：呈現客家先民開墾的埤塘水景地貌"},
        {"file": "videos/page_033_thumbnail_03.png", "frame_type": "代表畫面截圖", "time_point": None, "desc": "觀音蓮荷園休閒農場入口：園區紅磚建築與售票入園資訊"},
    ],
}

# 雜訊標題關鍵字（用於過濾 C 組網站公版導覽／隱私政策／行政表單）
NOISE_TITLE_KEYWORDS = [
    "網站導覽", "網站地圖", "隱私權政策", "網站安全政策", "網站資料開放宣告",
    "RSS", "會員登入", "表單文件下載", "書表下載", "網路資源", "跨機關通報",
    "等待人數", "線上取號", "志工園地", "組織架構", "主管介紹", "聯絡我們",
    "訊息公告", "活動花絮", "藝文廊區", "業務資訊", "統計資訊", "新住民專區",
    "門牌專區", "便民服務", "常用服務", "線上申辦", "首次申辦護照", "戶政收費標準",
]

# 非觀音區地理範圍排除清單（A 組已於報告中查核確認為新北市五股區水系）
OUT_OF_SCOPE_IDS = {
    "page_015": "地理範圍不符：觀音坑溪位於新北市五股區，非桃園市觀音區",
    "page_015_ext_01": "地理範圍不符：淡水河（由五股觀音坑溪延伸）非桃園市觀音區",
    "page_015_ext_02": "地理範圍不符：觀音山位於新北市五股／八里區，非桃園市觀音區",
    "page_005_ext_05": "非觀音專屬內容：中央氣象署全國通用潮汐預報說明頁，正文未提及觀音區",
}

# ---------------------------------------------------------------------------
# 工具函數
# ---------------------------------------------------------------------------
def git_show_jsonl(ref_path: str) -> list[dict[str, Any]]:
    out = subprocess.check_output(["git", "-C", str(WEB_DIR), "show", ref_path], text=True)
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def clean_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def clean_content_text(text: str | None) -> str | None:
    if not text:
        return None
    # 移除常見無障礙導覽與雜訊前綴
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cleaned_lines: list[str] = []
    skip_exact = {":::", "跳到主要內容區塊", "回首頁", "加入收藏", "友善列印", "分享", "字級", "小", "中", "大"}
    for line in lines:
        s = re.sub(r"[ \t\u3000]+", " ", line).strip()
        if not s or s in skip_exact:
            continue
        cleaned_lines.append(s)
    result = "\n".join(cleaned_lines).strip()
    # 移除開頭殘留的「目前位置： 首頁 > ...」麵包屑
    result = re.sub(r"^目前位置：\s*首頁\s*>\s*[^\n]+\n?", "", result).strip()
    return result if result else None


def normalize_datetime(dt_str: str | None) -> str | None:
    if not dt_str:
        return None
    s = dt_str.strip()
    if not s:
        return None
    # ISO 8601 e.g. 2026-11-02T15:46:05+08:00
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}:\d{2}:\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}"
    m2 = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", s)
    if m2:
        return f"{m2.group(1)}-{m2.group(2)}-{m2.group(3)} 00:00:00"
    return None


def normalize_date(val: str | None, content_fallback: str | None = None) -> str | None:
    candidates = []
    if val:
        candidates.append(str(val).strip())
    if content_fallback:
        # 嘗試從內文前 300 字抓西元或民國日期
        head = content_fallback[:300]
        for pat in [
            r"更新日期\s*[:：]?\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2})",
            r"日期\s*[:：]\s*(\d{2,3}[-/]\d{1,2}[-/]\d{1,2})",
            r"^(\d{4}/\d{1,2}/\d{1,2})",
        ]:
            m = re.search(pat, head, re.MULTILINE)
            if m:
                candidates.append(m.group(1))
    for s in candidates:
        if not s:
            continue
        # 西元 YYYY-MM-DD or YYYY/MM/DD
        m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1990 <= y <= 2030 and 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        # 民國 YYY-MM-DD or YYY/MM/DD
        m_roc = re.match(r"^(\d{2,3})[-/](\d{1,2})[-/](\d{1,2})", s)
        if m_roc:
            y = int(m_roc.group(1)) + 1911
            mo, d = int(m_roc.group(2)), int(m_roc.group(3))
            if 1990 <= y <= 2030 and 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
    return None


def normalize_url_key(url: str) -> str:
    return unquote(url.strip()).rstrip("/").lower()


def improve_title(doc_id: str, raw_title: str, url: str, content: str | None) -> str:
    title = re.sub(r"\s+", " ", (raw_title or "")).strip()
    u_dec = unquote(url)
    # 甘泉寺許多頁面的 <title> 都是「觀音甘泉寺」，補上路徑語意讓標題可辨識
    if title == "觀音甘泉寺" and "ganquan-temple.org.tw" in u_dec:
        slug = u_dec.rstrip("/").split("/")[-1]
        slug_map = {
            "aboutus": "關於我們與沿革",
            "history": "關於我們與沿革",
            "annual-events-calendar": "年度慶典行事曆",
            "about-ganquan-temple": "媒體報導：認識甘泉寺",
        }
        suffix = slug_map.get(slug, slug)
        if suffix and suffix != "ganquan-temple.org.tw":
            return f"觀音甘泉寺－{suffix}"
    # 觀音產業園區廠商名錄每頁標題都相同，補上第一行公司名稱
    if title.startswith("廠商名錄") and "factory.do?method=goContent" in u_dec and content:
        first_line = content.split("\n")[0].strip()
        if first_line and len(first_line) <= 40:
            return f"觀音產業園區廠商名錄－{first_line}"
    # 觀音產業園區常見問答集／公佈欄／活動訊息個別內容頁補上摘要標題
    if "bip.gov.tw/iphw/kuangin/" in u_dec and content:
        if "tbfaq.do?method=info" in u_dec:
            lines = [ln for ln in content.split("\n") if ln not in ("問題", "回覆")]
            if lines:
                return f"觀音產業園區常見問答－{lines[0][:28]}"
        if "bulletin.do?method=goContent" in u_dec:
            lines = [ln for ln in content.split("\n") if not re.match(r"^\d{4}/\d{2}/\d{2}$", ln)]
            if lines:
                return f"觀音產業園區公告－{lines[0][:28]}"
        if "activity.do?method=goContent" in u_dec:
            lines = [ln for ln in content.split("\n") if not re.match(r"^\d{4}/\d{2}/\d{2}$", ln)]
            if lines:
                return f"觀音產業園區活動－{lines[0][:28]}"
        if "entreg.do?method=goContent" in u_dec:
            lines = [ln for ln in content.split("\n") if not re.match(r"^\d{4}/\d{2}/\d{2}$", ln)]
            if lines:
                return f"觀音產業園區入區規定－{lines[0][:28]}"
    # 戶政事務所短標題補上機關前綴（避免與甘泉寺「最新消息」撞名）
    if "guanyin-hro.tycg.gov.tw" in u_dec and title and not title.startswith("桃園市觀音區戶政事務所"):
        return f"桃園市觀音區戶政事務所－{title}"
    if "ganquan-temple.org.tw" in u_dec and title == "最新消息":
        return "觀音甘泉寺－最新消息"
    # 失敗記錄若無標題或標題本身就是網址，則依 URL 推導清楚語意
    if not title or title.startswith("http") or title.startswith("(http"):
        if "maps.google.com" in u_dec:
            q = unquote(u_dec.split("?q=")[-1])
            return f"觀音產業園區廠商地圖連結（無法存取）－{q[:35]}"
        if "ganquan-temple.org.tw" in u_dec:
            return f"觀音甘泉寺頁面（無法存取）－{u_dec.split('/')[-1]}"
        if "kuangin" in u_dec:
            return f"經濟部觀音產業園區資源（無法存取）－{u_dec.split('/')[-1][:30]}"
        if "household.tycg.gov.tw" in u_dec:
            return "桃園市戶政資訊網（連線失敗）"
        if "ezgo.ardswc.gov.tw" in u_dec:
            return "蓮花園休閒農業區－農業易遊網（網址格式錯誤）"
        return f"未命名來源（{doc_id}）"
    return title[:250]


def classify_document(doc_id: str, title: str, url: str, doc_type: str, content: str | None, d_topic: str | None = None) -> int:
    """依主題階層分類規則指派次分類 category_id（11~51）。"""
    u = url.lower()

    # 1. 綜合多景點一日遊／懶人包／綜合旅遊影片優先歸類於 41（避免因標題順帶提及燈塔／甘泉寺而誤歸單一古蹟）
    if any(k in title for k in ["一日遊", "玩樂懶人包", "半日遊", "秘境景點", "桃園觀音區探訪", "崙坪", "巨大飛機"]):
        if "百合花海" in title:
            return 12  # 溪流埤塘與花海
        if "石觀音甘泉寺" in title:
            return 22  # 專篇介紹甘泉寺，歸於宗教信仰與古蹟
        return 41  # 綜合景點與一日遊
    if "濱海遊憩區" in title or "草漯沙丘" in title or "藻礁" in title or "領海基點" in title or "親自然" in title:
        return 11  # 海岸沙丘與藻礁
    if "大堀溪" in title or "河川管理" in title or "百合" in title or "白千層" in title:
        return 12  # 溪流埤塘與花海
    if "ganquan-temple.org.tw" in u or "甘泉寺" in title or "白沙岬" in title or "白沙岬灯塔" in title:
        return 22  # 宗教信仰與古蹟
    if "bip.gov.tw/iphw/kuangin" in u or "大潭發電廠" in title or "大潭火力發電廠" in title or "台電月刊" in title or "maps.google.com" in u:
        return 31  # 工業園區與能源
    if "guanyin-hro.tycg.gov.tw" in u or "household.tycg.gov.tw" in u:
        if "歷史沿革" in title:
            return 21  # 地方沿革與移民史
        return 51  # 行政概況與戶政資訊
    if "觀音區公所" in title and "沿革" in title:
        return 21
    if "石門水庫" in title or "移民" in title or "原住民族文獻" in title or "卡拉社" in title or "客庄" in title or doc_id == "page_001":
        return 21  # 地方沿革與移民史
    if "ezgo.ardswc.gov.tw" in u or "蓮花園" in title or "蓮花" in title or "蓮荷園" in title or "大王蓮" in title or "最強農場" in title or "最夯農場" in title:
        return 32  # 休閒農業與蓮花產業
    if "樹園子" in title or "來來牛家莊" in title or d_topic == "美食飲食":
        return 42  # 在地美食與景觀餐廳
    return 41


def classify_data_nature(url: str, source_name: str | None, doc_type: str) -> str:
    u = url.lower()
    if doc_type == "影片":
        return "影音頻道"
    if any(dom in u for dom in [".gov.tw", "tcmb.culture.tw", "ganquan-temple.org.tw", "taipower.com.tw", "maps.google.com"]):
        return "官方與機構"
    if "wikipedia.org" in u or "ihc.cip.gov.tw" in u or "waytogo.cc" in u:
        return "百科與文獻"
    return "媒體與部落格"


def normalize_source_name(source_name: str | None, url: str) -> str | None:
    u = url.lower()
    if "bip.gov.tw/iphw/kuangin" in u:
        return "經濟部觀音產業園區服務中心"
    if "ganquan-temple.org.tw" in u:
        return "觀音甘泉寺官方網站"
    if "guanyin-hro.tycg.gov.tw" in u:
        return "桃園市觀音區戶政事務所"
    if "household.tycg.gov.tw" in u:
        return "桃園市戶政資訊網"
    if "ezgo.ardswc.gov.tw" in u:
        return "農業易遊網"
    if "maps.google.com" in u:
        return "Google Maps"
    return clean_str(source_name)


def parse_vtt(vtt_path: Path) -> list[dict[str, Any]]:
    text = vtt_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(\d{2}:\d{2}:\d{2})\.\d{3}\s*-->\s*(\d{2}:\d{2}:\d{2})\.\d{3}[^\n]*\n(.*?)(?=\n\n|\Z)",
        re.DOTALL,
    )
    segs: list[dict[str, Any]] = []
    for idx, m in enumerate(pattern.finditer(text), 1):
        start_hms, end_hms, body = m.group(1), m.group(2), m.group(3)
        # 去除 VTT 標籤與多餘空白
        clean_body = re.sub(r"<[^>]+>", "", body)
        clean_body = " ".join(ln.strip() for ln in clean_body.splitlines() if ln.strip())
        if not clean_body:
            continue
        h, mi, s = map(int, start_hms.split(":"))
        start_sec = h * 3600 + mi * 60 + s
        segs.append({
            "seq_no": idx,
            "start_time": start_hms,
            "end_time": end_hms,
            "start_sec": start_sec,
            "subtitle_text": clean_body,
            "subtitle_source": "YouTube公開字幕",
        })
    return segs


def parse_whisper_md(md_path: Path) -> list[dict[str, Any]]:
    text = md_path.read_text(encoding="utf-8")
    if "## 字幕或逐字稿" not in text:
        return []
    body = text.split("## 字幕或逐字稿", 1)[1]
    if "## 未取得項目" in body:
        body = body.split("## 未取得項目", 1)[0]
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    segs: list[dict[str, Any]] = []
    seq = 0
    for p in paragraphs:
        # 跳過括號內的說明行
        if p.startswith("（未取得公開字幕"):
            continue
        seq += 1
        segs.append({
            "seq_no": seq,
            "start_time": None,
            "end_time": None,
            "start_sec": None,
            "subtitle_text": re.sub(r"\s+", " ", p),
            "subtitle_source": "Whisper語音辨識",
        })
    return segs


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    CSV_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 載入原始資料
    main_rows = [
        json.loads(line)
        for line in (WEB_DIR / "output/index.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    d_origin_rows = [
        r for r in git_show_jsonl("origin/D:output/index.jsonl")
        if r.get("assigned_member") == "D"
    ]
    kd_map = {
        r["id"]: r
        for r in (
            json.loads(line)
            for line in (WEB_DIR / "output/knowledge_D.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }
    f4_rows = git_show_jsonl("f442364:output/index.jsonl")

    # 區分四組原始筆數（用於清洗前後對照）
    a_raw = [r for r in main_rows if r.get("member") == "A" or not r.get("assigned_member")]
    b_raw = [r for r in main_rows if r.get("assigned_member") == "B"]
    c_raw_main = [r for r in main_rows if r.get("assigned_member") == "C"]
    c_raw_fail_all = [r for r in f4_rows if r.get("crawl_status") in ("failed", "unavailable")]
    # 挑出與觀音區相關的真實失敗／受限紀錄
    c_raw_fail_guanyin = [
        r for r in c_raw_fail_all
        if any(
            k in unquote(r.get("source_url") or "")
            for k in ["kuangin", "ganquan-temple", "guanyin-hro", "household.tycg.gov.tw", "ezgo.ardswc.gov.tw/zh-tw/leisure-area/1529", "觀音"]
        )
    ]

    raw_counts = {
        "A": len(a_raw),
        "B": len(b_raw),
        "C_main_success": len(c_raw_main),
        "C_git_failed_unavailable_guanyin": len(c_raw_fail_guanyin),
        "D_recovered_from_git": len(d_origin_rows),
        "total_input_pool": len(a_raw) + len(b_raw) + len(c_raw_main) + len(c_raw_fail_guanyin) + len(d_origin_rows),
    }

    # 開始清洗與去重
    removed_log: list[dict[str, Any]] = []
    removed_reasons = Counter()
    cleaned_docs: list[dict[str, Any]] = []
    seen_url_keys: set[str] = set()
    seen_content_hashes: set[str] = set()
    seen_ganquan_slugs: set[str] = set()

    # 統一處理順序：A -> B -> D -> C(success) -> C(failed/unavailable)
    ordered_pool: list[tuple[str, dict[str, Any]]] = (
        [("A", r) for r in a_raw]
        + [("B", r) for r in b_raw]
        + [("D", r) for r in d_origin_rows]
        + [("C", r) for r in c_raw_main]
        + [("C_fail", r) for r in c_raw_fail_guanyin]
    )

    raw_images_by_doc: dict[str, list[dict[str, Any]]] = {}
    raw_keywords_by_doc: dict[str, list[str]] = {}
    kept_counts_by_batch = Counter()
    existing_image_files = set(os.listdir(WEB_DIR / "output/images"))

    # 記錄空白字串轉 NULL 與日期正規化統計
    stats = Counter()

    for batch, r in ordered_pool:
        doc_id = str(r["id"]).strip()
        raw_url = (r.get("final_url") or r.get("source_url") or "").strip()
        source_url = (r.get("source_url") or raw_url).strip()
        url_key = normalize_url_key(raw_url or source_url)
        raw_title = (r.get("title") or "").strip()
        raw_content = r.get("content") or ""
        crawl_status = (r.get("crawl_status") or "success").strip()
        if crawl_status not in ("success", "failed", "unavailable"):
            crawl_status = "failed"

        # --- 規則 1：明確非觀音區地理範圍排除（A 組五股觀音坑溪、B 組通用潮汐頁）---
        if doc_id in OUT_OF_SCOPE_IDS:
            reason = OUT_OF_SCOPE_IDS[doc_id]
            removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
            removed_reasons[reason.split("：")[0]] += 1
            continue

        # --- 規則 2：C 組成功頁面之主題與雜訊過濾 ---
        if batch == "C":
            if "bip.gov.tw" in raw_url and "iphw/kuangin" not in raw_url:
                reason = "非觀音分站（經濟部產業園區總局／臺北分局）"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            if "ezgo.ardswc.gov.tw" in raw_url and "/leisure-area/1529" not in raw_url:
                reason = "非觀音頁面（農業易遊網他區／導覽頁）"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            if "travel.tycg.gov.tw/zh-tw/travel/attraction/414" in raw_url:
                reason = "地理範圍不符（桃園大溪老街）"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            if "access.line.me" in raw_url:
                reason = "登入雜訊頁（LINE 登入）"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            if "bulletin.do?method=list&page=" in raw_url:
                reason = "分頁列表重複頁（公佈欄分頁）"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            if len(raw_content.strip()) < 60:
                reason = "空頁或極短雜訊（正文不足 60 字）"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            if any(kw in raw_title for kw in NOISE_TITLE_KEYWORDS) or "/service/" in unquote(raw_url) or "/sitemap" in unquote(raw_url):
                reason = "網站導覽／隱私政策／行政表單雜訊"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            if "bip.gov.tw/iphw/kuangin/bulletin.do?method=goContent" in raw_url and "觀音" not in raw_content:
                reason = "工業區全國性轉知公文（與觀音在地無關）"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            # 甘泉寺雙路徑 (/news/data/<slug> 與 /news/媒體報導/<slug>) 去重
            if "ganquan-temple.org.tw" in raw_url:
                slug = unquote(raw_url).rstrip("/").split("/")[-1].lower()
                if slug in seen_ganquan_slugs:
                    reason = "甘泉寺站內雙路徑重複頁面"
                    removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                    removed_reasons[reason] += 1
                    continue
                seen_ganquan_slugs.add(slug)

        # --- 規則 3：網址去重（含 URL-encoding 正規化）---
        if url_key in seen_url_keys:
            reason = "重複網址（跨組或 URL 編碼重複）"
            removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
            removed_reasons[reason] += 1
            continue

        # 清理正文
        cleaned_content = clean_content_text(raw_content) if crawl_status == "success" else None
        if crawl_status == "success" and cleaned_content:
            chash = hashlib.md5(cleaned_content[:300].encode("utf-8")).hexdigest()
            if batch == "C" and chash in seen_content_hashes:
                reason = "重複正文內容"
                removed_log.append({"doc_id": doc_id, "batch": batch, "title": raw_title, "source_url": source_url, "reason": reason})
                removed_reasons[reason] += 1
                continue
            seen_content_hashes.add(chash)

        seen_url_keys.add(url_key)

        # 欄位標準化
        raw_type = (r.get("type") or "web").lower()
        doc_type = "影片" if raw_type == "youtube" else "網頁"

        # source_kind 正規化（A 組延伸頁原本缺 source_kind）
        raw_sk = clean_str(r.get("source_kind"))
        if raw_sk in ("seed", "internal", "extra"):
            source_kind = raw_sk
        else:
            source_kind = "internal" if (raw_type == "article_ext" or clean_str(r.get("parent_id"))) else "seed"

        raw_parent = clean_str(r.get("parent_id"))
        if r.get("parent_id") == "":
            stats["empty_str_to_null"] += 1

        # 改善重複／空白標題
        final_title = improve_title(doc_id, raw_title, source_url, cleaned_content)
        if final_title != raw_title:
            stats["titles_normalized"] += 1

        # 日期正規化
        ts_field = r.get("timestamps")
        raw_pub = r.get("published_at")
        if not raw_pub and isinstance(ts_field, dict):
            raw_pub = ts_field.get("published")
        pub_date = normalize_date(raw_pub, cleaned_content)
        if pub_date:
            stats["published_dates_parsed"] += 1

        crawled_at = normalize_datetime(r.get("crawled_at")) or "2026-11-05 00:00:00"

        # 作者與來源名稱
        author = clean_str(r.get("author"))
        if not author and doc_type == "影片":
            author = clean_str(r.get("source_name"))
        source_name = normalize_source_name(r.get("source_name"), source_url)

        # 影片長度
        video_dur = int(r["duration"]) if doc_type == "影片" and r.get("duration") is not None else None

        # 失敗原因
        failure_reason = clean_str(r.get("failure_reason")) or clean_str(r.get("error"))
        if crawl_status == "success":
            failure_reason = None
            if r.get("failure_reason") == "" or r.get("error") == "":
                stats["empty_str_to_null"] += 1

        # 分類指派
        d_topic = kd_map.get(doc_id, {}).get("primary_topic")
        cat_id = classify_document(doc_id, final_title, source_url, doc_type, cleaned_content, d_topic)
        data_nature = classify_data_nature(source_url, source_name, doc_type)

        # 影片補齊正文（從 videos/<doc_id>.md 擷取描述，避免影片 content 雜亂或過短）
        if doc_type == "影片" and not cleaned_content:
            cleaned_content = clean_content_text(r.get("description"))

        doc_record = {
            "doc_id": doc_id,
            "category_id": cat_id,
            "doc_type": doc_type,
            "source_kind": source_kind,
            "parent_doc_id": raw_parent,  # 稍後檢查外來鍵存在性
            "title": final_title,
            "source_url": source_url[:500],
            "source_name": source_name,
            "author": author,
            "published_date": pub_date,
            "content": cleaned_content,
            "content_chars": len(cleaned_content) if cleaned_content else 0,
            "video_duration_sec": video_dur,
            "data_nature": data_nature,
            "crawl_status": crawl_status,
            "failure_reason": failure_reason[:500] if failure_reason else None,
            "crawled_at": crawled_at,
        }
        cleaned_docs.append(doc_record)
        kept_counts_by_batch[batch] += 1

        # 收集圖片（僅成功網頁）
        if crawl_status == "success" and doc_type == "網頁":
            raw_images_by_doc[doc_id] = r.get("images") or []

        # 收集關鍵字（整合 index.jsonl 與 knowledge_D.jsonl）
        kws = list(r.get("keywords") or [])
        if doc_id in kd_map:
            kws.extend(kd_map[doc_id].get("keywords") or [])
        raw_keywords_by_doc[doc_id] = kws

    # 修正 parent_doc_id 外來鍵參照（若父頁已被過濾或不存在，改為 NULL，避免 FK 錯誤）
    valid_doc_ids = {d["doc_id"] for d in cleaned_docs}
    for d in cleaned_docs:
        pid = d["parent_doc_id"]
        if pid and (pid not in valid_doc_ids or pid == d["doc_id"]):
            d["parent_doc_id"] = None
            stats["orphan_parent_set_null"] += 1

    # -----------------------------------------------------------------------
    # 3. 清洗圖片表 (images)
    # -----------------------------------------------------------------------
    cleaned_images: list[dict[str, Any]] = []
    img_id_counter = 0
    raw_image_total = 0
    dropped_image_reasons = Counter()

    for doc_id, imgs in raw_images_by_doc.items():
        seen_img_files: set[str] = set()
        for img in imgs:
            raw_image_total += 1
            if not isinstance(img, dict):
                dropped_image_reasons["非物件格式"] += 1
                continue
            raw_file = clean_str(img.get("file"))
            if not raw_file:
                dropped_image_reasons["缺少檔名"] += 1
                continue
            # 統一去掉 output/ 前綴
            norm_file = re.sub(r"^output/", "", raw_file)
            fname = os.path.basename(norm_file)
            if fname not in existing_image_files:
                dropped_image_reasons["磁碟查無對應圖檔"] += 1
                continue
            img_url = clean_str(img.get("source_url")) or clean_str(img.get("original_url"))
            # 排除網站公版圖示、Logo、無障礙標章與 Banner
            img_url_low = (img_url or "").lower()
            UI_NOISE_PATTERNS = [
                "aa2.0.png", "aplusaa.png", "egov.png", "logo.png", "top-icon",
                "phone-call", "/pin.png", "/clock.png", "/global.png", "/light.png",
                "title_line", "/banner/", "/theme-", "/_commons/images/",
            ]
            if any(p in img_url_low for p in UI_NOISE_PATTERNS):
                dropped_image_reasons["網站Logo/無障礙標章/介面圖示"] += 1
                continue
            if norm_file in seen_img_files:
                dropped_image_reasons["同文章重複圖片"] += 1
                continue
            seen_img_files.add(norm_file)

            raw_cap = clean_str(img.get("caption")) or clean_str(img.get("alt"))
            if raw_cap in (None, "", "（原網頁未提供圖說）", "圖片", "image"):
                cap = None
                stats["empty_str_to_null"] += 1
            else:
                cap = re.sub(r"\s+", " ", raw_cap)[:500]

            img_id_counter += 1
            cleaned_images.append({
                "image_id": img_id_counter,
                "doc_id": doc_id,
                "image_file": f"images/{fname}",
                "image_url": img_url[:800] if img_url else None,
                "caption": cap,
            })

    # -----------------------------------------------------------------------
    # 4. 清洗影片字幕表 (subtitles) 與代表畫面表 (frames)
    # -----------------------------------------------------------------------
    cleaned_subtitles: list[dict[str, Any]] = []
    seg_id_counter = 0
    vdir = WEB_DIR / "output/videos"

    for d in cleaned_docs:
        if d["doc_type"] != "影片":
            continue
        did = d["doc_id"]
        # 優先讀中文 VTT 字幕
        vtt_candidates = [vdir / f"{did}.zh-TW.vtt", vdir / f"{did}.zh-Hant.vtt"]
        vtt_file = next((p for p in vtt_candidates if p.exists()), None)
        if vtt_file:
            segs = parse_vtt(vtt_file)
        else:
            md_file = vdir / f"{did}.md"
            segs = parse_whisper_md(md_file) if md_file.exists() else []
        for s in segs:
            seg_id_counter += 1
            cleaned_subtitles.append({
                "seg_id": seg_id_counter,
                "doc_id": did,
                "seq_no": s["seq_no"],
                "start_time": s["start_time"],
                "end_time": s["end_time"],
                "start_sec": s["start_sec"],
                "subtitle_text": s["subtitle_text"],
                "subtitle_source": s["subtitle_source"],
            })

    cleaned_frames: list[dict[str, Any]] = []
    frame_id_counter = 0
    for did, flist in VIDEO_FRAMES_META.items():
        if did not in valid_doc_ids:
            continue
        for fmeta in flist:
            actual_path = WEB_DIR / "output" / fmeta["file"]
            if not actual_path.exists():
                continue
            frame_id_counter += 1
            cleaned_frames.append({
                "frame_id": frame_id_counter,
                "doc_id": did,
                "time_point": fmeta["time_point"],
                "frame_type": fmeta["frame_type"],
                "frame_file": fmeta["file"],
                "frame_desc": fmeta["desc"],
            })

    # -----------------------------------------------------------------------
    # 5. 清洗關鍵字表 (keywords) 與多對多關聯表 (doc_keywords)
    # -----------------------------------------------------------------------
    # 同義詞與截斷詞正規化
    KW_NORMALIZE = {
        "觀音": "觀音區",
        "桃園": "桃園市",
        "白沙岬": "白沙岬燈塔",
        "燈塔": "白沙岬燈塔",
        "歷史沿革（石觀音庄與地名": "歷史沿革",
        "甘泉寺與石觀音": "甘泉寺",
    }
    kw_to_id: dict[str, int] = {}
    cleaned_keywords: list[dict[str, Any]] = []
    cleaned_doc_keywords: list[dict[str, Any]] = []
    seen_dk: set[tuple[str, int]] = set()

    # 若某些保留文件原本沒有關鍵字，從標題自動補充精準領域關鍵字（僅限實際出現在標題／內文中的詞）
    DOMAIN_TERMS = [
        "觀音區", "白沙岬燈塔", "甘泉寺", "石觀音", "草漯沙丘", "觀新藻礁",
        "大潭藻礁", "大潭發電廠", "觀音產業園區", "蓮花園休閒農業區", "大王蓮",
        "崙坪文化地景園區", "白千層", "鐵炮百合", "石門水庫", "移民新村",
        "大堀溪", "客家", "龍貓公車站", "濱海遊憩區", "埤塘", "蓮花",
    ]

    for d in cleaned_docs:
        did = d["doc_id"]
        kws = list(raw_keywords_by_doc.get(did) or [])
        if d["crawl_status"] == "success":
            blob = f"{d['title']} {(d['content'] or '')[:600]}"
            for term in DOMAIN_TERMS:
                if term in blob:
                    kws.append(term)
        for raw_kw in kws:
            kw = clean_str(raw_kw)
            if not kw or len(kw) < 2 or len(kw) > 30:
                continue
            kw = KW_NORMALIZE.get(kw, kw)
            if kw not in kw_to_id:
                kid = len(kw_to_id) + 1
                kw_to_id[kw] = kid
                cleaned_keywords.append({"keyword_id": kid, "keyword": kw})
            kid = kw_to_id[kw]
            if (did, kid) not in seen_dk:
                seen_dk.add((did, kid))
                cleaned_doc_keywords.append({"doc_id": did, "keyword_id": kid})

    # -----------------------------------------------------------------------
    # 6. 輸出 CSV 檔案
    # -----------------------------------------------------------------------
    def write_csv(filename: str, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
        path = CSV_DIR / filename
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in fieldnames})

    write_csv("categories.csv", ["category_id", "category_name", "parent_category_id", "category_desc"], CATEGORIES)
    write_csv(
        "documents.csv",
        [
            "doc_id", "category_id", "doc_type", "source_kind", "parent_doc_id",
            "title", "source_url", "source_name", "author", "published_date",
            "content", "content_chars", "video_duration_sec", "data_nature",
            "crawl_status", "failure_reason", "crawled_at",
        ],
        cleaned_docs,
    )
    write_csv("images.csv", ["image_id", "doc_id", "image_file", "image_url", "caption"], cleaned_images)
    write_csv(
        "subtitles.csv",
        ["seg_id", "doc_id", "seq_no", "start_time", "end_time", "start_sec", "subtitle_text", "subtitle_source"],
        cleaned_subtitles,
    )
    write_csv("frames.csv", ["frame_id", "doc_id", "time_point", "frame_type", "frame_file", "frame_desc"], cleaned_frames)
    write_csv("keywords.csv", ["keyword_id", "keyword"], cleaned_keywords)
    write_csv("doc_keywords.csv", ["doc_id", "keyword_id"], cleaned_doc_keywords)

    # 輸出被過濾紀錄稽核表
    with (OUT_DIR / "removed_records_log.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["doc_id", "batch", "title", "source_url", "reason"])
        writer.writeheader()
        writer.writerows(removed_log)

    # 輸出統一格式後的 cleaned_documents.jsonl
    with (OUT_DIR / "cleaned_documents.jsonl").open("w", encoding="utf-8") as f:
        for d in cleaned_docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    # -----------------------------------------------------------------------
    # 7. 產生清洗前後對照報告 (cleaning_report.md)
    # -----------------------------------------------------------------------
    cat_name_map = {c["category_id"]: c["category_name"] for c in CATEGORIES}
    cat_counts = Counter(d["category_id"] for d in cleaned_docs)
    status_counts = Counter(d["crawl_status"] for d in cleaned_docs)
    type_counts = Counter(d["doc_type"] for d in cleaned_docs)
    nature_counts = Counter(d["data_nature"] for d in cleaned_docs)
    sub_src_counts = Counter(s["subtitle_source"] for s in cleaned_subtitles)

    total_rows_all_tables = (
        len(CATEGORIES)
        + len(cleaned_docs)
        + len(cleaned_images)
        + len(cleaned_subtitles)
        + len(cleaned_frames)
        + len(cleaned_keywords)
        + len(cleaned_doc_keywords)
    )

    report_lines = [
        "# 觀音區地方知識資料庫 — 資料整合與清洗對照報告",
        "",
        "## 一、資料整合來源（清洗前原始盤點）",
        "",
        "| 來源批次 | 清洗前筆數 | 說明 |",
        "| :--- | ---: | :--- |",
        f"| 維基與歷史文獻批次（原 `index.jsonl`） | {raw_counts['A']} | 含 3 筆跨區誤收（新北市五股區觀音坑溪／淡水河／觀音山） |",
        f"| 景點網頁與 YouTube 批次（原 `index.jsonl`） | {raw_counts['B']} | 8 筆網頁 + 5 支 YouTube 影片，含 1 筆全國通用潮汐頁 |",
        f"| 官方機構批次（原 `index.jsonl` 成功頁） | {raw_counts['C_main_success']} | 混入大量經濟部總局／臺北分局、農業易遊網他區、公版導覽與重複頁 |",
        f"| 官方機構批次（自 Git `f442364` 還原之觀音區失敗／受限紀錄） | {raw_counts['C_git_failed_unavailable_guanyin']} | 真實 `404`、連線失敗、`robots.txt` 禁止與非 HTML 檔案紀錄，據實保留 |",
        f"| 媒體與旅遊批次（自 Git `origin/D` 救回） | {raw_counts['D_recovered_from_git']} | 原合併時遭覆蓋，已完整救回 21 篇文章與圖片中繼資料 |",
        f"| **清洗前文件總計** | **{raw_counts['total_input_pool']}** | 尚未含字幕與代表畫面拆表 |",
        "",
        "## 二、清洗移除明細（共移除 " + str(len(removed_log)) + " 筆）",
        "",
        "| 移除原因分類 | 移除筆數 | 處理依據 |",
        "| :--- | ---: | :--- |",
    ]
    for reason, cnt in removed_reasons.most_common():
        report_lines.append(f"| {reason} | {cnt} | 詳見 `removed_records_log.csv` |")

    report_lines += [
        "",
        "## 三、格式統一與品質修補項目",
        "",
        f"- **欄位名稱統一**：整合四組 JSON 異質欄位（`member`／`assigned_member`、`web`／`article`／`article_ext` → `'網頁'`、`youtube` → `'影片'`、`original_url`／`source_url` → `image_url`）。",
        f"- **標題正規化**：修補 **{stats['titles_normalized']}** 筆重複通用標題（如甘泉寺多頁同稱「觀音甘泉寺」、觀音產業園區廠商名錄同標題）與失敗頁空標題。",
        f"- **日期格式統一**：將民國年（如 `111-03-31`）與各類西元格式統一轉換為 `DATE`（`YYYY-MM-DD`），共解析 **{stats['published_dates_parsed']}** 筆發表／更新日期；`crawled_at` 統一為 `DATETIME`（`YYYY-MM-DD HH:MM:SS`）。",
        f"- **缺值轉 `NULL`**：共將 **{stats['empty_str_to_null']}** 處空字串／無效圖說（如 `\"\"`、`（原網頁未提供圖說）`）轉為 SQL `NULL`，另將 **{stats['orphan_parent_set_null']}** 筆父頁已剔除之 `parent_doc_id` 設為 `NULL` 以確保外來鍵完整性。",
        f"- **正文雜訊清除**：移除無障礙導覽字串（`:::`、`跳到主要內容區塊`）、麵包屑與多餘換行空白。",
        f"- **圖片清洗與驗證**：原始引用圖片共 **{raw_image_total}** 筆 → 移除不存在圖檔／重複圖片後，保留 **{len(cleaned_images)}** 筆有效圖片，路徑統一為 `images/<檔名>`。",
        f"- **影片字幕與代表畫面建表**：解析 `page_026.zh-TW.vtt` 與 `page_027.zh-Hant.vtt` 取得 **{sub_src_counts['YouTube公開字幕']}** 段具精準時間軸（`HH:MM:SS`）之公開字幕；`page_030`/`032`/`033` 依實際逐字稿切分為 **{sub_src_counts['Whisper語音辨識']}** 段並據實標示來源（時間軸為 `NULL`）；5 支影片共整理 **{len(cleaned_frames)}** 張代表畫面與縮圖（其中 6 張依字幕精準對照出 `HH:MM:SS` 時間點）。",
        "",
        "## 四、清洗後資料集規模總覽（7 份標準化 CSV）",
        "",
        "| CSV 檔名 | 欄位數 | 資料筆數 | 用途說明 |",
        "| :--- | ---: | ---: | :--- |",
        f"| `csv/categories.csv` | 4 | {len(CATEGORIES)} | 兩層式主題分類（5 大分類 + 9 次分類） |",
        f"| `csv/documents.csv` | 17 | {len(cleaned_docs)} | 網頁（{type_counts['網頁']}）與影片（{type_counts['影片']}）；含成功 {status_counts['success']}、失敗 {status_counts['failed']}、無法存取 {status_counts['unavailable']} |",
        f"| `csv/images.csv` | 5 | {len(cleaned_images)} | 經存在性驗證與去重之文章圖片 |",
        f"| `csv/subtitles.csv` | 8 | {len(cleaned_subtitles)} | YouTube 公開字幕（{sub_src_counts['YouTube公開字幕']}）與 Whisper 逐字稿（{sub_src_counts['Whisper語音辨識']}） |",
        f"| `csv/frames.csv` | 6 | {len(cleaned_frames)} | 5 支影片之封面縮圖與代表畫面截圖 |",
        f"| `csv/keywords.csv` | 2 | {len(cleaned_keywords)} | 正規化後之唯一主題關鍵字 |",
        f"| `csv/doc_keywords.csv` | 2 | {len(cleaned_doc_keywords)} | 文件與關鍵字多對多關聯 |",
        f"| **合計** | **44** | **{total_rows_all_tables}** | **7 份標準化資料集總筆數** |",
        "",
        "## 五、清洗後各分類文件分佈",
        "",
        "| 次分類編號 | 次分類名稱 | 上層大分類 | 文件筆數 |",
        "| ---: | :--- | :--- | ---: |",
    ]
    parent_map = {c["category_id"]: c["parent_category_id"] for c in CATEGORIES}
    for c in CATEGORIES:
        if c["parent_category_id"] is not None:
            cid = c["category_id"]
            pname = cat_name_map[parent_map[cid]]
            report_lines.append(f"| {cid} | {c['category_name']} | {pname} | {cat_counts[cid]} |")

    report_lines += [
        "",
        "## 六、清洗後資料性質分佈",
        "",
    ]
    for k, v in nature_counts.most_common():
        report_lines.append(f"- **{k}**：{v} 筆")

    report_lines += [
        "",
        "## 七、清洗前後具體對照範例（可直接用於影片 `1:20–2:10`）",
        "",
        "1. **跨區誤收排除**：`page_015`「觀音坑溪」（及延伸頁淡水河、觀音山）標題含「觀音」，經查證位於新北市五股區 → 清洗後剔除，避免汙染桃園市觀音區知識庫。",
        "2. **非目標分站與公文雜訊排除**：原官方批次 569 筆中，有 233 筆屬經濟部總局／臺北分局、95 筆屬農業易遊網他區／導覽、108 筆屬與觀音無關之全國轉知公文 → 清洗後精煉為高相關觀音官方資料。",
        "3. **重複頁面去重**：甘泉寺站內 `/aboutus/奉祀神祇` 與 URL 編碼版 `/aboutus/%E5%A5%89%E7%A5%80%E7%A5%9E%E7%A5%87`、以及 `/news/data/...` 與 `/news/媒體報導/...` 重複爬取 → 經 URL 解碼與 slug 去重後僅保留唯一版本。",
        "4. **標題與日期正規化**：原 `page_013_ext_164` 標題僅為「廠商名錄 | 經濟部觀音產業園區服務中心」→ 清洗為「觀音產業園區廠商名錄－台鑫科技股份有限公司」；原民國年日期 `111-03-31` → 統一為 `2022-03-31`。",
        "5. **空字串轉 `NULL` 與失敗據實記錄**：所有成功紀錄之 `failure_reason` 由 `\"\"` 轉為 `NULL`；`page_013_ext_236`（HTTP 404）、`page_013_ext_52`（連線失敗）與 14 筆 `robots.txt`/非 HTML 來源皆以 `crawl_status` 與 `failure_reason` 據實記錄，正文設為 `NULL`。",
        "",
    ]

    (OUT_DIR / "cleaning_report.md").write_text("\n".join(report_lines), encoding="utf-8")

    # 印出簡要執行結果
    print("=== CLEANING COMPLETE ===")
    print(f"Input pool: {raw_counts['total_input_pool']} -> Kept documents: {len(cleaned_docs)} (Removed: {len(removed_log)})")
    print(f"Kept by batch: {dict(kept_counts_by_batch)}")
    print(f"Table counts: categories={len(CATEGORIES)}, documents={len(cleaned_docs)}, images={len(cleaned_images)}, subtitles={len(cleaned_subtitles)}, frames={len(cleaned_frames)}, keywords={len(cleaned_keywords)}, doc_keywords={len(cleaned_doc_keywords)}")
    print(f"Total rows across 7 tables: {total_rows_all_tables}")


if __name__ == "__main__":
    main()
