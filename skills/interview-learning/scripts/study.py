"""面试学习命令行。只使用 Python 3.9+ 标准库。"""
import argparse
import re
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"common"))
from storage import Store, HANDOFF, require, stamp, dumps
from project import Project, LEVELS, MISS, FIELDS, field, replace, check_qa, check_review
from scheduler import next_one, pick, advance

def patch_card(p,i,data):
    require(isinstance(data,dict) and set(data)<=set(FIELDS),"未知题卡字段")
    if not data:
        return
    t=p.card(i)
    for k,v in data.items():
        require(isinstance(v,str) and v.strip(),"栏目内容缺失")
        old=field(t,k)
        if k=="加分点与延伸追问":
            check_qa(v)
        if k=="首次回答":
            require(old in ("待记录",v),"已有首次回答，不允许覆盖")
        if k=="错误原文、原因与纠正记录" and old!="暂无":
            v=old+"\n\n"+v
        if k=="个人易错点" and old!="暂无" and v.strip() not in old:
            v=old+"\n\n"+v
        elif k=="个人易错点" and old!="暂无":
            continue
        if k in ("确认的参考答案","必答知识点") and old not in ("待确认",v):
            require(old==v,"已确认答案由题库维护入口修订")
        t=replace(t,k,v)
    p.db.put(p.items[i]["file"],t)

def record(p,a,payload):
    require(a.id in p.ids and (a.result or a.level),"需提供计划内题号及动作")
    if a.result:
        require(a.event and a.round,"需提供 --event 和 --round")
        event=dict(id=a.id,result=a.result,round=a.round,event=a.event,plan=p.pid)
        prior=next((e for e in p.log if e["event"]==a.event),None)
        if prior:
            require(all(prior[k]==v for k,v in event.items()),"事件编号冲突")
            print("同一事件已记录，不重复计分")
            return
    if a.level:
        require(not p.current(),"独立改级请在两题之间执行，首轮讨论中使用 confirm")
        p.levels[a.id]=a.level
    if not a.result:
        require(not payload,"单独定级不改正文")
        print(dumps(p.save(True)))
        return
    cur=p.current()
    require(cur and cur["id"]==a.id and cur["round"]==a.round and cur["event"]==a.event,
            "与当前题目、轮次或事件不符，请先执行 status 或 next")
    if a.round<4:
        require(a.round==p.round and a.id in p.pool[p.round-1],"计划变化，请核对断点")
    if a.result=="通过":
        require(not cur["hinted"] and a.independent,"提示后不得计分，独立通过需 --independent")
        if a.round==1:
            require(cur["step"]=="等待巩固" and not payload,"首轮仅能在确认答案后的独立巩固时通过")
            require(p.levels[a.id] and all(field(p.card(a.id),k) not in ("","待确认","待记录")
                    for k in FIELDS[:3]),"缺少首答、参考答案、必答点或定级")
    if a.result in MISS:
        require(payload.get(FIELDS[-1]),"错题需记录错误原文及原因")
    patch_card(p,a.id,payload)
    if a.round==1:
        require(field(p.card(a.id),"首次回答")!="待记录","需要保留首次回答")
    prior_round=p.round
    p.log.append(dict(event,time=stamp(),hinted=cur["hinted"],independent=a.result=="通过"))
    if a.round==1 and cur["step"]!="等待巩固" and a.result!="通过" and not a.defer:
        from storage import uid
        cur.update(step="讨论参考答案",event=uid(),hinted=False,updated=stamp(),context=a.context or cur["context"])
    else:
        advance(p,cur)
    p.metrics()
    module=p.items[a.id]["module"]
    finished=(a.round==1 and a.result=="通过" and not any(p.items[i]["module"]==module for i in p.pool[0]))
    print(dumps(p.save(finished or prior_round!=p.round or bool(a.level))))

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("root")
    cli.add_argument("action",choices="init status draw next resume special end-special note confirm record review-notes sync checkpoint recover backup plan-new plan-use".split())
    cli.add_argument("id",nargs="?")
    cli.add_argument("--ids",nargs="+")
    cli.add_argument("--filter",choices=[*LEVELS,"错题","待复测","随机"])
    cli.add_argument("--count",type=int,default=1)
    cli.add_argument("--result",choices=["通过",*MISS,"练习"])
    cli.add_argument("--level",choices=LEVELS)
    cli.add_argument("--event")
    cli.add_argument("--round",type=int,choices=[1,2,3,4])
    for key in ("prompt","context","step","title"):
        cli.add_argument("--"+key)
    for flag in ("independent","hinted","defer","stdin"):
        cli.add_argument("--"+flag,action="store_true")
    a=cli.parse_args()
    op=a.action
    db=Store(a.root,op not in ("status","draw"),op=="recover")
    if op=="backup":
        print(db.backup())
        return
    p=Project(db,init=op=="init")
    p.metrics()
    payload=json.loads(sys.stdin.buffer.read().decode("utf-8-sig")) if a.stdin else {}
    cur=p.current()
    if op in ("status","draw","recover"):
        result=dict(p.info,当前断点=cur,计划列表=list(p.plans["plans"]))
        if op=="draw":
            result["题目"]=[p.items[i] for i in pick(p,a.filter,a.count,a.ids)]
        print(dumps(result))
        return
    if op in ("next","special","resume"):
        next_one(p,a)
    elif op=="end-special":
        require(p.session["special"],"没有专项")
        p.session["special"]=None
    elif op in ("plan-new","plan-use"):
        require(a.id and re.fullmatch("[a-z0-9-]+",a.id),"请使用小写字母、数字或连字符命名计划")
        if op=="plan-new":
            require(a.title and a.ids and a.id not in p.plans["plans"],"缺少标题、题号或计划已存在")
            p.plans["plans"][a.id]={"title":a.title,"ids":a.ids}
        else:
            require(not cur and a.id in p.plans["plans"],"先完成当前题或检查计划名")
            p.plans["active"]=a.id
            p.session["resume_after"]=0
    elif op=="review-notes":
        require(a.id in p.items and p.levels[a.id] and a.stdin,"请指定已定级的题号并通过 --stdin 提交复习摘要")
        check_review(payload)
        p.state.setdefault("personal_reviews",{})[a.id]=payload
    elif op=="record":
        record(p,a,payload)
        return
    elif op in ("note","confirm"):
        require(cur and a.id==cur["id"] and a.event==cur["event"],"请指定断点题号及当前事件编号")
        if op=="confirm":
            require(cur["round"]==1 and cur["step"]=="讨论参考答案" and a.level and a.prompt,
                    "仅限首轮讨论后，经用户确认提供重要程度与巩固问题")
            require(payload.get("确认的参考答案") and payload.get("必答知识点"),"请用 --stdin 提交答案与必答点")
            draft=cur.get("review_draft")
            if draft:
                require("加分点与延伸追问" in payload,"请提交确认后的拓展问答，无拓展时填暂无")
                require(not draft.get("易错点") or "个人易错点" in payload,"请核对并提交个人易错点")
            notes=payload.pop("个人复习",(draft or {}).get("个人复习"))
            if notes is not None:
                check_review(notes)
                p.state.setdefault("personal_reviews",{})[a.id]=notes
            patch_card(p,a.id,payload)
            cur.pop("review_draft",None)
            p.levels[a.id]=a.level
            from storage import uid
            cur.update(event=uid(),step="等待巩固",prompt=a.prompt,hinted=False) # confirmed

        else:
            if a.stdin:
                require(cur["round"]==1 and cur["step"]=="讨论参考答案" and not p.levels[a.id]
                        and a.id not in p.admitted,"讨论稿仅用于首次定级前")
                notes=payload.pop("个人复习",None) if isinstance(payload,dict) else None
                require(isinstance(payload,dict) and {"主答","拓展"}<=set(payload)<={"主答","拓展","易错点"}
                        and all(isinstance(v,str) and v.strip() and not re.search(r"(?m)^## ",v)
                                for v in payload.values()),"讨论稿需要主答和拓展，可附易错点")
                check_qa(payload["拓展"])
                if notes is not None:
                    check_review(notes)
                    payload["个人复习"]=notes
                cur["review_draft"]=payload
            if a.hinted:
                cur["hinted"]=True
            if a.step:
                require(a.step not in ("讨论参考答案","等待巩固"),"保留步骤名")
                cur["step"]=a.step
            if a.prompt:
                cur["prompt"]=a.prompt
        if a.context is not None:
            cur["context"]=a.context
        cur["updated"]=stamp()
    print(dumps(p.save(op in ("checkpoint","init","plan-new","plan-use","confirm","review-notes"))))

if __name__=="__main__":
    main()
