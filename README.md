# Cognivance Data Platform

Nền tảng dữ liệu học tập chạy trọn trên máy cá nhân bằng Docker. Dữ liệu đi từ file CSV thô vào data lake (MinIO), được Airflow nạp vào kho PostgreSQL, dbt biến đổi thành star schema, rồi dashboard Streamlit đọc ra. Phía trên star schema có thêm hai lớp:

- `context registry`: một file YAML mô tả từng bảng, cột, metric, quan hệ và các lưu ý về ý nghĩa dữ liệu.
- `question templates`: danh sách câu hỏi phân tích, mỗi câu gắn với một câu SQL có tham số. Dashboard và CLI chỉ chạy SQL lấy từ đây, và mọi template được kiểm tra đối chiếu với registry.

Dữ liệu là bộ [Junyi Academy Online Learning Activity Dataset](https://www.kaggle.com/datasets/junyiacademy/learning-activity-public-dataset-by-junyi-academy) công khai trên Kaggle: khoảng 16 triệu lượt làm bài của khoảng 72.000 học sinh trên nền tảng học trực tuyến Junyi Academy (Đài Loan), từ tháng 8/2018 đến tháng 7/2019.

## Mục lục

1. [Bài toán](#bài-toán)
2. [Kiến trúc tổng quan](#kiến-trúc-tổng-quan)
3. [Luồng pipeline chi tiết](#luồng-pipeline-chi-tiết)
4. [Mô hình dữ liệu](#mô-hình-dữ-liệu)
5. [Context registry](#context-registry)
6. [Question templates](#question-templates)
7. [Cài đặt và chạy](#cài-đặt-và-chạy)
8. [Dùng Supabase làm kho dữ liệu](#dùng-supabase-làm-kho-dữ-liệu)
9. [CLI `cognivance`](#cli-cognivance)
10. [Dashboard](#dashboard)
11. [Kiểm thử và CI](#kiểm-thử-và-ci)
12. [Cấu trúc thư mục](#cấu-trúc-thư-mục)
13. [Thêm một câu hỏi mới](#thêm-một-câu-hỏi-mới)
14. [Hỏi đáp](#hỏi-đáp)
15. [Hướng phát triển](#hướng-phát-triển)
16. [Nguồn gốc](#nguồn-gốc)

## Bài toán

Bộ dữ liệu gồm ba file CSV, trong đó `Log_Problem.csv` nặng khoảng 3 GB. Ở dạng file, muốn trả lời câu hỏi đơn giản cũng phải nạp toàn bộ vào bộ nhớ. Ví dụ:

- Học sinh làm đúng ngay lần đầu thường xuyên đến mức nào?
- Mỗi mức độ khó tốn bao nhiêu lượt thử và gợi ý?
- Học sinh hoạt động nhiều nhất vào giờ nào trong ngày, ngày nào trong tuần?
- Kết quả thay đổi thế nào theo cấp học và theo lớp?
- Bài tập nào có tỉ lệ làm đúng lần đầu thấp nhất?

Dự án biến ba file đó thành star schema trong một kho dữ liệu có thể truy vấn, với quy trình nạp lặp lại được và có điều phối. Các câu hỏi trên được viết thành question template để ai cũng chạy lại được với cùng một định nghĩa metric.

## Kiến trúc tổng quan

```
  data/*.csv  (Info_UserData, Info_Content, Log_Problem)
      │
      │   Airflow DAG: ingest_junyi_data   (param: target = local | supabase)
      ▼
  ┌──────────────────────┐   task 2: upload_local_to_minio
  │ MinIO (data lake)    │   s3://junyi-raw/landing/*.csv
  └──────────┬───────────┘
             │   task 3: load_minio_to_postgres  (stream + COPY, không ghi đĩa)
             ▼
  ┌──────────────────────┐   task 1: run_db_migrations  → tạo schema raw
  │ PostgreSQL 15        │   raw.*      bản sao nguyên trạng của CSV (toàn TEXT)
  │ hoặc Supabase        │   staging.*  view dbt: làm sạch, ép kiểu, đổi tên
  │                      │   marts.*    bảng dbt: star schema
  └──────────┬───────────┘   task 4: dbt_run
             │
             ▼
  ┌──────────────────────┐      ┌──────────────────────────────────┐
  │ cognivance (Python)  │◄─────│ registry/context_registry.yml    │
  │  - ContextRegistry   │      │ registry/question_templates.yml  │
  │  - TemplateCatalog   │      └──────────────────────────────────┘
  └──────────┬───────────┘
             │  SQL có tham số (:name), đã kiểm tra với registry
      ┌──────┴───────┐
      ▼              ▼
  Streamlit app   CLI: python -m cognivance
  (app.py)
```

| Tầng | Công cụ | Ghi chú |
|---|---|---|
| Container | Docker Compose | Mọi service chung mạng `de-network` |
| Data lake | MinIO, image [`pgsty/silo`](https://hub.docker.com/r/pgsty/silo) | Bản fork cộng đồng, vì image MinIO chính thức không còn trên Docker Hub |
| Điều phối | Apache Airflow 2.10.5, chế độ `standalone` | Image tự build, có thêm `minio`, `psycopg2-binary` và dbt |
| Kho dữ liệu | PostgreSQL 15 (local) hoặc Supabase | Chọn theo từng lần chạy qua tham số `target` của DAG |
| Biến đổi | dbt-core 1.12 + dbt-postgres 1.11 | Nằm trong virtualenv riêng bên trong image Airflow |
| Lớp ngữ nghĩa | Package `cognivance` + YAML | Context registry và question templates |
| Dashboard | Streamlit 1.50 + Plotly | Chỉ đọc schema `marts` |

## Luồng pipeline chi tiết

DAG `ingest_junyi_data` nằm ở [dags/ingestion_junyi_dag.py](dags/ingestion_junyi_dag.py). DAG không có lịch chạy (`schedule_interval=None`), bạn kích hoạt bằng tay trên giao diện Airflow. Mỗi lần chạy nhận một tham số `target`, có giá trị `local` hoặc `supabase`, và cả bốn task đều dùng kho dữ liệu đó.

```
run_db_migrations  >>  upload_local_to_minio  >>  load_minio_to_postgres  >>  dbt_run
```

### Bước 1: `run_db_migrations`

Task tạo bảng `public.schema_migrations` nếu chưa có, đọc danh sách phiên bản đã áp dụng, rồi chạy lần lượt các file `.sql` trong [migrations/](migrations/) theo thứ tự tên. File nào chạy xong được ghi vào bảng theo dõi, lần sau sẽ bỏ qua. Nếu có lỗi, transaction rollback và task báo lỗi.

Hiện có một migration, [001_create_raw_schema_and_tables.sql](migrations/001_create_raw_schema_and_tables.sql). Nó tạo schema `raw` và ba bảng có đúng tên cột như header của CSV, tất cả kiểu `TEXT`.

Trước khi kết nối, hàm `get_warehouse()` kiểm tra `host`, `user`, `password` của target. Nếu chọn `supabase` mà thiếu biến môi trường, task dừng ngay với thông báo thiếu giá trị nào.

### Bước 2: `upload_local_to_minio`

Task đọc ba file trong `/opt/airflow/data` (thư mục `data/` của repo được mount vào container) và đẩy lên bucket `junyi-raw` với tiền tố `landing/`. Thiếu file nào thì task báo `FileNotFoundError`. Bucket do container `minio-init` tạo sẵn khi khởi động stack.

### Bước 3: `load_minio_to_postgres`

Với từng cặp (file, bảng):

1. `TRUNCATE` bảng `raw.*` tương ứng, nên chạy lại bao nhiêu lần kết quả vẫn như nhau.
2. Mở object trên MinIO dưới dạng stream (`get_object`) và bọc bằng `io.TextIOWrapper`. File không được ghi xuống đĩa hay nạp hết vào RAM.
3. Nếu target có giới hạn số dòng cho `Log_Problem` (`LOCAL_LOG_PROBLEM_ROW_LIMIT` hoặc `SUPABASE_LOG_PROBLEM_ROW_LIMIT`), stream được bọc thêm bằng `LineLimitedReader`, chỉ trả về header cùng N dòng đầu.
4. Đẩy stream vào `COPY ... FROM STDIN WITH CSV HEADER`, cơ chế nạp hàng loạt gốc của PostgreSQL.
5. In số dòng đã nạp ra log của task.

Cả ba bảng nằm trong một transaction, chỉ commit khi cả ba nạp xong.

### Bước 4: `dbt_run`

Task gọi `dbt run` bằng subprocess, truyền thông tin kết nối qua các biến `WAREHOUSE_*`. [dbt_project/profiles.yml](dbt_project/profiles.yml) đọc các biến này, nên file profile không chứa mật khẩu. Thông tin đăng nhập cũng không xuất hiện ở mục "Rendered Template" trên giao diện Airflow, vì không đi qua field có template. Thư mục `target/` và log của dbt được ghi vào `/tmp/dbt/<target>` thay vì thư mục project đang mount. Output của dbt được in từng dòng ra log của Airflow.

dbt dựng hai tầng:

- `staging` (view): mỗi bảng raw có một model làm sạch tương ứng. Chuỗi rỗng thành `NULL`, `'True'/'False'` thành boolean, chuỗi được ép sang số và ngày giờ, cột được đổi sang tên dễ hiểu.
- `marts` (bảng): star schema mà dashboard và question template truy vấn.

Macro [generate_schema_name.sql](dbt_project/macros/generate_schema_name.sql) giữ nguyên tên schema là `staging` và `marts`. Nếu không có macro này, dbt mặc định tạo `public_staging` và `public_marts`.

### Bước 5: đọc dữ liệu

Sau khi DAG chạy xong, dashboard và CLI đọc `marts.*` qua package `cognivance`: lấy template theo id, kiểm tra và ép kiểu tham số, rồi gửi SQL cùng tham số bind xuống PostgreSQL.

## Mô hình dữ liệu

### Tầng raw

| Bảng | Nguồn | Số cột |
|---|---|---|
| `raw.info_user_data` | `Info_UserData.csv` | 12 |
| `raw.info_content` | `Info_Content.csv` | 10 |
| `raw.log_problem` | `Log_Problem.csv` | 14 |

### Tầng staging

| Model | Việc chính |
|---|---|
| `stg_info_user_data` | `uuid` thành `user_id`; ép `user_grade`, `points`, `badges_cnt` sang số; suy ra `has_teacher` từ `has_teacher_cnt > 0` |
| `stg_info_content` | `ucid` thành `content_id`; chuỗi rỗng thành `NULL` cho độ khó, cấp học, cây chương trình `level1..4` |
| `stg_log_problem` | Tách `timestamp_tw` thành timestamp, ngày và giờ; giá trị thiếu: thời gian thành 0, số lần thử thành 1, số gợi ý thành 0 |

### Tầng marts (star schema)

| Bảng | Grain | Số dòng (dữ liệu đầy đủ) |
|---|---|---|
| `fct_student_problem_attempts` | Một dòng cho mỗi bài toán một học sinh đã làm | 16.217.311 |
| `dim_user` | Một dòng cho mỗi học sinh | 72.758 |
| `dim_content` | Một dòng cho mỗi bài tập | 1.330 |
| `dim_date` | Một dòng cho mỗi ngày, 2015 đến 2025 | 4.018 |
| `dim_time` | Một dòng cho mỗi giờ trong ngày | 24 |

Bảng fact nối với dimension qua surrogate key: `MD5()` của id gốc với user và content, `YYYYMMDD` với ngày, giờ 0 đến 23 với thời gian. Fact có thêm cột tính sẵn `is_first_attempt_correct` (đúng, đúng một lần thử, không dùng gợi ý).

```
              dim_user                 dim_date
                 │ user_sk                 │ date_sk
                 ▼                         ▼
   dim_content ──► fct_student_problem_attempts ◄── dim_time
     content_sk                              time_sk
```

## Context registry

File: [registry/context_registry.yml](registry/context_registry.yml). Code đọc file: [cognivance/registry.py](cognivance/registry.py).

Registry là nơi duy nhất ghi lại ý nghĩa của dữ liệu trong kho. Tên cột không nói hết được ý nghĩa: ví dụ `is_correct` trong Junyi nghĩa là đúng ngay lần đầu và không dùng gợi ý, chứ không phải "cuối cùng đã giải được". Registry ghi điều này lại một lần, và dashboard, CLI, tài liệu đều đọc từ đây.

Các phần trong file:

| Khóa | Nội dung |
|---|---|
| `dataset` | Nguồn, khoảng thời gian, múi giờ, mô tả bộ dữ liệu |
| `layers` | Ba tầng `raw`, `staging`, `marts`: schema, cách materialize, vai trò |
| `tables` | Từng bảng marts: schema, loại (fact/dimension), grain, model nguồn, danh sách cột kèm kiểu và mô tả |
| `relationships` | Các khóa ngoại từ fact sang dimension |
| `metrics` | Định nghĩa metric dùng chung (`total_attempts`, `avg_time_seconds`, `avg_attempts`, `avg_hints`, `pct_first_attempt_correct`) bằng biểu thức SQL |
| `caveats` | Lưu ý gắn với bảng hoặc cột: ý nghĩa của `is_correct`, Supabase chỉ chứa mẫu, dòng có `attempts_count = 0` |

`ContextRegistry` cung cấp:

- `validate()`: kiểm tra metric trỏ đúng bảng, quan hệ trỏ đúng cột, caveat trỏ tới bảng hoặc cột có thật.
- `describe(table)`: xuất mô tả bảng dạng Markdown (grain, nguồn, bảng cột, caveat). Dashboard dùng hàm này cho mục "Data dictionary". Bạn cũng có thể đưa kết quả vào tài liệu hoặc làm ngữ cảnh cho một LLM viết SQL.
- `caveats_for(ref)`: lấy các lưu ý của một bảng hoặc một cột.

Test [tests/test_registry_and_templates.py](tests/test_registry_and_templates.py) so registry với code dbt: mỗi model trong `dbt_project/models/marts/` phải có trong registry, và danh sách cột model SELECT ra phải khớp với các cột đã khai báo. Thêm hay đổi tên cột trong dbt mà không cập nhật registry thì test fail.

## Question templates

File: [registry/question_templates.yml](registry/question_templates.yml). Code: [cognivance/templates.py](cognivance/templates.py).

Mỗi template gồm:

```yaml
hardest_exercises:
  question: Which exercises have the lowest first-attempt success?
  description: Exercises ranked by first-attempt success, ignoring those with too few attempts.
  tables: [fct_student_problem_attempts, dim_content]     # phải có trong registry
  metrics: [total_attempts, pct_first_attempt_correct, avg_hints]
  caveats: []                                              # id caveat trong registry (tùy chọn)
  params:
    learning_stage: {type: str, default: all, enum: [all, elementary, junior, senior]}
    min_attempts:   {type: int, default: 1000, min: 1}
    limit:          {type: int, default: 20, min: 1, max: 200}
  sql: |
    SELECT ...
    WHERE (:learning_stage = 'all' OR c.learning_stage = :learning_stage)
    HAVING COUNT(*) >= :min_attempts
    LIMIT :limit
```

Tham số được bind bằng placeholder `:ten` của SQLAlchemy, không ghép chuỗi vào SQL. Trước khi bind, `QuestionTemplate.bind()` ép kiểu (`int`, `str`, `bool`), kiểm tra `enum`, `min`, `max`, điền giá trị mặc định, và từ chối tham số không khai báo. Cú pháp ép kiểu của Postgres như `attempts_count::TEXT` không bị nhầm là tham số.

`TemplateCatalog.validate(registry)` kiểm tra từng template:

- bảng trong `tables` có trong registry;
- mọi tên `marts.<bảng>` xuất hiện trong SQL đều có trong `tables` và đúng schema;
- `metrics` và `caveats` có trong registry;
- tham số dùng trong SQL đều được khai báo, và tham số khai báo đều được dùng;
- giá trị mặc định hợp lệ với kiểu và ràng buộc.

Các template hiện có:

| Id | Câu hỏi | Tham số |
|---|---|---|
| `kpi_overview` | Số liệu tổng: lượt làm, thời gian và gợi ý trung bình, tỉ lệ đúng lần đầu | |
| `effort_by_difficulty` | Mỗi mức độ khó tốn bao nhiêu lượt thử và gợi ý? | |
| `activity_by_hour` | Học sinh hoạt động nhiều nhất vào giờ nào? | |
| `activity_by_weekday` | Ngày nào trong tuần có nhiều lượt luyện tập nhất? | |
| `performance_by_stage` | Kết quả thay đổi thế nào theo cấp học? | |
| `attempts_distribution` | Bao nhiêu bài đúng ngay lần đầu, và khi sai thì học sinh thử bao nhiêu lần? | `max_bucket` (mặc định 5) |
| `hardest_exercises` | Bài tập nào có tỉ lệ đúng lần đầu thấp nhất? | `learning_stage`, `min_attempts`, `limit` |
| `performance_by_grade` | Học sinh lớp lớn hơn có làm đúng lần đầu nhiều hơn không? | |

## Cài đặt và chạy

### Yêu cầu

- Docker kèm plugin Compose v2 (`docker compose version` phải chạy được). Trên macOS dùng Colima thì cấp cho VM ít nhất 4 CPU và 8 GB RAM.
- Python 3.9 trở lên cho dashboard và CLI.
- Khoảng 10 GB đĩa trống: 3,4 GB CSV, cộng một bản trong MinIO và một bản trong PostgreSQL.

### 1. Tải dữ liệu

Tải bộ dữ liệu từ [Kaggle](https://www.kaggle.com/datasets/junyiacademy/learning-activity-public-dataset-by-junyi-academy) và đặt ba file vào `data/`:

```
data/Info_UserData.csv
data/Info_Content.csv
data/Log_Problem.csv
```

`data/` nằm trong `.gitignore`, nên các file này không bị commit.

### 2. Khởi động stack

```bash
cp .env.example .env
# Tạo Fernet key cho Airflow và dán vào AIRFLOW_FERNET_KEY trong .env
python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
docker compose up -d --build
```

Lần khởi động đầu, `minio-init` tạo bucket `junyi-raw` rồi thoát, còn Airflow migrate database metadata và tạo tài khoản admin theo `.env`.

| Service | Địa chỉ | Tài khoản mặc định |
|---|---|---|
| Airflow UI | http://localhost:8080 | `admin` / `admin` |
| MinIO console | http://localhost:9001 | `minioadmin` / `minioadmin` |
| MinIO S3 API | http://localhost:9000 | `minioadmin` / `minioadmin` |
| PostgreSQL | `localhost:5433`, database `warehouse` | `postgres` / `postgres` |

Đổi các mật khẩu này trong `.env` nếu stack chạy ở nơi khác ngoài máy cá nhân.

### 3. Chạy pipeline

Trên Airflow UI, bật DAG `ingest_junyi_data` và bấm Trigger DAG. Form hỏi `target`: giữ `local` để dùng container PostgreSQL. Khi cả bốn task chuyển xanh, ba schema `raw`, `staging`, `marts` đã sẵn sàng.

`WAREHOUSE_TARGET` trong `.env` là giá trị mặc định của form. Kho local nạp đủ 16 triệu dòng `Log_Problem`, trừ khi bạn đặt `LOCAL_LOG_PROBLEM_ROW_LIMIT` (ví dụ `500000` để chạy thử nhanh).

Muốn chạy dbt từ máy host thay vì trong Airflow:

```bash
cd dbt_project
dbt run --profiles-dir .
```

Không có biến `WAREHOUSE_*` thì profile tự trỏ về container local ở `localhost:5433`.

### 4. Chạy dashboard

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Không có file secrets thì app đọc kho local với thông tin mặc định trong `.env.example`. Muốn đổi, hoặc thêm Supabase:

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
```

Mỗi mục `[connections.<tên>]` là một nguồn dữ liệu. Khai báo cả `local` và `supabase` thì thanh bên hiện ô chọn Data source, mặc định là `local`. File `secrets.toml` nằm trong `.gitignore`.

## Dùng Supabase làm kho dữ liệu

Cùng một DAG có thể nạp vào Supabase (PostgreSQL trên cloud), để dashboard chạy online mà không cần Docker.

1. Trong Supabase, mở Connect và chép thông tin Session pooler. Host trực tiếp `db.<ref>.supabase.co` chỉ có IPv6, Docker thường không kết nối được.
2. Điền vào `.env`:

   ```bash
   SUPABASE_HOST=aws-0-<region>.pooler.supabase.com
   SUPABASE_PORT=5432
   SUPABASE_DB=postgres
   SUPABASE_USER=postgres.<project-ref>
   SUPABASE_PASSWORD=<mật khẩu database>
   SUPABASE_SSLMODE=require
   SUPABASE_LOG_PROBLEM_ROW_LIMIT=500000
   ```

3. Tạo lại container Airflow để nhận biến mới: `docker compose up -d airflow`.
4. Trigger DAG với `target = supabase`. Muốn đặt làm mặc định thì đặt `WAREHOUSE_TARGET=supabase`.

Gói miễn phí của Supabase giới hạn database ở 500 MB, còn dữ liệu đầy đủ cần khoảng 6 GB. Với `SUPABASE_LOG_PROBLEM_ROW_LIMIT=500000`, cả kho khoảng 225 MB. File CSV không sắp theo ngày nên 500.000 dòng đầu vẫn rải khắp cả năm. Registry có caveat `supabase_sample` ghi lại điều này: số tuyệt đối trên Supabase không so được với kho local, còn tỉ lệ thì gần nhau.

### Đưa dashboard lên Streamlit Community Cloud

Dashboard public nên dùng role chỉ đọc. Chạy một lần trong SQL Editor của Supabase:

```sql
CREATE ROLE junyi_reader WITH LOGIN PASSWORD '<mật khẩu mạnh>';
GRANT USAGE ON SCHEMA marts TO junyi_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA marts TO junyi_reader;
-- dbt tạo lại bảng mỗi lần chạy; dòng này giữ quyền đọc cho bảng mới
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA marts GRANT SELECT ON TABLES TO junyi_reader;
```

Trên [share.streamlit.io](https://share.streamlit.io), tạo app từ repo này, nhánh `main`, file `app.py`. Package `cognivance` và thư mục `registry/` nằm ở gốc repo nên app import được mà không cần cài thêm. Trong Advanced settings, mục Secrets, dán:

```toml
[connections.supabase]
dialect = "postgresql"
host = "aws-0-<region>.pooler.supabase.com"
port = 5432
database = "postgres"
username = "junyi_reader.<project-ref>"
password = "<mật khẩu junyi_reader>"
query = { sslmode = "require" }
```

App cũng nhận các biến `SUPABASE_HOST`, `SUPABASE_USER`, `SUPABASE_PASSWORD` (và tùy chọn `SUPABASE_PORT`, `SUPABASE_DB`, `SUPABASE_SSLMODE`) dưới dạng secret cấp cao nhất hoặc biến môi trường. Kết quả truy vấn được cache đến khi app khởi động lại, nên sau mỗi lần chạy DAG cần reboot app.

## CLI `cognivance`

```bash
pip install -r requirements.txt

python -m cognivance list                       # liệt kê template và tham số mặc định
python -m cognivance show hardest_exercises -p learning_stage=junior -p limit=10
python -m cognivance validate                   # kiểm tra registry và template
python -m cognivance context dim_content        # in mô tả bảng dạng Markdown
python -m cognivance run performance_by_grade   # chạy template trên kho, in kết quả
```

`run` kết nối theo thứ tự: `--url`, biến `WAREHOUSE_URL`, rồi kho local `postgresql+psycopg2://postgres:postgres@localhost:5433/warehouse`. Ví dụ với Supabase:

```bash
python -m cognivance run kpi_overview \
  --url "postgresql+psycopg2://junyi_reader.<ref>:<pass>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require"
```

Thêm `--lang vi` trước tên lệnh để in câu hỏi và mô tả bảng bằng tiếng Việt, ví dụ `python -m cognivance --lang vi context dim_user`.

Mã thoát: `0` khi thành công, `1` khi `validate` tìm ra lỗi, `2` khi template hoặc tham số không hợp lệ.

## Dashboard

[app.py](app.py) không chứa SQL viết cứng. Mọi truy vấn đi qua hàm `ask(template_id, **params)`, và tiêu đề của nhiều mục lấy thẳng từ trường `question` của template.

| Mục | Template |
|---|---|
| KPI đầu trang: tổng lượt làm, thời gian trung bình, số gợi ý trung bình, tỉ lệ đúng lần đầu | `kpi_overview` |
| Công sức theo độ khó | `effort_by_difficulty` |
| Hoạt động theo giờ trong ngày | `activity_by_hour` |
| Kết quả theo cấp học | `performance_by_stage` |
| Đúng lần đầu và số lần thử lại | `attempts_distribution` |
| Hoạt động theo thứ trong tuần | `activity_by_weekday` |
| Kết quả theo lớp | `performance_by_grade` |
| Bài tập khó nhất, lọc theo cấp học và số lượt tối thiểu | `hardest_exercises` |
| Data dictionary | `ContextRegistry.describe()` cho từng bảng |

### Chuyển ngôn ngữ English / Tiếng Việt

Góc phải tiêu đề có nút chuyển giữa English và Tiếng Việt. Khi đổi ngôn ngữ, mọi chữ trên trang đổi theo: tiêu đề, KPI, câu hỏi của từng mục, trục và chú thích biểu đồ, tên cột trong bảng, ô lọc, và cả data dictionary. Giá trị trong dữ liệu cũng được dịch khi hiển thị (`hard` thành "Khó", `elementary` thành "Tiểu học", `Monday` thành "Thứ Hai"). Bộ lọc và phép tính vẫn dùng giá trị gốc, nên số liệu ở hai ngôn ngữ giống nhau.

Ngôn ngữ đang chọn được lưu trên URL, nên link `http://localhost:8501/?lang=vi` mở thẳng bản tiếng Việt. Không có tham số thì trang mở bằng tiếng Anh.

Bản dịch nằm ở hai chỗ:

- [cognivance/i18n.py](cognivance/i18n.py): chuỗi giao diện (`UI`), tên cột khi hiển thị (`FIELDS`) và giá trị dữ liệu (`VALUES`).
- [registry/translations/vi.yml](registry/translations/vi.yml): câu hỏi và mô tả của từng template, grain và mô tả cột của từng bảng, nội dung caveat.

Tiếng Anh trong `context_registry.yml` và `question_templates.yml` vẫn là bản gốc. Khóa nào thiếu bản dịch thì hiển thị tiếng Anh. Test trong [tests/test_i18n.py](tests/test_i18n.py) fail nếu thêm template, bảng, cột hoặc caveat mà chưa dịch, hoặc nếu bản dịch còn trỏ tới khóa đã bị xóa. Muốn thêm ngôn ngữ khác: thêm mã vào `LANGUAGES`, thêm bản dịch vào `UI`, `FIELDS`, `VALUES`, và tạo `registry/translations/<mã>.yml`.

## Kiểm thử và CI

```bash
pip install -r requirements-dev.txt
python -m cognivance validate
pytest -q
```

Bộ test không cần database. Nó kiểm tra:

- registry tự nhất quán, và mọi template hợp lệ với registry;
- registry có đủ mọi model marts của dbt, và cột khai báo khớp với cột model SELECT ra;
- render template điền mặc định, ép kiểu tham số, và từ chối giá trị ngoài `enum`, `min`, `max`, sai kiểu hoặc không khai báo;
- `::TEXT` không bị hiểu nhầm là tham số;
- các lệnh CLI trả đúng mã thoát;
- mọi chuỗi giao diện có đủ hai ngôn ngữ, và `vi.yml` dịch đủ template, bảng, cột, caveat.

GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) chạy `validate`, `pytest` và compile `app.py` cùng DAG ở mỗi lần push và pull request.

## Cấu trúc thư mục

```
.
├── app.py                         # Dashboard Streamlit, chạy SQL từ question templates
├── cognivance/
│   ├── __init__.py
│   ├── __main__.py                # CLI: list, show, validate, context, run
│   ├── i18n.py                    # Chuỗi English/Tiếng Việt và bộ dịch
│   ├── registry.py                # ContextRegistry: đọc và kiểm tra context_registry.yml
│   └── templates.py               # TemplateCatalog: đọc, bind tham số, kiểm tra template
├── registry/
│   ├── context_registry.yml       # Bảng, cột, metric, quan hệ, caveat
│   ├── question_templates.yml     # Câu hỏi phân tích và SQL có tham số
│   └── translations/vi.yml        # Bản dịch tiếng Việt cho registry và template
├── dags/
│   └── ingestion_junyi_dag.py     # Migration → MinIO → COPY vào Postgres → dbt run
├── migrations/
│   └── 001_create_raw_schema_and_tables.sql
├── dbt_project/
│   ├── dbt_project.yml
│   ├── profiles.yml               # Đọc biến WAREHOUSE_*, không chứa mật khẩu
│   ├── macros/generate_schema_name.sql
│   └── models/
│       ├── staging/               # sources.yml + stg_* (view)
│       └── marts/                 # dim_* và fct_* (bảng)
├── tests/
│   ├── test_i18n.py
│   └── test_registry_and_templates.py
├── data/                          # Đặt CSV ở đây (git-ignored)
├── .github/workflows/ci.yml
├── docker-compose.yml             # postgres, minio, minio-init, airflow
├── Dockerfile                     # Image Airflow có thêm package và dbt
├── requirements.txt               # Package cho dashboard và CLI
├── requirements-dev.txt           # Thêm pytest
├── requirements-airflow.txt       # Package cài vào image Airflow
├── .streamlit/secrets.toml.example
└── .env.example
```

## Thêm một câu hỏi mới

1. Nếu câu hỏi cần cột hoặc bảng mới, sửa model dbt trước, rồi khai báo cột đó trong `context_registry.yml`. Cần metric mới thì thêm vào mục `metrics`.
2. Thêm một mục vào `question_templates.yml` với `question`, `tables`, `sql`, và `params` nếu có.
3. Chạy `python -m cognivance validate` và `pytest -q`.
4. Xem SQL sau khi bind bằng `python -m cognivance show <id>`, chạy thử bằng `python -m cognivance run <id>`.
5. Muốn hiện trên dashboard thì gọi `ask("<id>", ...)` trong `app.py`.

## Hỏi đáp

### Sao lại đưa CSV lên MinIO trước, không nạp thẳng vào Postgres?

Pipeline làm theo mô hình thường gặp ở môi trường production: file thô được đặt vào object storage (S3, GCS...), rồi kho dữ liệu nạp từ đó. Vùng landing giữ một bản gốc không bị sửa, việc nạp lại không phụ thuộc file trên laptop của ai, và bước nạp kho trở thành "đọc từ S3". MinIO dùng chung API với S3 nên code này chạy được với AWS S3.

### Sao mọi cột trong `raw` đều là `TEXT`?

Tầng raw là bản sao nguyên trạng nên không được từ chối dòng nào. Nếu một cột là `INTEGER` mà file có chuỗi rỗng hay giá trị lỗi, `COPY` sẽ hủy cả lần nạp. Việc ép kiểu và làm sạch nằm ở model staging của dbt, nơi lỗi hiện ra và sửa được bằng SQL.

### Sao dùng `COPY` thay vì pandas hay `INSERT`?

`COPY ... FROM STDIN` là cơ chế nạp hàng loạt gốc của PostgreSQL, nhanh hơn nhiều so với insert từng dòng. DAG stream file từ MinIO thẳng vào `COPY`, không lưu xuống đĩa hay giữ trong bộ nhớ. Điều này quan trọng với file `Log_Problem.csv` 3 GB.

### Sao dùng `pgsty/silo` thay vì image MinIO chính thức?

Năm 2025 MinIO ngừng phát hành image Docker cho cộng đồng, sau đó dự án được archive. `minio/minio` và `minio/mc` không còn pull được từ Docker Hub, còn `quay.io` yêu cầu đăng nhập. `pgsty/silo` là bản fork vẫn được duy trì, dùng chung biến môi trường, lệnh `server` và có sẵn `mc` để tạo bucket. Image được ghim vào một tag release cụ thể để việc nâng cấp là chủ động.

### Sao staging là view còn marts là bảng?

Model staging chỉ làm sạch nhẹ, mỗi model ứng với một bảng raw. Để là view thì rẻ và luôn khớp với raw. Marts là thứ dashboard truy vấn, và bảng fact có 16 triệu dòng, nên được lưu thành bảng để truy vấn nhanh.

### Sao dashboard không có "cần bao nhiêu lần thử để giải xong một bài"?

Dữ liệu không trả lời được câu đó. Trong Junyi, `is_correct` nghĩa là đúng ngay lần đầu và không dùng gợi ý. Gần như mọi dòng có `is_correct = True` chỉ có đúng một lần thử, và không có trường nào cho biết cuối cùng bài có được giải hay không. Biểu đồ "số lần thử để giải xong" dựa trên `is_correct` sẽ cho ra 1 với mọi người. Registry ghi điều này ở caveat `is_correct_semantics`, và template `attempts_distribution` gắn caveat đó.

### Sao cần context registry khi dbt đã có `schema.yml`?

`schema.yml` của dbt mô tả model cho người dùng dbt. Registry phục vụ phía tiêu thụ dữ liệu: nó chứa định nghĩa metric, quan hệ và caveat mà question template, dashboard và CLI dùng trực tiếp lúc chạy, và nó được kiểm tra chéo với cả template lẫn model dbt trong test. Sau này có thể sinh `schema.yml` từ registry để chỉ giữ một nguồn mô tả.

## Hướng phát triển

DAG hiện không có lịch và Airflow chạy trên laptop. Bộ Junyi chỉ được công bố một lần, là ảnh chụp một năm, nên nạp một lần là đủ. Với nguồn dữ liệu thay đổi hằng ngày, các bước tiếp theo sẽ là:

- Chạy Airflow trên dịch vụ managed (Astronomer, Amazon MWAA, Google Cloud Composer) với lịch hằng ngày.
- Lấy dữ liệu từ API thay cho CSV local, đặt vào object storage để phần còn lại của pipeline xử lý như hiện nay.
- Nạp tăng dần: chỉ thêm dữ liệu của ngày mới thay vì truncate rồi nạp lại `raw`, và chuyển bảng fact sang model dbt dạng incremental.
- Thêm dbt test (`not_null`, `unique`, `relationships`) sinh từ context registry, và chạy `dbt test` như một task sau `dbt_run`.
- Dùng `ContextRegistry.describe()` làm ngữ cảnh cho một LLM chuyển câu hỏi tiếng tự nhiên thành lời gọi question template có sẵn, thay vì để LLM tự viết SQL.

## Nguồn gốc

Phần pipeline (DAG Airflow, migration, dbt, Docker Compose, dashboard Streamlit) dựa trên dự án [BarbDMC/learning-junyi-pipeline](https://github.com/BarbDMC/learning-junyi-pipeline). Repo này thêm context registry, question templates, package `cognivance` cùng CLI, bộ test và CI, và chuyển dashboard sang chạy qua question templates.

Dữ liệu: Junyi Academy Foundation, [Learning Activity Public Dataset by Junyi Academy](https://www.kaggle.com/datasets/junyiacademy/learning-activity-public-dataset-by-junyi-academy) trên Kaggle. Xem điều khoản sử dụng trên trang Kaggle trước khi phân phối lại dữ liệu.
