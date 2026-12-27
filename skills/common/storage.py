"""两个 Skill 共用的文件事务。项目根目录由调用者明确指定。"""
import base64
import hashlib
import json
import os
import re
import uuid
import zipfile
from pathlib import Path
from datetime import datetime

M = "04-学习管理/"
PROGRESS, PLANS, SESSION = (M+s+".json" for s in ("progress", "plans", "session"))
INDEX, SETTINGS = M+"index.json", M+"settings.json"
HANDOFF = "AI_HANDOFF.md"
JOURNAL = M+".pending.json"

def require(test, message):
    if not test:
        raise SystemExit(message)

def stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")

def uid():
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+uuid.uuid4().hex[:6]

def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2)+"\n"

def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None

def allowed(name, create):
    if name in {PROGRESS, PLANS, SESSION, INDEX, HANDOFF, "学习进度.md"}:
        return True
    if name.startswith(("02-AI详细知识库/", "03-个人复习资料/")):
        return name.endswith(".md")
    if create and name.startswith(M+"checkpoints/"):
        return name.endswith(".json")
    if create and name.startswith("01-原始资料/导入/"):
        return name.lower().endswith((".json",".png",".jpg",".jpeg",".webp",".gif"))
    return False

class Store:
    def __init__(self, root, write=False, recover=False):
        self.root=Path(root).resolve(strict=True)
        self.before={}
        self.updates={}
        self.lock=None
        require(self.path(INDEX).is_file(), "未找到指定项目的题库索引")
        if write:
            # 进程退出后由系统释放，空锁文件可保留
            self.lock=self.path(M+".study.lock").open("a+b")
            try:
                if os.name=="nt":
                    import msvcrt
                    self.lock.seek(0)
                    msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:
                raise SystemExit("另一个进程正在写入，稍后再试")
        if self.path(JOURNAL).exists():
            require(recover and write, "上次保存未完成。先运行 recover 核对并续写，禁止重新计分。")
            self.finish()

    def path(self,name):
        require(isinstance(name,str) and all(s not in ("",".","..") and s==s.rstrip(". ")
                and not re.search(r'[\\:*?"<>|\x00-\x1f]',s) and not Path(s).is_reserved()
                for s in name.split("/")), "不安全的项目相对路径 "+str(name))
        p=self.root/name
        require(p.resolve()==p and p.resolve().is_relative_to(self.root), "路径越界或经过链接 "+name)
        return p

    def raw(self,name):
        p=self.path(name)
        return p.read_bytes() if p.is_file() else None

    def read(self,name):
        if name in self.updates:
            return self.updates[name]
        if name not in self.before:
            self.before[name]=self.raw(name)
        return self.before[name]

    def text(self,name):
        value=self.read(name)
        require(value is not None, "缺少文件 "+name)
        return value.decode("utf-8-sig").replace("\r\n","\n")

    def load(self,name):
        return json.loads(self.text(name))

    def put(self,name,data):
        prior=self.read(name)
        require(self.lock and allowed(name,prior is None),"写入超出范围 "+name)
        if isinstance(data,str):
            data=data.encode("utf8")
        if data!=prior:
            self.updates[name]=data

    def save(self,name,obj):
        self.put(name,dumps(obj))

    def backup(self):
        require(self.lock and not self.path(JOURNAL).exists(),"保存进行中")
        name=M+"backups/"+uid()+".zip"
        target=self.path(name)
        target.parent.mkdir(exist_ok=True)
        tmp=target.with_suffix(".part")
        with zipfile.ZipFile(tmp,"x",zipfile.ZIP_DEFLATED) as z:
            for f in sorted(self.root.rglob("*")):
                key=f.relative_to(self.root).as_posix()
                if key.startswith(M+"backups/") or key==M+".study.lock" or key.endswith(".tmp"):
                    continue
                if f.is_file():
                    z.write(self.path(key),key)
        with zipfile.ZipFile(tmp) as z:
            require(z.testzip() is None and all(z.read(n)==self.raw(n) for n in z.namelist()),"备份校验失败")
        tmp.replace(target)
        return name

    def atomic(self,name,data,expected):
        path=self.path(name)
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_name("."+uuid.uuid4().hex+".tmp")
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        require(digest(self.raw(name))==expected,"写入冲突，保留现场 "+name)
        tmp.replace(path)
        require(self.raw(name)==data,"写后核验失败 "+name)

    def commit(self):
        require(self.lock,"只读模式")
        entries=[]
        for name,data in self.updates.items():
            entries.append(dict(file=name,old=digest(self.before[name]),new=digest(data),
                               data=base64.b64encode(data).decode("ascii")))
        if not entries:
            return
        for name,old in self.before.items():
            require(self.raw(name)==old,"出现并发编辑，未提交 "+name)
        self.atomic(JOURNAL,dumps({"version":1,"entries":entries}).encode(),None)
        self.finish()

    def finish(self):
        journal=json.loads(self.raw(JOURNAL))
        require(journal["version"]==1,"保存日志版本不支持")
        pending=[]
        for row in journal["entries"]:
            name=row["file"]
            require(allowed(name,row["old"] is None),"日志路径越界")
            data=base64.b64decode(row["data"],validate=True)
            require(digest(data)==row["new"],"待写内容损坏 "+name)
            current=digest(self.raw(name))
            if current==row["new"]:
                continue
            require(current==row["old"],"检测到手工修改，停止恢复并保留两份内容 "+name)
            pending.append((name,data,current))
        for name,data,old in pending:
            self.atomic(name,data,old)
        require(all(digest(self.raw(r["file"]))==r["new"] for r in journal["entries"]),"核验失败，保留日志")
        self.path(JOURNAL).unlink()
