"""按计划选题，保留主线与临时专项两个位置。"""
import random
from storage import require, stamp, uid

def pick(p,kind=None,count=1,specific=None):
    p.metrics()
    require(count>0,"题数须为正整数")
    if kind:
        ids=list(p.ids)
        if kind=="错题":
            ids=[i for i in ids if i in p.seen_errors]
        elif kind=="待复测":
            ids=[i for i in ids if i in p.weak]
        elif kind!="随机":
            ids=[i for i in ids if p.levels[i]==kind]
    elif p.round==4:
        ids=list(p.weak) or list(p.ids)
    else:
        ids=list(p.pool[p.round-1])
    if not kind or kind=="待复测":
        # 同一道题在未穿插其他题时不能立即重复计分。单题可在下次学习显式恢复。
        if p.attempts and p.session["resume_after"]<len(p.log):
            ids=[i for i in ids if i!=p.attempts[-1]]
    if specific:
        require(set(specific)<=set(ids) and len(set(specific))==len(specific),"选题不在当前可用范围或重复")
        return specific
    if not kind and p.round==1:
        ids.sort(key=lambda i:(i not in p.weak,p.last.get(i,0)))
    else:
        random.shuffle(ids)
        ids.sort(key=lambda i:i in p.attempts[-3:])
    return ids[:count]

def cursor(p,i,r):
    from project import field
    step="等待独立作答"
    if r==1 and p.levels[i] and field(p.card(i),"确认的参考答案") not in ("","待确认"):
        step="等待巩固"
    return dict(plan=p.pid,id=i,round=r,step=step,prompt=p.items[i]["question"],
                hinted=False,context="",event=uid(),updated=stamp())

def next_one(p,a):
    if a.action=="resume":
        require(not p.current(),"已有未完成题，请先恢复断点")
        p.session["resume_after"]=len(p.log)
    if a.action=="special":
        require(not p.session["special"],"专项已经存在，使用 next 继续或 end-special 结束")
        ids=pick(p,a.filter or "随机",a.count,a.ids)
        require(ids,"当前没有满足条件的专项题")
        p.session["special"]=dict(cursor(p,ids[0],4),ids=ids,position=0,mode=a.filter or "随机")
    elif not p.current():
        ids=pick(p,specific=[a.id] if a.id else None)
        require(ids,"暂时没有可隔题复测的题目。下次独立学习时调用 resume。")
        p.session["main"]=cursor(p,ids[0],p.round)

def advance(p,cur):
    if p.session["special"]:
        n=cur["position"]+1
        ids=cur["ids"]
        p.session["special"]=(dict(cursor(p,ids[n],4),ids=ids,position=n,mode=cur["mode"])
                              if n<len(ids) else None)
    else:
        p.session["main"]=None
