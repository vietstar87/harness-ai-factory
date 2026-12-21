# Nhà máy phần mềm tự động theo ISO (khung Pha 0)

Bộ khung chạy được của nhà máy: tác tử AI làm toàn bộ việc kỹ thuật, harness dẫn hướng và kiểm tra, con người chỉ duyệt ở 4 cổng G1 đến G4. Thiết kế đầy đủ nằm trong tài liệu "Bản thiết kế Nhà máy phần mềm tự động theo ISO".

## Chạy thử trong 1 phút (tác tử giả lập, không tốn phí)

```bash
pip install pytest
python -m factory new runs/chia-tien --request examples/calculator/request.md
python -m factory run runs/chia-tien            # dừng ở cổng G1
cat runs/chia-tien/approvals/G1-packet.md        # gói duyệt một trang
python -m factory approve runs/chia-tien G1 --by "Viet"
python -m factory run runs/chia-tien            # ... lặp lại tới G4
python -m factory verify runs/chia-tien          # kiểm tra nhật ký kiểm toán
```

Ở giai đoạn S5, tác tử developer giả lập cố ý làm tròn sai ở lần đầu; cảm biến kiểm thử bắt lỗi và tác tử tự sửa ở lần thứ hai. Đó là vòng lặp AI (Plan, Do, Check, Act) chạy thật.

## Chạy với tác tử Claude thật

```bash
npm install -g @anthropic-ai/claude-code    # cần ANTHROPIC_API_KEY
python -m factory new runs/san-pham-moi --request duong/dan/yeu-cau.md
python -m factory run runs/san-pham-moi --agent claude --max-budget-usd 5
```

## Cấu trúc

| Đường dẫn | Vai trò |
| --- | --- |
| `factory/pipeline.json` | 7 giai đoạn theo ISO/IEC/IEEE 12207: tác tử, đầu ra, cảm biến, cổng |
| `factory/orchestrator.py` | Máy trạng thái, vòng lặp tự sửa (tối đa 5 lần), cổng duyệt, chuyển cho người |
| `factory/agents.py` | Tác tử theo vai trò: `ClaudeAgent` (thật) và `MockAgent` (giả lập) |
| `factory/sensors.py` | Cảm biến: đủ mục tài liệu, chất lượng yêu cầu 29148, truy vết, khoá test, quét bí mật, pytest, SBOM |
| `factory/trace.py` | Harness tự sinh ma trận truy vết (RTM) và SBOM CycloneDX |
| `factory/audit.py` | Nhật ký kiểm toán chuỗi băm, phát hiện sửa xoá |
| `templates/` | Mẫu tài liệu StRS, SRS, SAD, STP, STR, RN theo ISO 15289/29148/42010/29119 |
| `AGENTS.md` | Quy tắc bắt buộc cho mọi tác tử (phần dẫn hướng của harness) |
| `tests/` | Kiểm thử chính harness: chống sửa test, chống sửa nhật ký, luồng từ chối |
| `.github/workflows/factory.yml` | Tự kiểm harness mỗi push; chạy nhà máy trên GitHub Actions |

## Một lần chạy tạo ra gì

```
runs/<tên>/
  request.md, AGENTS.md
  docs/        StRS, SRS, SAD, STP, STR, RTM, RN, SBOM.json
  product/     src/ và tests/ của sản phẩm
  evidence/    pytest.txt, junit.xml (bằng chứng gốc)
  approvals/   G1..G4-packet.md (gói duyệt) và G1..G4.json (quyết định)
  audit.jsonl  mọi hành động của tác tử, cảm biến và người, có chuỗi băm
  state.json   trạng thái máy trạng thái
```

## Giới hạn của Pha 0

- Cảm biến đang viết cho sản phẩm Python; sản phẩm ngôn ngữ khác cần thêm cảm biến build và test tương ứng.
- Chưa có SAST thật (Semgrep, Bandit) và chưa ký số bản build; đó là việc của Pha 2.
- Cổng duyệt đang ghi bằng dòng lệnh; nên chuyển sang duyệt pull request có chữ ký trên GitHub.
