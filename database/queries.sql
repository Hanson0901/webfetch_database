-- 觀音區地方知識資料庫：MySQL 8.0／phpMyAdmin 查詢練習
-- 請先於 phpMyAdmin 選取已匯入七張資料表的同一個資料庫，再依序或選取單一查詢執行。
-- 本檔不建立、切換、刪除資料庫，也不新增、刪除或修改資料。
SET NAMES utf8mb4;
-- documents 的日期欄在本資料庫命名為 source_date_candidate，對應 CSV 的 published_date：
-- 該值只是擷取的日期候選，可能是頁面更新、活動或引用日期，不能當成已查證的出版日期。
-- documents.crawled_at_original 保留原始時間及時區，crawled_at 為轉換後的台北時間。
-- 此時間僅指父文件中繼資料的擷取，不是字幕、畫面或圖片各自的實際取得時間。
-- 媒體表各自新增取得時間欄；來源未記錄者為 NULL，不能以父文件時間冒充。
-- subtitles 及 frames 新增來源網址欄；未知為 NULL；frames 另有時間精度與來源限制說明。
-- 因上述調整，本資料庫七表共 52 欄，與原始 CSV 表頭不同；實際欄數請見查詢 F2。
-- 語音辨識及 AI 潤飾內容仍待校對；影片音訊及畫面檔案之取得過程、授權均待核實。
-- 有時間的代表畫面時間是依對應台詞所得的近似參考，並非已驗證的真實影格擷取時刻。
-- 日期、時間、圖片或文字的存在，不代表其事實、同步精度、檔案可用性或授權已獲證實。
-- 此檔使用 MySQL 的 NULL 表示缺值；依欄位語意匯入 DATE、TIME(3)、數字及文字。

-- ============================================================
-- 一、SQL 基礎（上）：查詢、條件、排序
-- ============================================================

-- [A1] 用途：列出正文至少 1000 字的成功網頁；語法：SELECT、AS、WHERE、比較、AND、ORDER BY；講義：SQL 基礎（上）。
SELECT d.doc_id AS `文件編號`,
       d.title AS `標題`,
       d.source_name AS `來源`,
       d.content_chars AS `正文字數`
FROM documents AS d
WHERE d.doc_type = '網頁'
  AND d.crawl_status = 'success'
  AND d.content_chars >= 1000
ORDER BY d.content_chars DESC, d.doc_id;

-- [A2] 用途：列出文件種類與資料性質的不重複組合；語法：DISTINCT、NOT、IS NULL、IN、ORDER BY；講義：SQL 基礎（上）。
SELECT DISTINCT d.doc_type AS `文件種類`,
                d.data_nature AS `資料性質`
FROM documents AS d
WHERE NOT (d.data_nature IS NULL)
  AND d.doc_type IN ('網頁', '影片')
ORDER BY d.doc_type, d.data_nature;

-- [A3] 用途：檢視失敗或無法存取的紀錄及原因，並非將其當作成功內容；語法：WHERE、OR、AND、IS NOT NULL；講義：SQL 基礎（上）。
SELECT d.doc_id AS `文件編號`,
       d.title AS `標題`,
       d.source_url AS `來源網址`,
       d.crawl_status AS `擷取狀態`,
       d.failure_reason AS `失敗或受限原因`
FROM documents AS d
WHERE (d.crawl_status = 'failed' OR d.crawl_status = 'unavailable')
  AND d.failure_reason IS NOT NULL
ORDER BY d.crawl_status, d.doc_id;

-- [A4] 用途：查找 2019 至 2025 年間的來源日期候選，不能推定為出版日；語法：BETWEEN...AND、IN、ORDER BY；講義：SQL 基礎（上）。
SELECT d.doc_id AS `文件編號`,
       d.title AS `標題`,
       d.source_date_candidate AS `來源日期候選_待查證`,
       d.data_nature AS `資料性質`
FROM documents AS d
WHERE d.source_date_candidate BETWEEN '2019-01-01' AND '2025-12-31'
  AND d.data_nature IN ('官方與機構', '媒體與部落格')
ORDER BY d.source_date_candidate DESC, d.doc_id;

-- [A5] 用途：查找標題含「觀音」且作者或日期候選缺漏的網頁；語法：LIKE、AND、OR、IS NULL；講義：SQL 基礎（上）。
SELECT d.doc_id AS `文件編號`,
       d.title AS `標題`,
       d.author AS `作者`,
       d.source_date_candidate AS `來源日期候選_待查證`
FROM documents AS d
WHERE d.doc_type = '網頁'
  AND d.title LIKE '%觀音%'
  AND (d.author IS NULL OR d.source_date_candidate IS NULL)
ORDER BY d.doc_id;

-- ============================================================
-- 二、SQL 基礎（下）：文字、日期、彙總與分組
-- ============================================================

-- [B1] 用途：示範顯示標題及正文片段；缺正文和作者時顯示替代文字；語法：CONCAT、LEFT、MID、IFNULL、LIMIT；講義：SQL 基礎（下）。
SELECT d.doc_id AS `文件編號`,
       CONCAT('[', d.doc_type, '] ', d.title) AS `顯示標題`,
       IFNULL(LEFT(d.content, 40), '【正文缺漏】') AS `正文前40字`,
       IFNULL(MID(d.content, 11, 30), '【正文缺漏】') AS `正文第11至40字`,
       IFNULL(d.author, '未提供') AS `作者`
FROM documents AS d
ORDER BY d.doc_id
LIMIT 20;

-- [B2] 用途：將有記錄的來源日期候選加 30 日以示範日期運算；結果不是實際出版日或期限；語法：DATE_ADD、IS NOT NULL、LIMIT；講義：SQL 基礎（下）。
SELECT d.doc_id AS `文件編號`,
       d.title AS `標題`,
       d.source_date_candidate AS `來源日期候選_待查證`,
       DATE_ADD(d.source_date_candidate, INTERVAL 30 DAY) AS `候選日期加30日_運算示例`
FROM documents AS d
WHERE d.source_date_candidate IS NOT NULL
ORDER BY d.source_date_candidate, d.doc_id
LIMIT 20;

-- [B3] 用途：計算每個分類的直接歸類文件數，包含目前沒有直接文件的分類；不把子分類筆數併入；語法：LEFT JOIN、COUNT、IFNULL、GROUP BY；講義：SQL 基礎（下）。
SELECT c.category_id AS `分類編號`,
       c.category_name AS `分類名稱`,
       IFNULL(p.category_name, '（無上層）') AS `上層分類`,
       COUNT(d.doc_id) AS `直接歸類文件數`
FROM categories AS c
LEFT JOIN categories AS p
  ON p.category_id = c.parent_category_id
LEFT JOIN documents AS d
  ON d.category_id = c.category_id
GROUP BY c.category_id, c.category_name, p.category_name
ORDER BY c.category_id;

-- [B4] 用途：統計每個大分類直接歸類及其下一層分類的文件數；DISTINCT 避免直接歸類文件因有多個子分類而重複；語法：LEFT JOIN、COUNT(DISTINCT)、GROUP BY；講義：SQL 基礎（下）。
-- 此查詢涵蓋大分類及其直接子分類，並非任意深度的遞迴統計。
SELECT p.category_id AS `大分類編號`,
       p.category_name AS `大分類名稱`,
       COUNT(DISTINCT d.doc_id) AS `大分類與直接子分類文件數`
FROM categories AS p
LEFT JOIN categories AS child
  ON child.parent_category_id = p.category_id
LEFT JOIN documents AS d
  ON d.category_id = p.category_id OR d.category_id = child.category_id
WHERE p.parent_category_id IS NULL
GROUP BY p.category_id, p.category_name
ORDER BY p.category_id;

-- [B5] 用途：比較各分類成功網頁的正文長度，只納入有正文及字數的紀錄；語法：COUNT、MIN、MAX、AVG、GROUP BY、HAVING、LIMIT；講義：SQL 基礎（下）。
SELECT c.category_id AS `分類編號`,
       c.category_name AS `分類名稱`,
       COUNT(*) AS `成功且有正文的網頁數`,
       MIN(d.content_chars) AS `最短正文字數`,
       MAX(d.content_chars) AS `最長正文字數`,
       ROUND(AVG(d.content_chars), 2) AS `平均正文字數`
FROM categories AS c
JOIN documents AS d ON d.category_id = c.category_id
WHERE d.doc_type = '網頁'
  AND d.crawl_status = 'success'
  AND d.content IS NOT NULL
  AND d.content_chars IS NOT NULL
GROUP BY c.category_id, c.category_name
HAVING COUNT(*) >= 2
ORDER BY AVG(d.content_chars) DESC, c.category_id
LIMIT 10;

-- ============================================================
-- 三、SQL 進階：NATURAL JOIN、等值連接與 Self Join
-- ============================================================

-- [C1] 用途：核對 documents 與 images 的所有同名欄位及型別；目前設計應只有 doc_id；語法：information_schema.COLUMNS、INNER JOIN；講義：SQL 進階，第 4 頁 NATURAL JOIN。
-- NATURAL JOIN 會自動以「所有同名欄位」連接。若這裡除了 doc_id 還出現其他欄位，先檢查 schema，不可假設下方兩種寫法等價。
SELECT dc.COLUMN_NAME AS `同名欄位`,
       dc.COLUMN_TYPE AS `documents欄位型別`,
       ic.COLUMN_TYPE AS `images欄位型別`,
       dc.COLLATION_NAME AS `documents定序`,
       ic.COLLATION_NAME AS `images定序`
FROM information_schema.COLUMNS AS dc
JOIN information_schema.COLUMNS AS ic
  ON ic.TABLE_SCHEMA = dc.TABLE_SCHEMA
 AND ic.COLUMN_NAME = dc.COLUMN_NAME
WHERE dc.TABLE_SCHEMA = DATABASE()
  AND dc.TABLE_NAME = 'documents'
  AND ic.TABLE_NAME = 'images'
ORDER BY dc.ORDINAL_POSITION;

-- [C2] 用途：以 NATURAL JOIN 列出有圖片的文件及圖片；語法：NATURAL JOIN、ORDER BY；講義：SQL 進階，第 4 頁 NATURAL JOIN。
-- 在 C1 確認同名欄位只有 doc_id 後，此連接才等同 C3 的明確等值連接。
SELECT doc_id AS `文件編號`,
       d.title AS `文件標題`,
       i.image_id AS `圖片編號`,
       i.image_file AS `圖片路徑`,
       i.image_url AS `圖片來源網址`,
       i.image_acquired_at AS `圖片取得時間_可能未知`,
       i.caption AS `圖說`
FROM documents AS d
NATURAL JOIN images AS i
ORDER BY doc_id, i.image_id;

-- [C3] 用途：用明確的 doc_id 等值條件重現 C2；語法：FROM 列出兩表、WHERE 等值比較；講義：SQL 進階，第 4 頁 NATURAL JOIN 的等值寫法。
SELECT d.doc_id AS `文件編號`,
       d.title AS `文件標題`,
       i.image_id AS `圖片編號`,
       i.image_file AS `圖片路徑`,
       i.image_url AS `圖片來源網址`,
       i.image_acquired_at AS `圖片取得時間_可能未知`,
       i.caption AS `圖說`
FROM documents AS d, images AS i
WHERE d.doc_id = i.doc_id
ORDER BY d.doc_id, i.image_id;

-- [C4] 用途：比較兩種連接的實際筆數；語法：COUNT(*)、純量子查詢、CASE；講義：SQL 進階，第 4 頁 NATURAL JOIN 驗證。
-- 筆數相同本身不保證內容必然相同；仍須以 C1 核對同名欄位，再對照 C2、C3 的資料列。
SELECT totals.natural_count AS `自然連接筆數`,
       totals.equal_count AS `等值連接筆數`,
       CASE WHEN totals.natural_count = totals.equal_count
            THEN '筆數一致' ELSE '筆數不一致，請檢查同名欄位及資料' END AS `筆數比較`
FROM (
    SELECT (SELECT COUNT(*) FROM documents NATURAL JOIN images) AS natural_count,
           (SELECT COUNT(*)
            FROM documents AS d, images AS i
            WHERE d.doc_id = i.doc_id) AS equal_count
) AS totals;

-- [C5] 用途：找出同分類的兩支不同影片，各組只列一次；語法：Self Join、<>、<、AND；講義：SQL 進階 Self Join。
-- <> 排除與自己配對；< 保留單一方向並排除 A-B／B-A 重複。此例使用不同 documents 別名。
SELECT a.category_id AS `共同分類編號`,
       a.doc_id AS `影片一編號`,
       a.title AS `影片一標題`,
       a.source_url AS `影片一網址`,
       b.doc_id AS `影片二編號`,
       b.title AS `影片二標題`,
       b.source_url AS `影片二網址`
FROM documents AS a
INNER JOIN documents AS b
  ON a.category_id = b.category_id
 AND a.doc_id <> b.doc_id
 AND a.doc_id < b.doc_id
WHERE a.doc_type = '影片'
  AND b.doc_type = '影片'
ORDER BY a.category_id, a.doc_id, b.doc_id;

-- [C6] 用途：追溯有父文件的延伸文件；語法：Self Join、INNER JOIN；講義：SQL 進階 Self Join。
-- 父子關係有方向，不以編號大小過濾；與 C5 排除對稱重複的用途不同。
SELECT child.doc_id AS `子文件編號`,
       child.title AS `子文件標題`,
       parent.doc_id AS `父文件編號`,
       parent.title AS `父文件標題`,
       child.source_url AS `子文件網址`
FROM documents AS child
INNER JOIN documents AS parent ON child.parent_doc_id = parent.doc_id
ORDER BY parent.doc_id, child.doc_id;

-- [C7] 用途：統計標題含「觀音」的成功文件各有多少圖片引用，僅列出至少有一筆圖片的文件；語法：NATURAL JOIN、WHERE、GROUP BY、ORDER BY；講義：SQL 進階 NATURAL JOIN 與分組。
-- 先以 C1 確認兩表唯一同名欄位為 doc_id；每列是圖片引用筆數，不等於去重後的不同圖檔數或不同來源數。
SELECT doc_id AS `文件編號`,
       d.title AS `文件標題`,
       COUNT(*) AS `圖片引用筆數`
FROM documents AS d
NATURAL JOIN images AS i
WHERE d.crawl_status = 'success'
  AND d.title LIKE '%觀音%'
GROUP BY doc_id, d.title
ORDER BY COUNT(*) DESC, doc_id;

-- ============================================================
-- 四、SQL 進階：UNION 與 UNION ALL
-- ============================================================

-- [D1] 用途：列出有字幕或有畫面紀錄的影片，每支只列一次；語法：UNION、EXISTS；講義：SQL 進階 UNION。
SELECT d.doc_id, d.title
FROM documents AS d
WHERE d.doc_type = '影片'
  AND EXISTS (SELECT 1 FROM subtitles AS s WHERE s.doc_id = d.doc_id)
UNION
SELECT d.doc_id, d.title
FROM documents AS d
WHERE d.doc_type = '影片'
  AND EXISTS (SELECT 1 FROM frames AS f WHERE f.doc_id = d.doc_id)
ORDER BY doc_id;

-- [D2] 用途：保留「有字幕」與「有畫面」兩個集合各自的影片列，兩者皆有的影片會出現兩次，以對照 D1；語法：UNION ALL、EXISTS；講義：SQL 進階 UNION ALL。
SELECT d.doc_id, d.title
FROM documents AS d
WHERE d.doc_type = '影片'
  AND EXISTS (SELECT 1 FROM subtitles AS s WHERE s.doc_id = d.doc_id)
UNION ALL
SELECT d.doc_id, d.title
FROM documents AS d
WHERE d.doc_type = '影片'
  AND EXISTS (SELECT 1 FROM frames AS f WHERE f.doc_id = d.doc_id)
ORDER BY doc_id;

-- ============================================================
-- 五、SQL 進階：子查詢、IN、ANY、ALL、EXISTS、多層巢狀
-- ============================================================

-- [E1] 用途：找出關聯到「白沙岬燈塔」或「草漯沙丘」關鍵字的影片；語法：IN、兩層巢狀子查詢；講義：SQL 進階 子查詢與多層巢狀。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.source_url AS `影片來源網址`
FROM documents AS d
WHERE d.doc_type = '影片'
  AND d.doc_id IN (
      SELECT dk.doc_id
      FROM doc_keywords AS dk
      WHERE dk.keyword_id IN (
          SELECT k.keyword_id
          FROM keywords AS k
          WHERE k.keyword IN ('白沙岬燈塔', '草漯沙丘')
      )
  )
ORDER BY d.doc_id;

-- [E2] 用途：找出片長大於至少一支已知片長影片的影片；語法：> ANY、子查詢、IS NOT NULL；講義：SQL 進階 ANY 子查詢。
-- ANY 表示至少一個比較成立，並不代表比所有影片都長；內層排除 NULL。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.video_duration_sec AS `片長秒數`
FROM documents AS d
WHERE d.doc_type = '影片'
  AND d.video_duration_sec IS NOT NULL
  AND d.video_duration_sec > ANY (
      SELECT other.video_duration_sec
      FROM documents AS other
      WHERE other.doc_type = '影片'
        AND other.video_duration_sec IS NOT NULL
  )
ORDER BY d.video_duration_sec DESC, d.doc_id;

-- [E3] 用途：找出已知片長中最長的影片；若最高片長並列則全部列出；語法：>= ALL、子查詢；講義：SQL 進階 ALL 子查詢。
-- 以 >= 而非 > 比較包含自己的集合；排除 NULL，且外層有影片時內層不為空。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.video_duration_sec AS `片長秒數`
FROM documents AS d
WHERE d.doc_type = '影片'
  AND d.video_duration_sec IS NOT NULL
  AND d.video_duration_sec >= ALL (
      SELECT other.video_duration_sec
      FROM documents AS other
      WHERE other.doc_type = '影片'
        AND other.video_duration_sec IS NOT NULL
  )
ORDER BY d.doc_id;

-- [E4] 用途：找出同時有字幕紀錄及代表畫面紀錄的影片；存在紀錄不代表字幕正確或畫面來源已查證；語法：相關子查詢、EXISTS；講義：SQL 進階 EXISTS。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.source_url AS `影片來源網址`
FROM documents AS d
WHERE d.doc_type = '影片'
  AND EXISTS (
      SELECT 1 FROM subtitles AS s WHERE s.doc_id = d.doc_id
  )
  AND EXISTS (
      SELECT 1 FROM frames AS f
      WHERE f.doc_id = d.doc_id AND f.frame_type = '代表畫面截圖'
  )
ORDER BY d.doc_id;

-- ============================================================
-- 六、資料庫規模與欄位數
-- ============================================================

-- [F1] 用途：列出七表的實際 COUNT(*) 及七表列數合計；合計是不同表資料列相加，不是唯一文件數；語法：COUNT(*)、UNION ALL、SUM、GROUP BY WITH ROLLUP；講義：SQL 基礎（下）彙總與 SQL 進階 UNION ALL。
SELECT IFNULL(counts.table_name, '七表合計') AS `資料表`,
       SUM(counts.row_count) AS `資料筆數`
FROM (
    SELECT 'categories' AS table_name, COUNT(*) AS row_count FROM categories
    UNION ALL SELECT 'documents', COUNT(*) FROM documents
    UNION ALL SELECT 'images', COUNT(*) FROM images
    UNION ALL SELECT 'subtitles', COUNT(*) FROM subtitles
    UNION ALL SELECT 'frames', COUNT(*) FROM frames
    UNION ALL SELECT 'keywords', COUNT(*) FROM keywords
    UNION ALL SELECT 'doc_keywords', COUNT(*) FROM doc_keywords
) AS counts
GROUP BY counts.table_name WITH ROLLUP;

-- [F2] 用途：由系統目錄計算七表各自及合計欄位數；若某預期表不存在，該表顯示 0；語法：information_schema.COLUMNS、LEFT JOIN、COUNT、GROUP BY WITH ROLLUP；講義：SQL 基礎（下）彙總與 SQL 進階 JOIN。
SELECT IFNULL(expected.table_name, '七表合計') AS `資料表`,
       COUNT(cols.COLUMN_NAME) AS `欄位數`
FROM (
    SELECT 'categories' AS table_name
    UNION ALL SELECT 'documents'
    UNION ALL SELECT 'images'
    UNION ALL SELECT 'subtitles'
    UNION ALL SELECT 'frames'
    UNION ALL SELECT 'keywords'
    UNION ALL SELECT 'doc_keywords'
) AS expected
LEFT JOIN information_schema.COLUMNS AS cols
  ON cols.TABLE_SCHEMA = DATABASE()
 AND cols.TABLE_NAME = expected.table_name
GROUP BY expected.table_name WITH ROLLUP;

-- ============================================================
-- 七、影片、字幕及代表畫面追溯
-- ============================================================

-- [G1] 用途：列出每支影片來源、片長、父文件中繼資料擷取時間與字幕／畫面紀錄數；各子表分開計數，避免多對多連接造成膨脹；語法：相關純量子查詢、COUNT(*)；講義：SQL 進階 子查詢。
-- 已記時間的數量只是欄位非 NULL，不等於已驗證同步、取得方式或授權。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.source_url AS `影片來源網址`,
       d.source_name AS `來源名稱`,
       d.video_duration_sec AS `片長秒數`,
       d.crawl_status AS `擷取狀態`,
       d.crawled_at AS `父文件中繼資料擷取時間_台北`,
       d.crawled_at_original AS `父文件中繼資料擷取時間_原始含時區`,
       (SELECT COUNT(*) FROM subtitles AS s WHERE s.doc_id = d.doc_id) AS `字幕或逐字內容段數`,
       (SELECT COUNT(*) FROM subtitles AS s
        WHERE s.doc_id = d.doc_id AND s.start_time IS NOT NULL AND s.end_time IS NOT NULL) AS `有起迄時間段數`,
       (SELECT COUNT(*) FROM frames AS f WHERE f.doc_id = d.doc_id) AS `畫面紀錄數`,
       (SELECT COUNT(*) FROM frames AS f WHERE f.doc_id = d.doc_id AND f.time_point IS NOT NULL) AS `有參考時間畫面數`
FROM documents AS d
WHERE d.doc_type = '影片'
ORDER BY d.doc_id;

-- [G2] 用途：查看各影片前 10 段字幕或逐字內容及來源；語法：INNER JOIN、WHERE、ORDER BY；講義：SQL 進階 JOIN。
-- 無時間軸的語音辨識及 AI 潤飾內容仍待校對；時間 NULL 表示未知，不是 00:00:00。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.source_url AS `影片來源網址`,
       s.seq_no AS `段落順序`,
       s.start_time AS `開始時間`,
       s.end_time AS `結束時間`,
       s.subtitle_text AS `字幕或逐字內容`,
       s.subtitle_source AS `內容來源`,
       s.subtitle_source_url AS `字幕來源網址_可能未知`,
       s.subtitle_acquired_at AS `字幕取得時間_可能未知`
FROM documents AS d
INNER JOIN subtitles AS s ON s.doc_id = d.doc_id
WHERE d.doc_type = '影片'
  AND s.seq_no <= 10
ORDER BY d.doc_id, s.seq_no;

-- [G3] 用途：列出影片縮圖及代表畫面紀錄、檔案路徑、時間精度及來源限制；語法：INNER JOIN、ORDER BY；講義：SQL 進階 JOIN。
-- 路徑與說明是資料庫所記資訊，不能證明檔案存在、影格確實由該影片擷取或取得授權。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.source_url AS `影片來源網址`,
       f.frame_id AS `畫面編號`,
       f.frame_type AS `畫面種類`,
       f.time_point AS `參考時間_可能未知`,
       f.time_precision_note AS `時間精度說明`,
       f.frame_file AS `資料所記畫面路徑`,
       f.frame_desc AS `資料所記畫面描述`,
       f.frame_provenance_note AS `畫面來源限制`,
       f.frame_source_url AS `畫面來源網址_可能未知`,
       f.frame_acquired_at AS `畫面取得時間_可能未知`
FROM documents AS d
INNER JOIN frames AS f ON f.doc_id = d.doc_id
WHERE d.doc_type = '影片'
ORDER BY d.doc_id, f.frame_id;

-- [G4] 用途：比對同影片中有參考時間的畫面及涵蓋該時間的字幕；語法：多表 INNER JOIN、>=、<、IS NOT NULL；講義：SQL 進階 JOIN 與條件。
-- 區間以 [開始時間, 結束時間) 比對；相鄰字幕不會在共同邊界重複，若字幕區間本身重疊仍可能多筆。
-- 畫面時間是對應台詞的近似參考，並非真實擷取時間；此結果不能證明畫面與音訊精準同步或畫面來源。
-- 無時間的畫面及逐字內容不會出現在此結果，請配合 G3 和 G5 檢查。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.source_url AS `影片來源網址`,
       f.frame_id AS `畫面編號`,
       f.time_point AS `畫面參考時間`,
       f.time_precision_note AS `時間精度說明`,
       f.frame_file AS `資料所記畫面路徑`,
       f.frame_desc AS `資料所記畫面描述`,
       f.frame_provenance_note AS `畫面來源限制`,
       f.frame_source_url AS `畫面來源網址_可能未知`,
       f.frame_acquired_at AS `畫面取得時間_可能未知`,
       s.seq_no AS `字幕段落順序`,
       s.start_time AS `字幕開始時間`,
       s.end_time AS `字幕結束時間`,
       s.subtitle_text AS `字幕文字`,
       s.subtitle_source AS `字幕來源`,
       s.subtitle_source_url AS `字幕來源網址_可能未知`,
       s.subtitle_acquired_at AS `字幕取得時間_可能未知`
FROM documents AS d
INNER JOIN frames AS f ON f.doc_id = d.doc_id
INNER JOIN subtitles AS s
  ON s.doc_id = d.doc_id
 AND f.time_point >= s.start_time
 AND f.time_point < s.end_time
WHERE d.doc_type = '影片'
  AND f.frame_type = '代表畫面截圖'
  AND f.time_point IS NOT NULL
  AND s.start_time IS NOT NULL
  AND s.end_time IS NOT NULL
ORDER BY d.doc_id, f.time_point, f.frame_id, s.seq_no;

-- [G5] 用途：列出缺起點或終點的字幕／逐字內容，保留來源以便人工核對；語法：INNER JOIN、IS NULL、OR；講義：SQL 基礎（上）條件與 SQL 進階 JOIN。
-- 不以 NULL 猜測時間或強行與畫面配對；語音辨識及 AI 潤飾內容不等於已校對逐字稿。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.source_url AS `影片來源網址`,
       s.seq_no AS `段落順序`,
       s.start_time AS `開始時間_可能未知`,
       s.end_time AS `結束時間_可能未知`,
       s.subtitle_text AS `待核對內容`,
       s.subtitle_source AS `內容來源`,
       s.subtitle_source_url AS `字幕來源網址_可能未知`,
       s.subtitle_acquired_at AS `字幕取得時間_可能未知`
FROM documents AS d
INNER JOIN subtitles AS s ON s.doc_id = d.doc_id
WHERE d.doc_type = '影片'
  AND (s.start_time IS NULL OR s.end_time IS NULL)
ORDER BY d.doc_id, s.seq_no;

-- [G6] 用途：追溯影片與其「白沙岬燈塔」或「草漯沙丘」關鍵字及分類；語法：多表 INNER JOIN、IN；講義：SQL 進階 JOIN。
-- 關鍵字僅是資料庫中的主題標記，不保證影片中的每一時間點都呈現該主題。
SELECT d.doc_id AS `影片編號`,
       d.title AS `影片標題`,
       d.source_url AS `影片來源網址`,
       c.category_name AS `直接分類`,
       k.keyword AS `關鍵字`
FROM documents AS d
INNER JOIN categories AS c ON c.category_id = d.category_id
INNER JOIN doc_keywords AS dk ON dk.doc_id = d.doc_id
INNER JOIN keywords AS k ON k.keyword_id = dk.keyword_id
WHERE d.doc_type = '影片'
  AND k.keyword IN ('白沙岬燈塔', '草漯沙丘')
ORDER BY d.doc_id, k.keyword;
