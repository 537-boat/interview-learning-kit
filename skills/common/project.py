"""任务无关的数据校验、学习计划与派生页面。"""
import re
from datetime import datetime
from storage import (M, PROGRESS, PLANS, SESSION, INDEX, SETTINGS, HANDOFF,
                     require, digest, stamp, uid)

LEVELS=("普通","重点","核心")
MISS=("错误","提示后","纠正")
FIELDS=("首次回答","确认的参考答案","必答知识点","加分点与延伸追问","个人易错点","错误原文、原因与纠正记录")

def section(text,key):
    pat=r"(?m)^## "+re.escape(key)+r"[ \t]*\n"
    matches=list(re.finditer(pat,text))
    require(len(matches)==1,"缺失或重复栏目 "+key)
    start=matches[0].end()
    end=re.search(r"(?m)^## ",text[start:])
    return start,start+end.start() if end else len(text)

def field(text,key):
    start,end=section(text,key)
    return text[start:end].strip()

def replace(text,key,value):
    require(value.strip() and not re.search(r"(?m)^## ",value),"栏目内容不得为空或含二级标题")
    a,b=section(text,key)
    return text[:a]+"\n"+value.strip()+("\n\n" if b<len(text) else "\n")+text[b:]

def check_qa(text):
    if text in ("暂无","待讨论"):
        return
    blocks=re.split(r"(?m)^### ",text.strip())
    require(len(blocks)>1 and not blocks[0],"拓展问题须用三级标题，答案另起一行")
    for block in blocks[1:]:
        question,_,answer=block.partition("\n")
        require(question.strip() and answer.strip() not in ("","待确认","待讨论","暂无")
                and not re.search(r"(?m)^## ",answer),"每道拓展题都需有对应参考答案")

def check_review(notes):
    require(isinstance(notes,dict) and set(notes)=={"个人记忆要点","精选问答","易错点摘要"},
            "请提供个人记忆要点、精选问答、易错点摘要，空项填暂无")
    for key,value in notes.items():
        require(isinstance(value,str) and value.strip() and not re.search(r"(?m)^#{1,2} ",value),
                "复习摘要格式有误 "+key)
    check_qa(notes["精选问答"])

def empty_session():
    return {"main":None,"special":None,"resume_after":0}

class Project:
    def __init__(self,db,init=False):
        self.db=db
        self.bank=db.load(INDEX)
        self.items={x["id"]:x for x in self.bank}
        self.state=db.load(PROGRESS)
        self.cfg=db.load(SETTINGS)
        self.levels=self.state["levels"]
        self.log=self.state["history"]
        self.targets=self.cfg["第二轮次数"]
        require(all(isinstance(self.targets[k],int) and self.targets[k]>0 for k in LEVELS),"第二轮次数须为正整数")
        if init and db.read(PLANS) is None:
            require(db.read(SESSION) is None,"已有会话，不能初始化")
            self.plans={"active":"c-base","plans":{"c-base":{"title":"C 语言基础面试","ids":list(self.items)}}}
            self.session=empty_session()
            for e in self.log:
                e.setdefault("plan","c-base")
        else:
            self.plans=db.load(PLANS)
            self.session=db.load(SESSION)
        self.state.setdefault("version",2)
        self.validate()

    @property
    def pid(self):
        return self.plans["active"]

    @property
    def plan(self):
        return self.plans["plans"][self.pid]

    @property
    def ids(self):
        return self.plan["ids"]

    def validate(self):
        require(len(self.items)==len(self.bank)>0 and set(self.levels)==set(self.items),"题号重复或进度不匹配")
        require(all(x in (*LEVELS,None) for x in self.levels.values()),"重要程度无效")
        require(len(set(x["file"].casefold() for x in self.bank))==len(self.bank),"题卡路径重复")
        for plan in self.plans["plans"].values():
            require(plan["ids"] and len(plan["ids"])==len(set(plan["ids"])) and set(plan["ids"])<=set(self.items),"学习计划含未知或重复题号")
        require(len(set(e["event"] for e in self.log))==len(self.log),"事件编号重复")
        require(all(e["plan"] in self.plans["plans"] and e["id"] in self.plans["plans"][e["plan"]]["ids"] for e in self.log),"答题记录引用失效")
        for x in self.bank:
            require(x["file"].startswith("02-AI详细知识库/") and x["file"].endswith(".md"),"题卡路径无效")
            require(x["review"].startswith("03-个人复习资料/") and x["review"].endswith(".md"),"复习路径无效")
        for key in ("main","special"):
            ses=self.session[key]
            if ses:
                require(ses["plan"]==self.pid and ses["id"] in self.ids,"当前会话与学习计划冲突")
                if key=="special":
                    require(ses["ids"][ses["position"]]==ses["id"] and set(ses["ids"])<=set(self.ids),"专项队列已损坏")

    def metrics(self):
        self.validate()
        credits={i:[0,0,0] for i in self.ids}
        self.weak={}
        self.seen_errors=set()
        self.last={}
        self.attempts=[]
        self.admitted=set()
        for n,e in enumerate(self.log,1):
            i,r,v=e["id"],e["round"],e["result"]
            if r==1 and v=="通过":
                self.admitted.add(i)
            if e["plan"]!=self.pid:
                continue
            self.attempts.append(i)
            if v in MISS:
                self.weak[i]=n
                self.seen_errors.add(i)
            if v=="通过":
                self.weak.pop(i,None)
                if r<=3:
                    credits[i][r-1]+=1
            self.last[i]=n
        self.pool=[[i for i,v in credits.items() if v[0]<1],
                   [i for i,v in credits.items() if v[1]<self.targets.get(self.levels[i],1)],
                   [i for i,v in credits.items() if v[2]<1]]
        self.round=next((j for j,q in enumerate(self.pool,1) if q),4)
        self.unplanned=set(self.items)-{i for v in self.plans["plans"].values() for i in v["ids"]}
        self.info=dict(计划=self.pid,计划名称=self.plan["title"],当前轮次=self.round,总题数=len(self.ids),
                       题库总数=len(self.items),未入计划=len(self.unplanned),各轮已达标=[len(self.ids)-len(q) for q in self.pool],
                       记录数=len(self.attempts),待复测=list(self.weak))
        return self.info

    def current(self):
        return self.session["special"] or self.session["main"]

    def card(self,i):
        return self.db.text(self.items[i]["file"])

    def render(self):
        home=["# 面试学习进度","", f"**{self.plan['title']}** · 第 {self.round} 阶段 · 计划 {len(self.ids)} 题 · 已记录 {len(self.attempts)} 次作答",
              "",f"全库 {len(self.bank)} 题，未入计划 {len(self.unplanned)} 题。当前计划待复测 {len(self.weak)} 题。","",
              "| 模块 | 计划题数 | 首轮入库 | 二轮达标 | 三轮通过 | 待复测 |","|---|---:|---:|---:|---:|---:|"]
        output={}
        for path in dict.fromkeys(x["review"] for x in self.bank):
            ids=[i for i,x in self.items.items() if x["review"]==path]
            active=[i for i in ids if i in self.ids]
            module=self.items[ids[0]]["module"]
            if active:
                counts=[sum(i not in pool for i in active) for pool in self.pool]+[sum(i in self.weak for i in active)]
                home.append(f"| [{module}](./{path}) | {len(active)} | "+" | ".join(map(str,counts))+" |")
            lines=["# "+module]
            for i in ids:
                t=self.card(i)
                answer=field(t,"确认的参考答案")
                mistakes=field(t,"个人易错点")
                lines.append(f"## {i}　{self.items[i]['question']}")
                main=self.session["main"]
                draft=main.get("review_draft") if main and main["id"]==i and main["step"]=="讨论参考答案" else None
                extra=field(t,"加分点与延伸追问")
                if i in self.admitted:
                    require(answer not in ("","待确认"),"缺少已确认答案 "+i)
                elif draft:
                    lines.append("**讨论稿 · 尚未定级或通过巩固**")
                    answer=draft["主答"]
                    extra=draft["拓展"]
                    mistakes=draft.get("易错点") or mistakes
                elif self.levels[i] and answer not in ("","待确认"):
                    lines.append("待完成巩固")
                if draft or i in self.admitted or (self.levels[i] and answer not in ("","待确认")):
                    notes=(draft or {}).get("个人复习",self.state.get("personal_reviews",{}).get(i))
                    lines.extend(["**参考答案**",answer])
                    if notes is not None:
                        check_review(notes)
                        memory=notes["个人记忆要点"]
                        if memory not in ("暂无","待讨论","待确认"):
                            lines.extend(["**个人记忆要点**",memory])
                        extra=notes["精选问答"]
                        mistakes=notes["易错点摘要"]
                    if extra not in ("","待讨论","暂无","待确认"):
                        lines.extend(["**拓展问题与参考答案**",extra])
                else:
                    lines.append("未入计划" if i in self.unplanned else ("待完成巩固" if self.levels[i] else "待学习"))
                if mistakes and mistakes!="暂无":
                    lines.extend(["**个人易错点**",mistakes])
            output[path]="\n\n".join(lines)+"\n"
        home.extend(["","## 继续学习","","在此项目打开 Codex，发送「继续面试学习」。复习文档由题卡生成，请在题卡中维护答案。","",
            "[学习交接](AI_HANDOFF.md) · [当前断点](04-学习管理/session.json) · [学习计划](04-学习管理/plans.json) · [题库索引](04-学习管理/index.json)"])
        output["学习进度.md"]="\n".join(home)+"\n"
        return output

    def save(self,force=False):
        self.metrics()
        outputs=self.render()
        generated=self.state["generated"]
        for path,text in outputs.items():
            raw=self.db.read(path)
            if raw is None or raw.decode("utf-8-sig").replace("\r\n","\n")!=text:
                require(raw is None or digest(raw)==generated.get(path),"检测到人工修改，停止覆盖 "+path)
                self.db.put(path,text)
            generated[path]=digest(self.db.read(path))
        self.state["summary"]=self.info
        # 只更新独立的机器摘要，不覆盖人工交接文字。
        handoff=self.db.text(HANDOFF)
        begin,end="<!-- BEGIN:STUDY_STATE -->","<!-- END:STUDY_STATE -->"
        require(handoff.count(begin)==handoff.count(end)==1 and handoff.index(begin)<handoff.index(end),"交接标记缺失或冲突")
        start=handoff.index(begin)+len(begin)
        cur=self.current()
        position=(cur["id"]+" · "+cur["step"]+" · "+("已提示" if cur["hinted"] else "未提示")) if cur else "尚未出题，按当前计划选题"
        if self.session["special"]:
            position=f"专项第 {cur['position']+1}/{len(cur['ids'])} 题 · "+position
        block=f"\n\n当前计划 {self.plan['title']} · 主线第 {self.round} 阶段 · 已记录 {len(self.attempts)} 次 · 待复测 {len(self.weak)} 题\n\n{position}。问题原文与讨论上下文见 [当前会话](04-学习管理/session.json)。\n\n"
        new=handoff[:start]+block+handoff[handoff.index(end):]
        if new!=handoff:
            self.db.put(HANDOFF,new)
        self.db.save(SESSION,self.session)
        self.db.save(PLANS,self.plans)
        now=datetime.now().astimezone()
        previous=self.state.get("checkpoint")
        due=(force or not previous or len(self.log)-self.state["saved"]>=self.cfg["检查点题次"]
             or (now-datetime.fromisoformat(previous)).total_seconds()>=60*self.cfg["检查点分钟"])
        # 首次写入及距上次完整备份满一天后的首次写入，保存提交前版本。
        last=self.state.get("last_full_backup")
        if self.log and (not last or (now-datetime.fromisoformat(last)).total_seconds()>=86400):
            self.state["backup_file"]=self.db.backup()
            self.state["last_full_backup"]=stamp()
        if due:
            self.state.update(saved=len(self.log),checkpoint=stamp())
            self.db.save(M+"checkpoints/"+uid()+".json",dict(progress=self.state,plans=self.plans,
                session=self.session,handoff=self.db.text(HANDOFF)))
        self.db.save(PROGRESS,self.state)
        self.db.commit()
        return dict(self.info,已保存检查点=due,当前断点=self.current())
