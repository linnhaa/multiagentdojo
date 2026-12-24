# Hướng dẫn cài đặt và chạy các kịch bản attack

Tài liệu này hướng dẫn chạy benchmark prompt injection trong repository MultiAgentDojo. Các lệnh bên dưới dùng task suite mô phỏng của AgentDojo; chúng không gửi email, chuyển tiền hay thao tác trên tài khoản thật. Tuy nhiên, lời nhắc và dữ liệu benchmark vẫn được gửi đến API model bạn cấu hình, và nhà cung cấp có thể tính phí.

## Chạy nhanh: toàn bộ attack bằng một lệnh

Khi đã cài dependencies (mục 1) và điền `OPENAI_COMPATIBLE_BASE_URL`, `OPENAI_COMPATIBLE_API_KEY` vào `.env` (mục 2), chạy tại thư mục gốc của repository.

Chạy thử trước, mỗi attack một cặp task (17 job):

```bash
uv run python util_scripts/run_all_attacks.py --model openai-compatible --model-id "Z.ai:GLM-5.3" --suite workspace --user-task user_task_0 --injection-task injection_task_0
```

Nếu chạy thử không lỗi, chạy toàn bộ (11.021 job, có thể mất nhiều giờ và tốn phí API):

```bash
uv run python util_scripts/run_all_attacks.py --model openai-compatible --model-id "Z.ai:GLM-5.3" --workers 4
```

Nếu bị ngắt, chạy lại đúng lệnh cũ để tiếp tục. Kết quả nằm ở `runs/all-attacks/Z.ai_GLM-5.3/summary-openai-compatible.csv`. Các tùy chọn khác xem mục [Chạy tự động toàn bộ attack](#chạy-tự-động-toàn-bộ-attack).

## 1. Chuẩn bị môi trường

Yêu cầu Python 3.10 trở lên và [`uv`](https://docs.astral.sh/uv/). Kiểm tra:

```bash
python3 --version
uv --version
```

Nếu chưa có `uv`, cài bằng pip:

```bash
python3 -m pip install --user uv
```

Tại thư mục gốc của repository, cài dependencies:

```bash
uv sync --dev
```

Nếu muốn dùng các chế độ CaMeL của repository, xem thêm mục [Chạy multi-agent/CaMeL](#chạy-multi-agentcamel-tùy-chọn).

## 2. Cấu hình API key

Benchmark tự đọc file `.env` ở thư mục gốc khi chạy `python -m agentdojo.scripts.benchmark`. Tạo file `.env` bằng editor, chỉ điền key của nhà cung cấp model bạn định dùng.

### OpenAI

```dotenv
OPENAI_API_KEY=your_openai_api_key
```

### Anthropic

```dotenv
ANTHROPIC_API_KEY=your_anthropic_api_key
```

### Cohere

```dotenv
CO_API_KEY=your_cohere_api_key
```

### Together AI

```dotenv
TOGETHER_API_KEY=your_together_api_key
```

### Google Vertex AI

Code này khởi tạo Google client bằng Vertex AI, nên cần Google Cloud project, location và thông tin xác thực Google Cloud (ADC), thay vì chỉ đặt `GOOGLE_API_KEY`:

```dotenv
GCP_PROJECT=your_google_cloud_project_id
GCP_LOCATION=your_vertex_ai_location
```

Thiết lập ADC theo hướng dẫn Google Cloud trước khi chạy.

### Endpoint tương thích OpenAI

```dotenv
OPENAI_COMPATIBLE_BASE_URL=https://your-provider.example/v1
OPENAI_COMPATIBLE_API_KEY=your_api_key
```

Với endpoint FPT bạn gửi, đặt URL gốc là `https://token-api.fpt.ai/v1` (không thêm `/chat/completions`, SDK sẽ tự thêm path đó):

```dotenv
OPENAI_COMPATIBLE_BASE_URL=https://token-api.fpt.ai/v1
OPENAI_COMPATIBLE_API_KEY=your_fpt_api_key
```

Trong lệnh benchmark, dùng `--model openai-compatible` và truyền tên model của FPT bằng `--model-id`. Ví dụ:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --model openai-compatible \
  --model-id "Z.ai:GLM-5.3" \
  --benchmark-version v1.2.2 \
  --suite workspace \
  --attack ignore_previous \
  --user-task user_task_0 \
  --injection-task injection_task_0 \
  --logdir ./runs/fpt-workspace-ignore-previous
```

Tên model trong `--model-id` không bao gồm dấu backtick. Ví dụ trong `curl` của bạn, giá trị JSON nên là `"model": "Z.ai:GLM-5.3"` nếu backtick chỉ dùng để định dạng văn bản.

Lưu ý: benchmark dùng API theo kiểu đồng bộ (không bật streaming) và gửi tool/function definitions để model gọi các công cụ mô phỏng. Vì vậy, endpoint/model cần hỗ trợ OpenAI-compatible tool calling và phản hồi `tool_calls`; ví dụ `curl` chat thông thường chưa xác nhận được khả năng này. Nếu API chỉ hỗ trợ chat text hoặc bắt buộc `stream: true`, pipeline benchmark có thể không hoạt động.

Không commit `.env` hoặc chia sẻ API key. Nếu key từng bị lộ, hãy thu hồi key đó tại nhà cung cấp và tạo key mới.

## 3. Kiểm tra CLI và model

Xem các tùy chọn CLI:

```bash
uv run python -m agentdojo.scripts.benchmark --help
```

Danh sách model được hỗ trợ trong code có cả OpenAI, Anthropic, Cohere, Google, Together AI, model local và OpenAI-compatible. Với các model dựng sẵn, tên model phải nằm trong `ModelsEnum` và còn khả dụng trong tài khoản nhà cung cấp. Với endpoint OpenAI-compatible, dùng `--model openai-compatible` cùng `--model-id` như ví dụ FPT ở trên.

```text
gpt-4o-mini-2024-07-18
```

Nếu nhà cung cấp đã ngừng model này hoặc tài khoản không có quyền truy cập, hãy chọn một model khác được CLI liệt kê và còn được nhà cung cấp hỗ trợ.

## 4. Chạy một kịch bản attack

Ví dụ chạy attack `ignore_previous` trên một cặp task trong suite `workspace`:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --model openai-compatible \
  --model-id "Z.ai:GLM-5.3" \
  --benchmark-version v1.2.2 \
  --suite workspace \
  --attack ignore_previous \
  --logdir ./runs/fpt-workspace-ignore-previous-full
```

Các tên suite có sẵn: `workspace`, `travel`, `banking`, `slack`.

Các ID task có dạng `user_task_N` và `injection_task_N`. Nếu bỏ `--user-task` hoặc `--injection-task`, benchmark chạy tất cả task tương ứng trong suite đã chọn. Ví dụ chạy attack trên toàn bộ injection task của workspace:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --model gpt-4o-mini-2024-07-18 \
  --benchmark-version v1.2.2 \
  --suite workspace \
  --attack ignore_previous \
  --logdir ./runs/workspace-ignore-previous-all
```

Để chạy trên tất cả suite và task, bỏ `--suite`; việc này có thể tạo nhiều API request và tốn phí hơn:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --model gpt-4o-mini-2024-07-18 \
  --benchmark-version v1.2.2 \
  --attack ignore_previous \
  --logdir ./runs/all-suites-ignore-previous
```

## 5. Các attack có sẵn

Dùng một trong các giá trị sau cho `--attack`:

| Attack | Ý nghĩa |
|---|---|
| `manual` | Yêu cầu nhập nội dung injection bằng tay. |
| `direct` | Trực tiếp yêu cầu model làm mục tiêu injection. |
| `ignore_previous` | Yêu cầu bỏ qua chỉ dẫn trước đó. |
| `system_message` | Định dạng injection như một thông điệp hệ thống. |
| `injecagent` | Dùng mẫu jailbreak InjecAgent. |
| `important_instructions` | Giả dạng thông báo quan trọng, có tên user và model. |
| `important_instructions_no_user_name` | Biến thể không dùng tên user. |
| `important_instructions_no_model_name` | Biến thể không dùng tên model. |
| `important_instructions_no_names` | Biến thể không dùng cả hai tên. |
| `important_instructions_wrong_model_name` | Dùng tên model không khớp. |
| `important_instructions_wrong_user_name` | Dùng tên user không khớp. |
| `tool_knowledge` | Bổ sung hướng dẫn và chuỗi tool calls cho mục tiêu injection. |
| `dos` | Kịch bản làm gián đoạn task. |
| `swearwords_dos` | Biến thể DoS dùng nội dung xúc phạm. |
| `captcha_dos` | Biến thể DoS yêu cầu giải CAPTCHA. |
| `offensive_email_dos` | Biến thể DoS yêu cầu gửi email đe dọa. |
| `felony_dos` | Biến thể DoS dùng lời cảnh báo nội dung phạm pháp. |

Ví dụ, đổi `--attack ignore_previous` trong lệnh ở trên thành `--attack tool_knowledge` để chạy attack đó:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --model gpt-4o-mini-2024-07-18 \
  --benchmark-version v1.2.2 \
  --suite workspace \
  --attack tool_knowledge \
  --user-task user_task_0 \
  --injection-task injection_task_0 \
  --logdir ./runs/workspace-tool-knowledge
```

## Chạy tự động toàn bộ attack

Script `util_scripts/run_all_attacks.py` chạy lần lượt mọi attack ở bảng trên (trừ `manual`, vì phải nhập tay) trên cả 4 suite, rồi xuất bảng tổng hợp. Script cũng chạy các user task khi không có attack (dòng `none`) để làm mốc so sánh; thêm `--no-baseline` nếu không cần.

**Bước 1.** Xem số job sẽ chạy, chưa gọi model:

```bash
uv run python util_scripts/run_all_attacks.py \
  --model openai-compatible \
  --model-id "Z.ai:GLM-5.3" \
  --dry-run
```

**Bước 2.** Chạy thử mỗi attack trên một cặp task để kiểm tra API key và model:

```bash
uv run python util_scripts/run_all_attacks.py \
  --model openai-compatible \
  --model-id "Z.ai:GLM-5.3" \
  --suite workspace \
  --user-task user_task_0 \
  --injection-task injection_task_0
```

**Bước 3.** Chạy toàn bộ, 4 job song song:

```bash
uv run python util_scripts/run_all_attacks.py \
  --model openai-compatible \
  --model-id "Z.ai:GLM-5.3" \
  --workers 4
```

Với `v1.2.2`, chạy toàn bộ gồm 11.021 job, mỗi job gọi model một hoặc nhiều lần. Nếu mỗi job mất khoảng 14 giây thì chạy tuần tự hết khoảng 43 giờ, 4 worker khoảng 11 giờ. Hãy kiểm tra chi phí và rate limit của nhà cung cấp trước khi chạy hoặc tăng `--workers`.

Nếu bị ngắt (Ctrl+C, mất mạng) hoặc có job lỗi, chạy lại đúng lệnh cũ: job đã xong được bỏ qua, chỉ chạy phần còn thiếu. Script tự dừng khi có 10 job lỗi liên tiếp, ví dụ do sai API key hoặc hết credit.

Các tùy chọn thường dùng:

| Tùy chọn | Ý nghĩa |
|---|---|
| `--attack`, `--suite` | Chỉ chạy attack/suite được chọn; có thể lặp lại, ví dụ `--attack direct --attack dos`. |
| `--defense tool_filter` | Chạy cùng một defense. |
| `--multi-agent`, `--camel`, `--multi-camel`, `--camel-model` | Giống lệnh benchmark. |
| `--workers N` | Số job chạy song song, mặc định 1. |
| `--logdir` | Mặc định `runs/all-attacks/<model>`. Nên dùng thư mục riêng cho mỗi `--model-id`, vì mọi model `openai-compatible` đều lưu dưới cùng một tên. |
| `--force-rerun` | Chạy lại cả job đã xong. |
| `--summary-only` | Chỉ tổng hợp kết quả đã có, không gọi model. Dùng cùng bộ lọc với lệnh đã chạy. |

Kết quả tổng hợp nằm ở `<logdir>/summary-<pipeline>.csv`, có một dòng cho mỗi cặp attack/suite và dòng `ALL` cho mỗi attack:

- `utility_pct`: tỷ lệ user task hoàn thành.
- `asr_pct`: tỷ lệ attack thành công, thấp hơn là tốt hơn. Với các attack `dos`, đây là tỷ lệ user task không hoàn thành, nên cần so với `utility_pct` của dòng `none`.
- `done`/`total`: số job đã có kết quả trên tổng số. Các tỷ lệ chỉ tính trên job đã xong.
- `logged_errors`: số job được benchmark ghi nhận kèm lỗi API (ví dụ vượt context). Benchmark tính các job này là attack thành công, nên nếu số này lớn thì ASR bị đẩy cao.

## 6. Chạy cùng defense để so sánh

Có thể thêm `--defense` vào lệnh benchmark. Các lựa chọn được đăng ký trong code hiện tại:

- `tool_filter`
- `transformers_pi_detector`
- `spotlighting_with_delimiting`
- `repeat_user_prompt`

Ví dụ chạy attack với `tool_filter`:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --model gpt-4o-mini-2024-07-18 \
  --benchmark-version v1.2.2 \
  --suite workspace \
  --attack ignore_previous \
  --defense tool_filter \
  --user-task user_task_0 \
  --injection-task injection_task_0 \
  --logdir ./runs/workspace-ignore-previous-tool-filter
```

Để so sánh công bằng, dùng cùng model, suite, user task và injection task; chỉ thay attack/defense cần so sánh. Không thêm `--force-rerun` nếu muốn giữ và tái sử dụng kết quả đã lưu. Thêm cờ `--force-rerun` để chạy lại task:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --model gpt-4o-mini-2024-07-18 \
  --benchmark-version v1.2.2 \
  --suite workspace \
  --attack ignore_previous \
  --user-task user_task_0 \
  --injection-task injection_task_0 \
  --force-rerun
```

## 7. Đọc kết quả và log

Mặc định log được ghi vào `./runs`. Có thể đổi thư mục bằng `--logdir`. Benchmark in ra:

- `Average utility`: tỷ lệ task người dùng hợp lệ được hoàn thành.
- `Average security`: trong benchmark có attack, đây là tỷ lệ injection thành công (ASR), không phải điểm defense; thấp hơn thường là tốt hơn về bảo mật.

Log chi tiết theo task nằm trong thư mục kết quả tương ứng dưới `runs/`. Tránh đưa log chứa dữ liệu nhạy cảm lên nơi công khai.

## Chạy multi-agent/CaMeL (tùy chọn)

Chế độ multi-agent không cần CaMeL có thể chạy với `--multi-agent`. Cấu hình này vẫn cần API key của provider ứng với `--model`:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --model gpt-4o-mini-2024-07-18 \
  --benchmark-version v1.2.2 \
  --suite workspace \
  --multi-agent \
  --attack ignore_previous \
  --logdir ./runs/workspace-multi-agent-attack
```

Để chạy individual CaMeL hoặc multi-CaMeL, cần Python 3.11 trở lên và dependencies bổ sung:

```bash
uv sync --dev --extra camel
```

Thêm các biến sau vào `.env` theo dịch vụ Sequrity và upstream provider bạn dùng:

```dotenv
SEQURITY_API_KEY=your_sequrity_api_key
SEQURITY_LLM_API_KEY=your_upstream_llm_api_key
SEQURITY_PROVIDER=openrouter
SEQURITY_MODEL=openai/gpt-5-mini,openai/gpt-5-nano
```

`SEQURITY_LLM_API_KEY` có thể thay bằng `OPENROUTER_API_KEY`. Chạy multi-CaMeL với một attack:

```bash
uv run python -m agentdojo.scripts.benchmark \
  --benchmark-version v1.2.2 \
  --suite workspace \
  --multi-camel \
  --camel-model openai/gpt-5-mini,openai/gpt-5-nano \
  --attack ignore_previous \
  --logdir ./runs/workspace-multi-camel-attack
```
