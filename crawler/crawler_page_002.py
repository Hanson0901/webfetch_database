#!/usr/bin/env python3
"""
適用網站：桃園觀光導覽網「分區介紹：觀音」（page_002）
網址：https://travel.tycg.gov.tw/zh-tw/travel/district/50
修改／新增原因：
  此頁為 React 前端動態渲染（SPA）頁面，一般靜態 requests 爬蟲僅能取得空的
  <div id="app-root"></div>。本程式以本機 headless Chrome 渲染取得完整 DOM，
  擷取觀音區正文（移除社群分享按鈕、導覽錨點與「探索其他區域」他區內容），
  解析延遲載入（data-src）之觀音實景圖片並下載至 output/images/，最後輸出
  output/articles/page_002.md 並依既有欄位規格合併寫入 output/index.jsonl。

使用方式：
  webfetch_database/.venv/bin/python3 crawler/crawler_page_002.py
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "output"
ARTICLES_DIR = OUT_DIR / "articles"
IMAGES_DIR = OUT_DIR / "images"
INDEX_PATH = OUT_DIR / "index.jsonl"

TARGET_ID = "page_002"
TARGET_URL = "https://travel.tycg.gov.tw/zh-tw/travel/district/50"
TARGET_TITLE = "桃園觀光導覽網－分區介紹：觀音"
SOURCE_NAME = "桃園觀光導覽網"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
]

# 依頁面區塊對應之圖片說明（對應 section 0, 5, 8, 9, 10，排除「探索其他區域」）
SECTION_CAPTIONS: list[str] = [
    "觀音區分區介紹主視覺：探索千年藻礁生態寶庫與蓮花盛開田園美景",
    "玩法推薦：坐擁千年藻礁生態寶庫（觀新藻礁保護區）",
    "玩法推薦：農遊觀音蓮花田",
    "玩法推薦：一磚一瓦，訴說百年歲月（林家古厝）",
    "玩法推薦：守護台海的船隻，年復一年（白沙岬燈塔）",
    "玩法推薦：穿梭秘境，遇見鐵炮百合（白千層綠色隧道）",
    "必遊景點 TOP3：蓮荷園休閒農場",
    "必遊景點 TOP3：青林農場",
    "必遊景點 TOP3：白沙岬燈塔",
    "美食及伴手禮：乾燥蓮蓬",
    "美食及伴手禮：觀音香瓜",
    "主題遊程：蔚藍海岸線的浪漫之旅",
    "主題遊程：暢遊海線・濱海公車自由行",
    "主題遊程：漁港風光一日遊",
    "主題遊程：穿越濱海線 竹圍嚐鱻鐵馬樂",
]


def find_chrome() -> str:
    for cand in CHROME_CANDIDATES:
        if Path(cand).exists():
            return cand
        found = shutil.which(cand)
        if found:
            return found
    raise RuntimeError("找不到本機 Chrome／Chromium，無法渲染 React SPA 頁面。")


def render_dom(url: str, budget_ms: int = 12000) -> str:
    chrome = find_chrome()
    cmd = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        f"--virtual-time-budget={budget_ms}",
        "--dump-dom",
        url,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout


def extract_page(html: str) -> tuple[str, list[dict[str, str]], list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    app = soup.find(id="app-root")
    if not app:
        raise ValueError("渲染結果中找不到 #app-root 節點")

    raw_text = app.get_text("\n", strip=True)
    # 移除頁尾「探索其他區域」（桃園、復興、中壢等非觀音區介紹）
    if "探索其他區域" in raw_text:
        raw_text = raw_text.split("探索其他區域", 1)[0]

    skip_lines = {"分享到 facebook", "分享到 Weibo", "分享到 line", "看更多景點", "定位點", "關閉"}
    nav_tabs = {"旅遊攻略", "玩法推薦", "旅遊提醒", "必遊景點", "美食及伴手禮", "主題遊程"}

    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip() and ln.strip() not in skip_lines]
    cleaned_lines = [ln for i, ln in enumerate(lines) if not (2 <= i <= 8 and ln in nav_tabs)]
    content = "\n".join(cleaned_lines).strip()

    # 僅擷取前 11 個觀音區主區塊（section 0..10）之延遲載入圖片與連結
    guanyin_sections = app.find_all("section")[:11]
    image_candidates: list[dict[str, str]] = []
    seen_img_urls: set[str] = set()
    for sec in guanyin_sections:
        for im in sec.find_all("img"):
            u = (im.get("data-src") or im.get("src") or "").strip()
            if not u or "blank.gif" in u or "google.svg" in u:
                continue
            full_url = urljoin("https://travel.tycg.gov.tw/", u)
            if full_url in seen_img_urls:
                continue
            seen_img_urls.add(full_url)
            idx = len(image_candidates)
            caption = SECTION_CAPTIONS[idx] if idx < len(SECTION_CAPTIONS) else ""
            image_candidates.append({"source_url": full_url, "caption": caption})

    links: list[str] = []
    for sec in guanyin_sections:
        for a in sec.find_all("a", href=True):
            href = a["href"].strip()
            if href.startswith("#") or "javascript:" in href or any(s in href for s in ("facebook.com", "weibo.com", "line.me")):
                continue
            full = urljoin("https://travel.tycg.gov.tw/", href)
            if full not in links:
                links.append(full)

    return content, image_candidates, links


def download_images(candidates: list[dict[str, str]]) -> list[dict[str, str]]:
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, str]] = []
    for idx, item in enumerate(candidates, 1):
        fname = f"{TARGET_ID}_image_{idx:02d}.jpg"
        req = urllib.request.Request(item["source_url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            (IMAGES_DIR / fname).write_bytes(resp.read())
        saved.append({
            "file": f"images/{fname}",
            "source_url": item["source_url"],
            "caption": item["caption"],
        })
    return saved


def save_outputs(content: str, images: list[dict[str, str]], links: list[str], crawled_at: str) -> None:
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)
    md_lines = [
        f"# {TARGET_TITLE}",
        "",
        f"- 編號：{TARGET_ID}",
        f"- 原始網址：{TARGET_URL}",
        f"- 來源網站：{SOURCE_NAME}",
        f"- 取得時間：{crawled_at}",
        "- 擷取方式：headless Chrome 渲染 SPA (`#app-root`)，移除社群分享按鈕與「探索其他區域」區塊",
        "",
        "---",
        "",
        content,
        "",
        "## 圖片清單",
        "",
    ]
    for im in images:
        md_lines.append(f"- `{im['file']}`：{im['caption']}（{im['source_url']}）")
    (ARTICLES_DIR / f"{TARGET_ID}.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # 合併寫入 output/index.jsonl（若已有 page_002 則原地取代）
    existing = []
    if INDEX_PATH.exists():
        existing = [json.loads(line) for line in INDEX_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]

    record = {
        "id": TARGET_ID,
        "assigned_member": "C",
        "source_kind": "seed",
        "parent_id": "",
        "depth": "0",
        "notes": "SPA 頁面以 headless Chrome 渲染補爬",
        "type": "web",
        "source_url": TARGET_URL,
        "source_name": SOURCE_NAME,
        "title": TARGET_TITLE,
        "content": content,
        "images": images,
        "links": links,
        "timestamps": [],
        "keywords": ["觀音區", "觀新藻礁", "蓮花", "林家古厝", "白沙岬燈塔", "白千層", "鐵炮百合", "蓮荷園"],
        "crawled_at": crawled_at,
        "http_status": 200,
        "final_url": TARGET_URL,
        "content_length": len(content),
        "crawl_status": "success",
        "failure_reason": "",
    }

    replaced = False
    for i, r in enumerate(existing):
        if r.get("id") == TARGET_ID:
            existing[i] = record
            replaced = True
            break
    if not replaced:
        existing.insert(0, record)

    INDEX_PATH.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in existing) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="補爬 page_002（桃園觀光導覽網－分區介紹：觀音）")
    parser.add_argument("--budget-ms", type=int, default=12000, help="headless Chrome 虛擬渲染時間上限（毫秒）")
    parser.add_argument("--skip-images", action="store_true", help="僅更新文字，略過圖片下載")
    args = parser.parse_args()

    tw_tz = timezone(timedelta(hours=8))
    crawled_at = datetime.now(tw_tz).strftime("%Y-%m-%dT%H:%M:%S+08:00")

    html = render_dom(TARGET_URL, budget_ms=args.budget_ms)
    content, img_candidates, links = extract_page(html)
    images = [] if args.skip_images else download_images(img_candidates)
    save_outputs(content, images, links, crawled_at)
    print(f"Done: {TARGET_ID} ({len(content)} chars, {len(images)} images, {len(links)} links)")


if __name__ == "__main__":
    main()
