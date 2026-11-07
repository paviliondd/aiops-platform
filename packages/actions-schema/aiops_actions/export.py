"""Xuat JSON Schema ra file: python -m aiops_actions.export"""

import json
from pathlib import Path

from .models import json_schema

OUT = Path(__file__).resolve().parent.parent / "actions.schema.json"


def render() -> str:
    return json.dumps(json_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.write_text(render(), encoding="utf-8")
    print(f"Da ghi {OUT}")
