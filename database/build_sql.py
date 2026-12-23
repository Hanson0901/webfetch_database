#!/usr/bin/env python3
"""從既有清洗資料及可追溯原始紀錄產生 MySQL 8 匯入檔。

只讀現有資料，不修改 CSV、Git 或 output。以 Git 留存紀錄還原時區；
以原 VTT 恢復時間毫秒並驗證逐段文字；不憑空補寫缺失的音訊與時間。
執行：python3 database/build_sql.py
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
CSV_DIR = ROOT / 'cleaned_data' / 'csv'
OUTPUT = ROOT / 'output'
DEST = ROOT / 'database' / 'guanyin_database.sql'
TABLES = ('categories', 'documents', 'images', 'subtitles', 'frames', 'keywords', 'doc_keywords')
COLUMNS = {
    'categories': ('category_id', 'category_name', 'parent_category_id', 'category_desc'),
    'documents': ('doc_id', 'category_id', 'doc_type', 'source_kind', 'parent_doc_id', 'title',
                  'source_url', 'source_name', 'author', 'source_date_candidate', 'content',
                  'content_chars', 'video_duration_sec', 'data_nature', 'crawl_status',
                  'failure_reason', 'crawled_at', 'crawled_at_original'),
    'images': ('image_id', 'doc_id', 'image_file', 'image_url', 'caption', 'image_acquired_at'),
    'subtitles': ('seg_id', 'doc_id', 'seq_no', 'start_time', 'end_time', 'start_sec',
                  'subtitle_text', 'subtitle_source', 'subtitle_source_url', 'subtitle_acquired_at'),
    'frames': ('frame_id', 'doc_id', 'time_point', 'frame_type', 'frame_file', 'frame_desc',
               'time_precision_note', 'frame_provenance_note', 'frame_source_url', 'frame_acquired_at'),
    'keywords': ('keyword_id', 'keyword'),
    'doc_keywords': ('doc_id', 'keyword_id'),
}
NUMERIC = {
    'category_id', 'parent_category_id', 'content_chars', 'video_duration_sec', 'image_id',
    'seg_id', 'seq_no', 'start_sec', 'frame_id', 'keyword_id',
}
# 下列時間只是比對截圖畫面文字後，對應字幕的開始時刻，而非影格擷取記錄。
# 可從來源 VTT 文字唯一核對，避免依賴原先整秒索引錯位。
FRAME_TEXT = {
    2: '它上面還有特別設計過的感覺',
    3: '它的外牆以及這個龍貓巴士站',
    4: '當年燈具多從法國進口',
    6: '先到「白千層鐵炮百合花園」賞花海',
    7: '並在「崙坪文化地景園區」散步',
    8: '最後到「白沙岬燈塔」參觀',
}
# 2026-12-22 勘誤：原始爬取紀錄把查證網址誤包了一對半形括號，導致爬取器
# 把它當成相對 URL（InvalidSchema）。清洗 CSV 已改為正規網址；原始 Git
# 紀錄保持不動，所以這裡只對這一筆做「原值 -> 勘誤值」的嚴格對照。
# 詳見 database/勘誤紀錄.md。
SOURCE_URL_ERRATA = {
    'page_013_ext_01': (
        '(https://ezgo.ardswc.gov.tw/zh-tw/leisure-area/1529/)',
        'https://ezgo.ardswc.gov.tw/zh-tw/leisure-area/1529/',
    ),
}
SCHEMA = """-- 觀音區地方知識資料庫：結構與真實資料（UTF-8 / MySQL 8.0）
-- 來源：cleaned_data/csv、output/index.jsonl、原始 VTT 與 Git 留存爬取紀錄。
-- 執行前請先在伺服器手動建立並選用全新的空白資料庫，名稱可自訂。
-- phpMyAdmin：選取空資料庫 → 匯入本檔（UTF-8）。本檔不建立或刪除資料庫。
-- 請勿匯入已有同名資料表的資料庫；重做請自行另外建立新資料庫。
-- 無 DROP TABLE，故不會刪除原有表。CREATE TABLE 不覆寫；插入不可重複執行。
-- 媒體實體不放進 SQL；相對路徑以專案 output/ 為根。缺值為 NULL。
-- documents 紀錄父網頁／影片 metadata 的網址與採集時間；圖片等透過 doc_id 追溯。
-- 原資料沒有圖片、字幕與影格的個別取得時間，故其 acquired_at 都保留 NULL；
-- 父文件時間不是子資產下載或生成時間。個別字幕／截圖網址不明時保留 NULL。
-- 對照清洗 CSV：還原並換算採集時區、保留原字串；來源日期僅為候選；
-- 原 VTT 字幕恢復毫秒；ASR 文字含 AI 潤飾；畫面時間僅為對應字幕起點。
-- 不以圖片、字幕或關聯筆數冒充互相獨立的原始來源筆數。
SET NAMES utf8mb4;

CREATE TABLE categories (
  category_id INT UNSIGNED NOT NULL COMMENT '分類主鍵',
  category_name VARCHAR(100) NOT NULL COMMENT '分類名稱',
  parent_category_id INT UNSIGNED NULL COMMENT '上層分類，頂層為 NULL',
  category_desc VARCHAR(500) NULL COMMENT '分類依據及涵蓋範圍',
  PRIMARY KEY (category_id),
  UNIQUE KEY uq_categories_name (category_name),
  KEY ix_categories_parent (parent_category_id),
  CONSTRAINT fk_categories_parent FOREIGN KEY (parent_category_id)
    REFERENCES categories(category_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
  COMMENT='主題二層分類';

CREATE TABLE documents (
  doc_id VARCHAR(64) NOT NULL COMMENT '文件或影片來源編號',
  category_id INT UNSIGNED NOT NULL COMMENT '主題分類',
  doc_type VARCHAR(16) NOT NULL COMMENT '網頁或影片',
  source_kind VARCHAR(20) NULL COMMENT 'seed／internal／extra',
  parent_doc_id VARCHAR(64) NULL COMMENT '原始父來源，未保留或未知為 NULL',
  title VARCHAR(500) NOT NULL COMMENT '清洗後標題',
  source_url TEXT NOT NULL COMMENT '原始來源網址，失敗者依原記錄保留',
  source_name VARCHAR(255) NULL COMMENT '來源名稱或頻道',
  author VARCHAR(255) NULL COMMENT '作者或影片頻道；未知為 NULL',
  source_date_candidate DATE NULL COMMENT '來源日期候選，可能是更新、事件或誤抓引用日期，非已驗證發表日期',
  content LONGTEXT NULL COMMENT '清洗後正文或影片描述；未取得為 NULL',
  content_chars INT UNSIGNED NOT NULL COMMENT '正文 Unicode 字元數',
  video_duration_sec INT UNSIGNED NULL COMMENT '影片長度，單位秒',
  data_nature VARCHAR(32) NULL COMMENT '原清洗分類：官方與機構含商業地圖，並非全為政府',
  crawl_status VARCHAR(24) NOT NULL COMMENT 'success、failed 或 unavailable',
  failure_reason TEXT NULL COMMENT '失敗或受限原因；成功時為 NULL',
  crawled_at DATETIME NOT NULL COMMENT '來源採集時間，統一 Asia/Taipei，UTC+08:00',
  crawled_at_original VARCHAR(40) NOT NULL COMMENT '上游原始時間字串與時區偏移',
  PRIMARY KEY (doc_id),
  KEY ix_documents_category (category_id),
  KEY ix_documents_parent (parent_doc_id),
  KEY ix_documents_status (crawl_status),
  KEY ix_documents_type (doc_type),
  KEY ix_documents_crawled_at (crawled_at),
  CONSTRAINT fk_documents_category FOREIGN KEY (category_id)
    REFERENCES categories(category_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_documents_parent FOREIGN KEY (parent_doc_id)
    REFERENCES documents(doc_id) ON UPDATE RESTRICT ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
  COMMENT='網站及影片：含來源、採集時間與失敗原因';

-- documents 與 images 唯一同名欄位為 doc_id，以確保 NATURAL JOIN 條件明確。
CREATE TABLE images (
  image_id INT UNSIGNED NOT NULL COMMENT '圖片引用主鍵',
  doc_id VARCHAR(64) NOT NULL COMMENT '所屬文件',
  image_file VARCHAR(500) NOT NULL COMMENT '相對 output/ 的本地圖片路徑',
  image_url TEXT NOT NULL COMMENT '圖片原始網址',
  caption TEXT NULL COMMENT '圖片說明；缺值為 NULL',
  image_acquired_at DATETIME NULL COMMENT '圖片實際取得時間；來源未記錄故為 NULL',
  PRIMARY KEY (image_id),
  KEY ix_images_doc (doc_id),
  CONSTRAINT fk_images_document FOREIGN KEY (doc_id)
    REFERENCES documents(doc_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
  COMMENT='圖片引用，實際圖片不存於 SQL';

CREATE TABLE subtitles (
  seg_id INT UNSIGNED NOT NULL COMMENT '字幕或文字段落主鍵',
  doc_id VARCHAR(64) NOT NULL COMMENT '所屬影片',
  seq_no INT UNSIGNED NOT NULL COMMENT '影片內段落順序',
  start_time TIME(3) NULL COMMENT '原 VTT 起點；非時間軸逐字稿為 NULL',
  end_time TIME(3) NULL COMMENT '原 VTT 終點；非時間軸逐字稿為 NULL',
  start_sec INT UNSIGNED NULL COMMENT '起始秒數向下取整，方便查詢',
  subtitle_text TEXT NOT NULL COMMENT '原字幕或 AI 潤飾後文字；須人工校對',
  subtitle_source VARCHAR(80) NOT NULL COMMENT '公開字幕或語音辨識加 AI 潤飾，含取得限制',
  subtitle_source_url TEXT NULL COMMENT '字幕獨立來源網址；未記錄故為 NULL，可追溯父影片',
  subtitle_acquired_at DATETIME NULL COMMENT '字幕或文字生成／取得時間；來源未記錄故為 NULL',
  PRIMARY KEY (seg_id),
  UNIQUE KEY uq_subtitles_doc_seq (doc_id, seq_no),
  KEY ix_subtitles_time (doc_id, start_time),
  CONSTRAINT fk_subtitles_document FOREIGN KEY (doc_id)
    REFERENCES documents(doc_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
  COMMENT='公開 VTT 字幕及無時碼的潤飾文字段落';

CREATE TABLE frames (
  frame_id INT UNSIGNED NOT NULL COMMENT '影格或縮圖主鍵',
  doc_id VARCHAR(64) NOT NULL COMMENT '所屬影片',
  time_point TIME(3) NULL COMMENT '若有值為相符字幕起點，非影格實際擷取時間',
  frame_type VARCHAR(40) NOT NULL COMMENT '影片縮圖或代表畫面截圖',
  frame_file VARCHAR(500) NOT NULL COMMENT '相對 output/ 的本地影像路徑',
  frame_desc TEXT NULL COMMENT '既有描述／索引；場景細節仍需人工核對',
  time_precision_note VARCHAR(255) NOT NULL COMMENT '時間依據及精度限制',
  frame_provenance_note VARCHAR(255) NOT NULL COMMENT '取得方式與來源紀錄限制',
  frame_source_url TEXT NULL COMMENT '公開縮圖原網址；後加截圖來源未記錄為 NULL',
  frame_acquired_at DATETIME NULL COMMENT '縮圖或畫面實際取得時間；來源未記錄故為 NULL',
  PRIMARY KEY (frame_id),
  KEY ix_frames_doc (doc_id),
  CONSTRAINT fk_frames_document FOREIGN KEY (doc_id)
    REFERENCES documents(doc_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
  COMMENT='來源縮圖及後續保存畫面；截圖取得與授權待核實';

CREATE TABLE keywords (
  keyword_id INT UNSIGNED NOT NULL COMMENT '關鍵字主鍵',
  keyword VARCHAR(255) NOT NULL COMMENT '主題詞；原清洗結果',
  PRIMARY KEY (keyword_id)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
  COMMENT='主題關鍵字';

CREATE TABLE doc_keywords (
  doc_id VARCHAR(64) NOT NULL COMMENT '文件編號',
  keyword_id INT UNSIGNED NOT NULL COMMENT '關鍵字編號',
  PRIMARY KEY (doc_id, keyword_id),
  KEY ix_doc_keywords_keyword (keyword_id),
  CONSTRAINT fk_doc_keywords_doc FOREIGN KEY (doc_id)
    REFERENCES documents(doc_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
  CONSTRAINT fk_doc_keywords_keyword FOREIGN KEY (keyword_id)
    REFERENCES keywords(keyword_id) ON UPDATE RESTRICT ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
  COMMENT='文件和關鍵字多對多關聯';

-- 資料插入會回復 NO_BACKSLASH_ESCAPES SQL mode；字元與跳脫寫法可跨模式。
SET @guanyin_original_sql_mode = @@SESSION.sql_mode;
SET SESSION sql_mode = CONCAT_WS(',', NULLIF(@guanyin_original_sql_mode, ''), 'NO_BACKSLASH_ESCAPES');
START TRANSACTION;
"""


def load_csv(name: str) -> list[dict[str, str]]:
    with (CSV_DIR / f'{name}.csv').open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def git_jsonl(revision: str) -> list[dict]:
    result = subprocess.run(['git', '-C', str(ROOT), 'show', f'{revision}:output/index.jsonl'],
                            check=True, capture_output=True, text=True)
    return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]


def source_records() -> dict[str, dict]:
    main = [json.loads(line) for line in (OUTPUT / 'index.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
    # 與 clean_and_prepare.py 的批次先後一致：A、B、D、C、已記錄之失敗。
    a = [r for r in main if r.get('member') == 'A' or not r.get('assigned_member')]
    b = [r for r in main if r.get('assigned_member') == 'B']
    d = [r for r in git_jsonl('origin/D') if r.get('assigned_member') == 'D']
    c = [r for r in main if r.get('assigned_member') == 'C']
    failed = [r for r in git_jsonl('f442364') if r.get('crawl_status') in ('failed', 'unavailable')]
    result: dict[str, dict] = {}
    for record in a + b + d + c + failed:
        result.setdefault(str(record['id']), record)
    return result


def vtt_cues(path: Path) -> list[dict[str, str]]:
    # 與既有清洗腳本的匹配、文字清理規則一致，額外保留毫秒。
    pattern = re.compile(r'(\d{2}:\d{2}:\d{2}\.\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}\.\d{3})[^\n]*\n(.*?)(?=\n\n|\Z)', re.DOTALL)
    result = []
    for seq, match in enumerate(pattern.finditer(path.read_text(encoding='utf-8')), 1):
        text = re.sub(r'<[^>]+>', '', match.group(3))
        text = ' '.join(line.strip() for line in text.splitlines() if line.strip())
        if text:
            result.append({'seq_no': str(seq), 'start': match.group(1), 'end': match.group(2), 'text': text})
    return result


def sql_literal(value: str | int | None, numeric: bool = False) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        return 'NULL'
    if numeric:
        value = str(value)
        if not re.fullmatch(r'\d+', value):
            raise ValueError(f'不合法非負整數：{value!r}')
        return value
    # SQL mode 設為 NO_BACKSLASH_ESCAPES；只以 SQL 標準雙單引號跳脫。
    return "'" + str(value).replace("'", "''") + "'"


def main() -> None:
    data = {table: load_csv(table) for table in TABLES}
    source = source_records()
    zone = ZoneInfo('Asia/Taipei')
    source_offsets = Counter()
    for row in data['documents']:
        record = source.get(row['doc_id'])
        if not record:
            raise ValueError(f"找不到原始來源紀錄：{row['doc_id']}")
        recorded_url = str(record.get('source_url', '')).strip()
        if row['doc_id'] in SOURCE_URL_ERRATA:
            original_url, corrected_url = SOURCE_URL_ERRATA[row['doc_id']]
            if recorded_url != original_url or row['source_url'] != corrected_url:
                raise ValueError(f"勘誤網址與原紀錄／正規網址不符：{row['doc_id']}")
        elif recorded_url != row['source_url']:
            raise ValueError(f"來源網址不一致：{row['doc_id']}")
        raw = record.get('crawled_at')
        if not raw:
            raise ValueError(f"原始紀錄缺採集時間，請勿填造：{row['doc_id']}")
        timestamp = dt.datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError(f"原始時間缺少時區：{row['doc_id']} {raw}")
        if timestamp.strftime('%Y-%m-%d %H:%M:%S') != row['crawled_at']:
            raise ValueError(f"清洗後時間與原始牆鐘不一致：{row['doc_id']}")
        source_offsets[str(timestamp.utcoffset())] += 1
        row['crawled_at_original'] = raw
        row['crawled_at'] = timestamp.astimezone(zone).strftime('%Y-%m-%d %H:%M:%S')
        row['source_date_candidate'] = row.pop('published_date')

    cue_index: dict[tuple[str, str], dict[str, str]] = {}
    for doc_id, filename in [('page_026', 'page_026.zh-TW.vtt'), ('page_027', 'page_027.zh-Hant.vtt')]:
        for cue in vtt_cues(OUTPUT / 'videos' / filename):
            cue_index[(doc_id, cue['seq_no'])] = cue
    for row in data['subtitles']:
        if row['subtitle_source'] == 'YouTube公開字幕':
            cue = cue_index.get((row['doc_id'], row['seq_no']))
            if not cue or cue['text'] != row['subtitle_text']:
                raise ValueError(f"VTT 和清洗字幕內容或序號不符：{row['doc_id']} #{row['seq_no']}")
            if cue['start'][:8] != row['start_time'] or cue['end'][:8] != row['end_time']:
                raise ValueError(f"VTT 和清洗字幕時間不符：{row['doc_id']} #{row['seq_no']}")
            row['start_time'] = cue['start']
            row['end_time'] = cue['end']
            row['subtitle_source'] = 'YouTube 公開字幕／自動字幕，待校對'
        elif row['subtitle_source'] == 'Whisper語音辨識':
            if row['start_time'] or row['end_time'] or row['start_sec']:
                raise ValueError(f"沒有時碼的潤飾稿出現時間：{row['seg_id']}")
            row['subtitle_source'] = '語音辨識＋AI 潤飾，待校對；音訊來源與授權待核實'
        else:
            raise ValueError(f"未知字幕來源：{row['subtitle_source']!r}")

    # 原清洗函式將「未取得公開字幕」說明與第一段正文一起跳過。
    # 自既有 Markdown 實際文字補回這三段；原有 seg_id 不變、各影片段落序號順移。
    next_seg_id = max(int(row['seg_id']) for row in data['subtitles']) + 1
    for doc_id in ('page_030', 'page_032', 'page_033'):
        md = (OUTPUT / 'videos' / f'{doc_id}.md').read_text(encoding='utf-8')
        body = md.split('## 字幕或逐字稿', 1)[1].split('## 未取得項目', 1)[0]
        lines = body.strip().splitlines()
        if not lines or not lines[0].startswith('（未取得公開字幕'):
            raise ValueError(f'逐字稿開頭說明不符：{doc_id}')
        first = []
        for line in lines[1:]:
            if not line.strip():
                if first:
                    break
                continue
            first.append(line.strip())
        first_text = re.sub(r'\s+', ' ', ' '.join(first)).strip()
        existing = sorted((r for r in data['subtitles'] if r['doc_id'] == doc_id),
                          key=lambda r: int(r['seq_no']))
        all_paragraphs = [re.sub(r'\s+', ' ', p).strip()
                          for p in re.split(r'\n\s*\n', '\n'.join(lines[1:]).strip()) if p.strip()]
        if not first_text or all_paragraphs != [first_text] + [r['subtitle_text'] for r in existing]:
            raise ValueError(f'逐字稿段落與原 Markdown 不一致：{doc_id}')
        for row in existing:
            row['seq_no'] = str(int(row['seq_no']) + 1)
        data['subtitles'].append({
            'seg_id': str(next_seg_id), 'doc_id': doc_id, 'seq_no': '1',
            'start_time': '', 'end_time': '', 'start_sec': '', 'subtitle_text': first_text,
            'subtitle_source': '語音辨識＋AI 潤飾，待校對；音訊來源與授權待核實',
        })
        next_seg_id += 1
    data['subtitles'].sort(key=lambda row: int(row['seg_id']))

    # 每張有近似時間的截圖均依畫面文字，在對應影片 VTT 中唯一匹配。
    cues_by_doc_and_text = {(did, c['text']): c for (did, _), c in cue_index.items()}
    for row in data['frames']:
        frame_id = int(row['frame_id'])
        old_time = row['time_point']
        if frame_id in FRAME_TEXT:
            cue = cues_by_doc_and_text.get((row['doc_id'], FRAME_TEXT[frame_id]))
            if not cue or cue['start'][:8] != old_time:
                raise ValueError(f"畫面近似時間與字幕不符：{frame_id}")
            row['time_point'] = cue['start']
            row['time_precision_note'] = '由畫面文字對照 VTT 台詞開始時間，為近似參考，非實際擷取時刻。'
        else:
            if old_time:
                raise ValueError(f"未核對的畫面時間不應保留：{frame_id}")
            row['time_precision_note'] = '來源未記錄實際擷取時刻；時間未知。'
        if row['frame_type'] == '影片縮圖':
            source_url = source[row['doc_id']].get('thumbnail_url')
            if not source_url:
                raise ValueError(f"公開縮圖缺少原始網址：{row['doc_id']}")
            row['frame_source_url'] = source_url
            row['frame_provenance_note'] = '原始爬取紀錄列有公開縮圖；授權及本地檔對應仍應核實。'
        else:
            row['frame_provenance_note'] = '本地後續存有截圖，但原爬取紀錄標示未取得代表畫面；取得過程與授權待核實。'

    # 使用 topological sort 而非暫時關閉外鍵；所有參照都在真正開啟 FK 的情況下插入。
    def parent_first(rows: list[dict[str, str]], key: str, parent: str) -> list[dict[str, str]]:
        by_id = {r[key]: r for r in rows}
        if len(by_id) != len(rows):
            raise ValueError(f'{key} 重複')
        done: set[str] = set()
        visiting: set[str] = set()
        result = []
        def visit(ident: str) -> None:
            if ident in done:
                return
            if ident in visiting:
                raise ValueError(f'父子循環：{ident}')
            visiting.add(ident)
            row = by_id[ident]
            ancestor = row[parent]
            if ancestor:
                if ancestor not in by_id:
                    raise ValueError(f'父來源不存在：{ident} -> {ancestor}')
                visit(ancestor)
            visiting.remove(ident)
            done.add(ident)
            result.append(row)
        for row in rows:
            visit(row[key])
        return result

    data['categories'] = parent_first(data['categories'], 'category_id', 'parent_category_id')
    data['documents'] = parent_first(data['documents'], 'doc_id', 'parent_doc_id')
    lines = [SCHEMA]
    for table in TABLES:
        cols = COLUMNS[table]
        lines.append(f'\n-- {table}: {len(data[table])} 筆；保留來源 ID 以利交叉查核。\n')
        # 短批次 INSERT 限制單一敘述大小，方便 phpMyAdmin 匯入。
        for offset in range(0, len(data[table]), 25):
            rows = data[table][offset:offset + 25]
            lines.append('INSERT INTO `' + table + '` (' + ', '.join(f'`{c}`' for c in cols) + ') VALUES\n')
            values = []
            for row in rows:
                values.append('  (' + ', '.join(sql_literal(row.get(c), c in NUMERIC) for c in cols) + ')')
            lines.append(',\n'.join(values) + ';\n')
    lines.append('\nCOMMIT;\nSET SESSION sql_mode = @guanyin_original_sql_mode;\n')
    DEST.write_text(''.join(lines), encoding='utf-8', newline='\n')
    print('SQL 已產生：', DEST)
    print('來源時間偏移：', dict(source_offsets))
    print('筆數：', {name: len(data[name]) for name in TABLES})
    print('欄位總數：', sum(len(COLUMNS[name]) for name in TABLES))


if __name__ == '__main__':
    main()
