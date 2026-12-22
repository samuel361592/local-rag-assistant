# 本機 RAG 問答助手

這是一個使用 Streamlit、Ollama 與 FAISS 製作的本機 RAG 學習專案。使用者可混合上傳 PDF／PNG／JPG／JPEG／XLSX；系統保留原生文字、OCR 與選配 VLM 描述，Excel 則直接解析儲存格。回答提供檔名與來源位置：PDF 頁碼、Excel 工作表及實際列號、圖片位置標籤。

> 本專案僅供學習與資訊整理，不構成法律或合規建議。請勿上傳機密、個人資料或其他不應交由本機模型處理的內容。

## 使用技術

- Python：主要開發語言。
- Streamlit：建立本機 Web 操作介面，提供 PDF 上傳、知識庫建立、文件問答與 Chunk 預覽。
- LangChain：整合 RAG 流程中的文件載入、文字切分、Embedding、向量庫與聊天模型呼叫。
- PyPDFLoader：解析 PDF，將 PDF 頁面轉成 LangChain `Document`。
- openpyxl：唯讀解析 XLSX，以雙 Workbook 取得公式快取與公式存在狀態。
- PyMuPDF：將需要 OCR 的 PDF 頁面轉成圖片。
- PaddleOCR：辨識掃描型 PDF 頁面與 PNG/JPG 圖片中的中文、英文及數字。
- RecursiveCharacterTextSplitter：將長文本依段落、換行與中文標點切成適合檢索的 Chunks。
- Ollama：在本機執行 Embedding 模型與聊天模型。
- bge-m3：Embedding 模型，負責將文字 Chunk 轉成語意向量。
- FlagEmbedding：載入 Hugging Face Reranker 並計算 query/document 相關性分數。
- BAAI/bge-reranker-v2-m3：第二階段重排模型，將 FAISS 候選 Chunk 重新評分與排序。
- qwen3:4b：聊天模型，負責根據檢索到的文件內容產生繁體中文回答。
- qwen3-vl:4b：預設 VLM，在建庫階段理解圖片、表格、圖表與可見異常，輸出結構化繁體中文描述。
- Pydantic：驗證 VLM 的 JSON Schema 輸出。
- FAISS：向量資料庫，用於儲存文字向量並執行相似度搜尋。
- python-dotenv：讀取 `.env` 設定檔。
- pytest：撰寫與執行單元測試。

## RAG 流程

```text
PDF / PNG / JPG 上傳
  ├─ PyPDFLoader／PaddleOCR → Text Chunks
  └─ 頁面圖片／上傳圖片 → qwen3-vl:4b → Visual Chunks
  ↓
RecursiveCharacterTextSplitter 分別切分 Text／Visual Chunk
  + XLSX → openpyxl → 表頭與完整資料列 → Excel Row Packer
  ↓
bge-m3 產生 Embedding
  ↓
FAISS 建立向量索引
  ↓
使用者提問
  ↓
FAISS 取回相關 Chunk
  ↓
BAAI/bge-reranker-v2-m3 重新評分與排序
  ↓
取重排後前 TOP_K 個 Chunk 並組成 Context
  ↓
qwen3:4b 根據 Context 產生回答
```

1. 使用 `PyPDFLoader` 解析上傳的 PDF；圖片檔或文字過少的 PDF 頁面會交給 OCR。
2. 啟用 VLM 時，`auto` 模式分析直接上傳圖片、需 OCR 的 PDF 頁與含內嵌圖片的 PDF 頁；`all` 模式分析全部頁面。同頁 OCR 與 VLM 共用一次 PDF 渲染。
3. VLM 結果會先通過 Pydantic Schema 驗證，並建立獨立 Visual Chunk；單頁失敗時保留可用的原生文字／OCR Chunk。
4. 保留原始檔名、頁碼、內容類型與解析方式，再依中文標點切分內容。
5. 透過 Ollama 的 `bge-m3` 為兩種 Chunk 產生 Embedding，並放入同一個 FAISS 索引。
6. 問答時先由 FAISS 取回 `RETRIEVAL_TOP_K` 個候選 Chunk。
7. 啟用 Reranker 時，以 `BAAI/bge-reranker-v2-m3` 重排候選，僅取前 `TOP_K` 個組成帶來源編號的 Context。
8. 由 Ollama 的 `qwen3:4b` 僅根據 Context 產生繁體中文回答；來源會區分「文件文字」與「視覺分析」。

Embedding 與 Reranker 的用途不同：Embedding 將問題與 Chunk 轉成向量，讓 FAISS 快速找出候選集合；Reranker 直接比較問題與候選文字，進行較精細但較耗時的第二階段排序。Reranker 由 Python 的 FlagEmbedding 載入 Hugging Face 模型，不透過 Ollama。

預設（`VECTOR_STORE_BACKEND=faiss`）索引只存在目前的 Streamlit 工作階段，重新啟動應用程式後需重新上傳並建立知識庫。本版不會載入或寫出 FAISS pickle 檔案。若要重開後保留知識庫，請改用 [PostgreSQL + pgvector](#postgresql--pgvector-知識庫儲存選用)。

## Excel XLSX 支援（v2.3）

Excel 不經 OCR／VLM，不使用一般文字切分器或 overlap。第一個含正規化後有效值的列
作為表頭；空白、重複與碰撞欄名自動補名，表頭範圍外的新欄位也不會遺失。
每個欄號的名稱配置後固定。隱藏工作表仍會索引；空白列與沒有資料列的工作表略過。
合併儲存格只讀左上角，不向下或向右填滿。

文字、數字、日期、時間、布林及錯誤值會格式化為文字。公式只讀上次儲存的快取結果；
無快取時輸出「無可用計算值（公式儲存格 A2）」之類的標記，不重新計算或更新外部連結。
無快取公式統計包含表頭前、表頭、資料區及隱藏工作表，每格計一次。

資料列保留實際 Excel 列號，例如：

```text
工作表：Sales

第 2 列｜產品：A｜營收：20
```

Row Packer 合併相鄰有效列至 `min(CHUNK_SIZE, EXCEL_MAX_CHUNK_CHARS)`，
不跨工作表或檔案、不拆單列。超過 CHUNK_SIZE 的單列可獨立成為 oversized Chunk，
但 RowRecord 與包含工作表前綴的 Chunk 都必須符合以下硬上限：

| 設定 | 預設值 | 定義 |
| --- | ---: | --- |
| `EXCEL_MAX_FILE_SIZE_MB` | 20 | 每份 XLSX 大小，每 MB 採 1024×1024 bytes |
| `EXCEL_MAX_SHEETS` | 30 | 每份活頁簿的工作表總數，包含空白及隱藏工作表 |
| `EXCEL_MAX_ROW_INDEX` | 50000 | 最大實際列座標，含表頭及只有格式的儲存格 |
| `EXCEL_MAX_COLUMN_INDEX` | 200 | 最大實際欄座標，含只有格式的儲存格 |
| `EXCEL_MAX_CELL_CHARS` | 3000 | 正規化後欄名與資料值各自獨立的字元上限 |
| `EXCEL_MAX_ROW_CHARS` | 4000 | 完整資料列，包含列號、欄名、值及分隔符 |
| `EXCEL_MAX_CHUNK_CHARS` | 4096 | 最終 Chunk，包含工作表前綴與換行 |

設定全部必須大於 0，且 `EXCEL_MAX_ROW_CHARS + 37 <= EXCEL_MAX_CHUNK_CHARS`。
工作表名稱超過 31 字元時拒絕解析。字元限制以 Python `len(text)` 驗收，不等於模型
Token 容量保證；模型端仍可能截斷內容。

任何檔案解析或限制檢查失敗都停止整批建庫，不截斷內容或建立部分索引。
同批次檔名經大小寫正規化後重複也會拒絕。工作表／活頁簿編輯保護可唯讀解析，
但不支援需要開啟密碼的加密活頁簿、XLS、XLSM、圖表圖片解析、多層表頭辨識或同表自動分區。

Chunk 預覽支援檔案、來源類型、位置、工作表與關鍵字篩選；工作表選單綁定檔案，
選擇全部檔案時停用。篩選只影響預覽。UI 分別加總 Excel 工作簿、全部／已索引／略過
工作表、有效資料列與無快取公式數；Excel 不混入 PDF／圖片頁數。

重新建庫成功後才替換知識庫，並清除舊問答、檢索紀錄及預覽篩選。失敗時保留舊索引
與畫面，顯示目前仍生效的檔案。第一版適用於查找產品、案件與資料列；不保證全表
加總、平均與排序等統計分析結果。既有 PDF Retrieval Evaluation 與 cache 格式不變。

### Excel 驗證

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m compileall app.py src tests scripts
```

測試涵蓋解析、合成公式快取、邊界、混合來源及 Streamlit 建庫成功／失敗狀態；
不下載或載入真實模型。人工驗證檔與生成方式見
[Excel fixture 說明](tests/fixtures/excel/README.md)。
目前缺少由 Excel／LibreOffice 儲存的 `formula_cached.xlsx`，該項測試會明確 skip；
合成快取測試不替代真實應用程式快取驗收。實際模型問答仍須以本機 Ollama 完成人工驗證。

## PostgreSQL + pgvector 知識庫儲存（選用）

設定 `VECTOR_STORE_BACKEND=pgvector` 後，知識庫保存在本機 Docker 中的 PostgreSQL：
建庫時寫入資料庫，問答直接以 pgvector 搜尋，重開 app 後自動載入，不需重新上傳。
預設仍為 `faiss`，未設定時行為與原本相同。

### 啟動資料庫

需先安裝並啟動 Docker Desktop。在專案資料夾執行：

```powershell
docker compose up -d
```

第一次啟動會下載 `pgvector/pgvector:pg17`，並自動建立資料表（`db/init/001_schema.sql`）
與整合測試用的 `rag_test` 資料庫。埠號只綁定 `127.0.0.1:5433`，區網無法連線。

### 設定

在 `.env` 加入：

```dotenv
VECTOR_STORE_BACKEND=pgvector
DATABASE_URL=postgresql://rag:rag_local_only@127.0.0.1:5433/rag
DATABASE_CONNECT_TIMEOUT_SECONDS=5
EMBEDDING_DIMENSION=1024
```

密碼 `rag_local_only` 只供本機使用，若修改請同時修改 `docker-compose.yml`。

### 行為

- 建庫：全部檔案、Chunk、向量、統計與預覽文字在同一個資料庫交易中寫入；任何步驟失敗都會完整回滾，保留舊知識庫。
- 問答：以 cosine 距離搜尋；bge-m3 向量已正規化，前 20 筆排序與 FAISS 相同。
- 重開：每個工作階段第一次開啟時自動載入生效中的知識庫。
  - Embedding 模型或維度與建庫時不同：拒絕載入，需重新建立。
  - 切分、OCR、VLM 或 Excel 設定不同：可使用，但顯示建議重建的警告。
  - 資料庫無法連線：app 照常開啟並顯示提示。
- 全 app 共用一份知識庫：在一個分頁重建或清空後，其他分頁送出問題時會先自動載入最新狀態，並請使用者重新送出。
- 「清空知識庫」按鈕（需二次確認）刪除資料庫中的全部知識庫。
- 每次建庫仍以整批檔案取代，不支援新增或刪除單一檔案。
- Retrieval Evaluation 與 Hybrid 驗收維持使用 FAISS，不受此設定影響。

### 常用指令

| 指令 | 作用 |
| --- | --- |
| `docker compose up -d` | 啟動資料庫 |
| `docker compose down` | 停止資料庫，保留資料 |
| `docker compose down -v` | 停止並刪除全部資料（含上傳文件內容） |
| `docker compose exec db psql -U rag -d rag` | 進入資料庫，`\dt` 列出資料表，`\q` 離開 |

若資料庫是在加入 `rag_test` 之前建立，執行一次：

```powershell
docker compose exec db psql -U rag -d rag -f /docker-entrypoint-initdb.d/002_create_test_database.sql
```

### 資料庫整合測試

未設定 `TEST_DATABASE_URL` 時整合測試自動略過。寫入類測試會清空資料表，
因此只接受名稱以 `_test` 結尾的資料庫：

```powershell
$env:TEST_DATABASE_URL = "postgresql://rag:rag_local_only@127.0.0.1:5433/rag_test"
.venv\Scripts\python.exe -m pytest tests/test_pg_store.py
```

## 專案結構

```text
local-rag-assistant/
├── app.py
├── docker-compose.yml
├── db/init/
│   ├── 001_schema.sql
│   └── 002_create_test_database.sql
├── scripts/
│   ├── download_evaluation_pdfs.ps1
│   └── evaluate_retrieval.py
├── evaluation/
│   └── dataset.json
├── src/rag/
│   ├── config.py
│   ├── document_loader.py
│   ├── image_renderer.py
│   ├── visual_prompt.py
│   ├── vlm_service.py
│   ├── evaluation.py
│   ├── evaluation_cache.py
│   ├── reranker.py
│   ├── vector_store.py
│   ├── pg_store.py
│   ├── prompt.py
│   └── rag_service.py
├── tests/
│   └── test_reranker.py
├── documents/
│   └── .gitkeep
├── storage/
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

主要檔案職責：

- `app.py`：Streamlit 入口，負責畫面呈現、上傳流程、知識庫建立、問答操作與結果顯示。
- `src/rag/config.py`：讀取 `.env` 與環境變數，集中管理 Ollama、模型、Chunk 與檢索參數。
- `src/rag/document_loader.py`：協調 PDF／圖片的原生文字、OCR 與 VLM 處理，建立 Text／Visual Chunks。
- `src/rag/image_renderer.py`：共用 PDF 頁面渲染、EXIF 方向修正、色彩轉換與等比例縮圖。
- `src/rag/ocr_service.py`：使用 PaddleOCR 辨識 PDF 頁面與圖片文字。
- `src/rag/visual_prompt.py`：集中管理具防 Prompt Injection 規則的 VLM Prompt 與版本。
- `src/rag/vlm_service.py`：呼叫 Ollama VLM、驗證結構化輸出並格式化視覺描述。
- `src/rag/evaluation.py`：驗證 Golden Dataset、判定 Retrieval Hit，並計算 Hit Rate@1、@3、@5、@8 與 MRR。
- `src/rag/vector_store.py`：建立 Ollama Embedding client，將 Chunks 寫入 FAISS，並提供相似度搜尋。
- `src/rag/pg_store.py`：PostgreSQL + pgvector 連線、schema 檢查、知識庫交易寫入、向量搜尋、重開載入與清空。
- `docker-compose.yml`、`db/init/`：本機 PostgreSQL + pgvector 容器與資料表定義。
- `src/rag/reranker.py`：延遲載入並快取 FlagEmbedding Reranker，負責第二階段評分與穩定排序。
- `src/rag/prompt.py`：集中管理系統提示詞與使用者提示詞格式，限制模型只能根據文件內容回答。
- `src/rag/rag_service.py`：協調檢索、Context 格式化、呼叫聊天模型與回傳回答來源。
- `tests/`：放置單元測試，涵蓋文件處理、Context 格式化與 Chunk 預覽分頁等邏輯。

## Windows 安裝與啟動

需要 Python 3.11 與已安裝的 [Ollama](https://ollama.com/)。以下指令請在專案根目錄的 PowerShell 執行。如果系統可使用 `py` 而沒有 `python`，請將下列指令中的 `python` 改成 `py -3.11`。

建立並啟用虛擬環境：

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

如果 PowerShell 阻擋啟用腳本，可執行：

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

安裝套件：

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

複製環境設定並視需要編輯：

```powershell
Copy-Item .env.example .env
```

若要使用視覺分析，需另外下載 VLM：

```powershell
ollama pull qwen3-vl:4b
```

可調整的環境參數：

```env
OLLAMA_BASE_URL=http://localhost:11434
EMBEDDING_MODEL=bge-m3
CHAT_MODEL=qwen3:4b
CHUNK_SIZE=500
CHUNK_OVERLAP=80
RERANKER_ENABLED=true
RERANKER_MODEL=BAAI/bge-reranker-v2-m3
RERANKER_USE_FP16=false
RETRIEVAL_TOP_K=20
TOP_K=8
OCR_MODE=auto
OCR_LANG=ch
OCR_MIN_TEXT_CHARS=30
OCR_DPI=300
OCR_ENABLE_IMAGES=true
VLM_ENABLED=false
VLM_MODEL=qwen3-vl:4b
VLM_MODE=auto
VLM_MAX_IMAGE_EDGE=1600
VLM_TIMEOUT_SECONDS=120
VLM_NUM_PREDICT=800
```

- `OLLAMA_BASE_URL`：Ollama 服務網址，預設為本機服務。
- `EMBEDDING_MODEL`：Embedding 模型名稱，用於將文字轉成語意向量。
- `CHAT_MODEL`：聊天模型名稱，用於根據檢索到的 Context 產生回答。
- `CHUNK_SIZE`：每個 Chunk 的目標字元數。
- `CHUNK_OVERLAP`：相鄰 Chunk 的重疊字元數，用於保留上下文連續性。
- `RERANKER_ENABLED`：是否啟用第二階段重排。設為 `false` 時不會載入 FlagEmbedding 或 Hugging Face 模型。
- `RERANKER_MODEL`：Hugging Face Reranker 模型名稱，預設 `BAAI/bge-reranker-v2-m3`。
- `RERANKER_USE_FP16`：是否使用 FP16；CPU 環境預設為 `false`。
- `RETRIEVAL_TOP_K`：FAISS 第一階段取回的候選 Chunk 數量，必須大於或等於 `TOP_K`。
- `TOP_K`：重排後真正提供給 Context 與 LLM 的 Chunk 數量。停用 Reranker 時則是 FAISS 直接取回數量。
- `OCR_MODE`：OCR 模式，可為 `auto`、`force` 或 `disabled`。自動模式只會 OCR 文字過少的 PDF 頁面。
- `OCR_LANG`：PaddleOCR 語言，預設 `ch`。
- `OCR_MIN_TEXT_CHARS`：自動模式下，單頁文字低於此字元數才執行 OCR。
- `OCR_DPI`：PDF 頁面轉圖片時使用的解析度。
- `OCR_ENABLE_IMAGES`：是否允許直接上傳 PNG/JPG 圖片做 OCR。
- `VLM_ENABLED`：是否啟用建庫階段的視覺分析；安全預設為 `false`。
- `VLM_MODEL`：Ollama VLM 名稱，預設 `qwen3-vl:4b`。
- `VLM_MODE`：`auto`、`all` 或 `disabled`。向量繪製的 PDF 圖表可能無法被 `auto` 偵測，此時請改用 `all`。
- `VLM_MAX_IMAGE_EDGE`：送入 VLM 前的圖片最長邊像素上限，不會放大原圖。
- `VLM_TIMEOUT_SECONDS`：單張圖片模型呼叫逾時秒數。
- `VLM_NUM_PREDICT`：VLM 結構化描述的最大輸出 Token 數。

介面中的「VLM 視覺分析」頁籤會顯示格式化描述、模型名稱與安全化的失敗原因。VLM 描述屬於模型生成內容，精確文字、金額、日期與型號仍應以原生文字／OCR 為主；本 MVP 不會在最終回答階段重新傳送原始圖片，也不永久保存圖片或 FAISS 索引。

若要使用 OCR，除 `requirements.txt` 之外，還需要依照本機 CPU/GPU 環境安裝 PaddlePaddle runtime。CPU 版可參考 PaddleOCR 官方安裝文件：

```powershell
python -m pip install paddlepaddle
```

下載本機模型（本專案不會自動下載）：

```powershell
ollama pull bge-m3
ollama pull qwen3:4b
```

不需要也不應執行 `ollama pull BAAI/bge-reranker-v2-m3`。Reranker 第一次啟用時會由 FlagEmbedding 自動下載至 Hugging Face 模型快取；下載時間取決於網路，CPU 載入與重排也會增加延遲及記憶體用量。

確認 Ollama 已啟動後執行：

```powershell
streamlit run app.py
```

## 執行測試

測試使用 Fake/Mock，不會連線到 Ollama，也不會下載模型：

```powershell
python -m pytest
```

也可進行 Python 語法檢查：

```powershell
python -m compileall app.py src tests scripts
```

## RAG Retrieval Evaluation

本專案提供一套與 Streamlit UI 完全分離的 Retrieval benchmark，用固定的
`documents/evaluation/*.pdf` 比較 FAISS Vector Similarity Search baseline 與 Reranker 重排結果。固定文件可讓每次調整參數後都使用相同語料，避免上傳內容不同而使實驗結果無法比較；正式問答流程仍只處理使用者在 Streamlit 上傳的 PDF，不會自動載入 benchmark 文件。

`evaluation/dataset.json` 是 Golden Dataset。每筆資料包含送進 Retriever 的 `question`、正確 Chunk 所屬的 `expected_source`，以及該 Chunk 必須包含的 `expected_text`。只有同一個取回的 Chunk 同時符合來源檔名與關鍵文字才算 Hit。

- **Hit Rate@1、@3、@5、@8、@RETRIEVAL_TOP_K**：依正確 Chunk 最早出現的排名，計算位於各排名門檻內的題數比例；最後一項使用完整 FAISS 候選數量。
- **MRR**（Mean Reciprocal Rank）：每題第一個正確 Chunk 排名的倒數平均；Rank 1 為 `1`、Rank 2 為 `0.5`，設定的 Top-K 中沒有正確 Chunk 則為 `0`。

Evaluation PDF 不會提交到 Git。第一次執行前，請從專案根目錄下載 NIST 官方文件並驗證 SHA-256：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/download_evaluation_pdfs.ps1
```

若檔案已存在且雜湊正確，腳本會直接跳過下載；若雜湊不同，只有在新檔案通過驗證後才會取代原檔。文件來源為 [NIST AI 100-1](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.100-1.pdf) 與 [NIST AI 600-1](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf)。請保留 NIST 文件名稱與來源標示。

下載完成後，兩份固定文件會位於：

```text
documents/evaluation/
├── NIST.AI.100-1.pdf
└── NIST.AI.600-1.pdf
```

確認 Ollama 已啟動且已安裝 `.env` 指定的 Embedding 模型後，在專案根目錄執行：

```powershell
python scripts/evaluate_retrieval.py
```

每次執行時，Script 都會重新載入專案根目錄的 `.env`，顯示本次實際採用的設定，並先驗證 Ollama 連線與 Embedding 模型能否產生向量。環境檢查通過後才會解析 PDF 和建立索引，因此模型名稱錯誤或 Ollama 未啟動時會立即停止並顯示原因。

Script 會沿用正式 RAG 的 PDF parser、Chunking、Ollama Embedding、FAISS 建索引與 `similarity_search()`，但不會呼叫聊天模型。每題只執行一次 FAISS 搜尋：原始 `RETRIEVAL_TOP_K` 候選順序計為 Baseline，同一候選集合的完整重排順序計為 Reranked；不會先截斷成正式問答的 `TOP_K`。為了計算固定的 Hit Rate@1、@3、@5、@8，`RETRIEVAL_TOP_K` 必須至少為 8。正式判定仍以 `expected_source` 與 `expected_text` 的嚴格字串比對為準，不會做文字正規化、模糊或語意比對。

輸出分為 `Baseline Retrieval`、`Reranked Retrieval` 與 `Difference`。前兩部分各列 Hit Rate 與 MRR，Difference 列出重排後相對 Baseline 的指標差值。若 `RERANKER_ENABLED=false`，Evaluation 只執行並輸出 Baseline，不建立或驗證 Reranker，也不產生假造的 Reranked 指標。

正式評估前會先確認每題來源 PDF、解析全文中的 `expected_text`，以及來源正確的單一 Chunk 是否完整包含該文字。輸出會列出未通過題號及 `SOURCE_NOT_FOUND`、`EXPECTED_TEXT_NOT_IN_PARSED_PDF`、`EXPECTED_TEXT_NOT_IN_ANY_CHUNK` 等原因；可評估題目若正確 Chunk 未進入 Top-K，會記為 `GOLD_CHUNK_NOT_IN_TOP_K`。摘要包含通過檢查題數、各 MISS 原因、逐題 Result/Rank/Source/MISS Reason、Hit Rate 與以全部題目為分母的 MRR。

Evaluation 專用 FAISS 快取位於 `storage/retrieval_evaluation/<cache-key>/`，包含 `index.faiss`、`documents.json` 與 `manifest.json`。快取鍵由 PDF 檔名與內容 SHA-256，以及 Embedding 模型、Embedding 維度、Chunk Size、Chunk Overlap、切分符號、Metadata/頁碼設定、PDF loader 與相關解析套件版本共同決定；任一項變更都會自動改用新快取並重建。載入時也會驗證檔案雜湊、向量維度及 Chunk 數量，失敗時安全重建。這個磁碟快取只用於 Retrieval Evaluation，不改變 Streamlit 工作階段內索引的既有行為。

Reranker 設定不會加入 FAISS cache key，因為它不改變 PDF、Chunk、Embedding 維度或 FAISS index；切換 Reranker 開關或模型後可繼續使用既有 Evaluation FAISS cache。

## 測試問題建議

可上傳公開且可解析文字的 PDF 測試問答效果。請勿將下載的 PDF 加入 Git。

建立知識庫後，可在「Chunk 預覽」分頁依檔案、頁碼與關鍵字篩選切塊內容；送出問題後，也可展開「查看實際檢索到的原始文字區塊」確認回答依據。

可嘗試以下類型的問題：

- 文件主要在說明什麼？
- 文件列出哪些重點或風險？
- 文件是否提到特定名詞、流程或限制？
- 文件有沒有提供某個問題的明確答案？

若問題超出文件內容，系統應回答「根據目前收錄的文件，找不到足夠資訊回答這個問題。」而不是自行補充文件外資訊。

## 常見問題

- 無法連線：確認 Ollama 應用程式已啟動，預設服務網址是 `http://localhost:11434`。
- 找不到模型：重新執行上述兩個 `ollama pull` 指令。
- Reranker 第一次執行較久：首次使用會從 Hugging Face 下載模型並建立本機快取；後續會重用快取與目前程序中的模型實例。
- 無法載入 Reranker：確認已安裝 `FlagEmbedding`、網路可連線至 Hugging Face，並確認 `RERANKER_MODEL` 名稱正確。若本機記憶體有限，可在 `.env` 設定 `RERANKER_ENABLED=false` 暫時停用。
- PDF 沒有文字：確認 `OCR_MODE` 不是 `disabled`，且已安裝 PaddleOCR 與 PaddlePaddle。
- PDF 解壓縮錯誤：若看到 `Error -3 while decompressing data: invalid code lengths set`，通常代表 PDF 內部壓縮資料不標準或部分損毀。可先確認是否仍能建立知識庫；若無法解析，請用瀏覽器或 PDF 閱讀器開啟後「列印成 PDF」重新輸出一份再上傳。
- 無法從資料庫載入知識庫：確認 Docker Desktop 已啟動，並在專案資料夾執行 `docker compose up -d`。
- `docker compose up -d` 出現 `ports are not available`：本機 5433 已被占用，請修改 `docker-compose.yml` 的對外埠號與 `DATABASE_URL`。
- 回答不正確：展開「實際檢索到的原始文字區塊」，先確認檢索結果是否包含答案，再調整 Chunk 或問題用詞。
# Hybrid Retrieval（v1.6.2）

新增可選的 BM25＋RRF 檢索流程：原始問題先經 BGE-M3／FAISS 語意檢索，
再經 BM25 中文與識別字檢索，融合排名後交給既有 Reranker。
Context 使用 `TOP_K`，預設 8；正式評測排名深度固定為 20。

```env
HYBRID_SEARCH_ENABLED=false
BM25_TOP_K=20
FUSION_TOP_K=30
RRF_K=60
BM25_K1=1.5
BM25_B=0.75
BM25_EPSILON=0.25
```

安裝 `requirements.txt` 後，可明確將 `.env` 的 `HYBRID_SEARCH_ENABLED` 改為 `true` 試用。
每次切換開關或修改 BM25 建庫參數，都須重啟並重新上傳建庫。
未取得有效 Acceptance 前，發布預設保持 `false`；手動啟用不代表品質已驗收。

來源與 Chunk 使用 SHA-256 身分，所有索引共用固定建庫順序。
同批次重複檔名或完全相同檔案內容會被拒絕。新庫完整建立成功才替換舊庫，
成功時清除舊問答與來源選取，失敗時保留舊庫和聊天。
BM25 沒有有效詞彙時允許建庫並顯示警告。正式查詢的可恢復元件錯誤會提示降級；
資料一致性與模型完整性錯誤一律中止。

固定資料位於 `evaluation/dataset.hybrid-v1.json`，包含兩份 NIST PDF 與合成 Excel，
共 50 題。執行四組比較、一次暖機及五次 Trial：

```powershell
.venv/Scripts/python.exe -B scripts/evaluate_retrieval.py --hybrid --config evaluation/config.hybrid-v6.json --run-purpose tuning --cache-root C:/Users/dsc/.cache
```

`config.hybrid-v6.json` 是與正式應用有效設定一致的候選設定，完整記錄解析、模型、BM25 與 Reranker 推論參數。

`acceptance` 使用相同命令，但必須在已提交且乾淨的 checkout、Repository 外的隔離 Python
環境執行，且實際依賴完全符合 Config 指定的環境 Manifest。模型、FAISS 衍生快取放在外部
cache root；評測不快取問題 Embedding 或各次 Trial 排名。結果存於
`evaluation/results/<dataset_version>/<config_id>/<run_id>.json`，不得覆寫。

品質 Gate 採精確分數，檢查整體非劣、精確識別字收益、語意退化限制與五次排名一致性。
BM25＋RRF P95 100 ms 是警示預算。只有通過且證明收益的 Acceptance 才可產生發布 Manifest
並以 Promotion commit 啟用預設；`--check-release` 可驗證既有發布 Manifest。

完整實作契約見 [Hybrid 規格](docs/hybrid-retrieval-spec-v1.6.2.md)。
