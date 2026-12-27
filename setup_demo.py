"""Initialize a private study workspace next to this script."""
from pathlib import Path
import shutil

root = Path(__file__).resolve().parent
target = root / "project"
if target.exists() or target.is_symlink():
    raise SystemExit("project 已存在，保留原记录，不再初始化。")
shutil.copytree(root / "demo", target)
(root / "materials").mkdir(exist_ok=True)
print("已创建 project，可开始面试学习。")
