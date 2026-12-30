"""Append a timestamped development checkpoint, never raw operational data."""
import argparse
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

parser=argparse.ArgumentParser()
parser.add_argument('message')
args=parser.parse_args()
root=Path(__file__).resolve().parents[1]
path=root/'dev-notes/PROGRESS-LOG.md'
if not path.exists():
    path.write_text('# Nhật ký phát triển\n\nCác checkpoint dùng múi giờ Asia/Ho_Chi_Minh. Đây là log phát triển, không thay thế audit runtime. Không ghi credential, prompt hoặc log cluster thô vào đây.\n\n')
with path.open('a') as out:
    out.write(f"- **{datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).strftime('%Y-%m-%d %H:%M:%S %Z')}** — {args.message}\n")
