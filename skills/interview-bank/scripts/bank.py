"""题库增量导入与校验。"""
import re,json,sys,zipfile,argparse,unicodedata
from pathlib import Path
base=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(base/'common'))
from storage import Store,INDEX,require,digest,dumps
from project import Project,field,FIELDS

def key(q):
    return re.sub(r'[\s?]+','',re.sub(r'^\s*\d+[.、]\s*','',unicodedata.normalize('NFKC',q).casefold()))

def parse(path,branch):
    if path.suffix.lower()=='.json':
        return json.loads(path.read_text(encoding='utf-8-sig')),{}
    require(branch,'请指定 --branch')
    images={}
    def children(n):
        return n.get('children',{}).get('attached',[])
    with zipfile.ZipFile(path) as z:
        def fetch(name):
            require(z.getinfo(name).file_size<32*1024*1024,'单个资源过大')
            return z.read(name)
        nodes=[x['rootTopic'] for x in json.loads(fetch('content.json'))]
        for label in branch.split('/'):
            nodes=[c for x in nodes for c in children(x) if c.get('title','').strip()==label.strip()]
            require(len(nodes)==1,'分支不存在或重复 '+label)
        def answer(n,d=0):
            t=n.get('title','')+' '+n.get('notes',{}).get('plain',{}).get('content','')+' '+n.get('href','')
            if 'image' in n:
                name=n['image']['src'].removeprefix('xap:')
                require(re.fullmatch(r'resources/[\w.-]+\.(png|jpg|jpeg|gif|webp)',name,re.I),'图片类型不支持')
                raw=fetch(name)
                dest='01-原始资料/导入/'+digest(raw)+Path(name).suffix.lower()
                images[dest]=raw
                t+=' ![原图](../../../'+dest+')'
            yield '    '*d+'- '+t.strip()
            for ch in children(n):yield from answer(ch,d+1)
        rows=[]
        for j,m in enumerate(children(nodes[0]),1):
            for q in children(m):
                lines=list(answer(q))
                rows.append(dict(module=f"{j:02}-"+m['title'].strip(),question=q['title'],node=q['id'],
                                 answer='\n'.join(lines if any(k in q for k in ['notes','image','href']) else lines[1:])))
        return rows,images

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('root')
    cli.add_argument('action',choices=['audit','import'])
    cli.add_argument('source',nargs='?')
    for k in ['subject','branch','prefix','apply']:cli.add_argument('--'+k)
    a=cli.parse_args()
    db=Store(a.root,bool(a.apply and a.action=='import'))
    p=Project(db)
    p.metrics()
    if a.action=='audit':
        for i in p.items:
            for k in FIELDS:field(p.card(i),k)
        for path,t in p.render().items():
            require(db.text(path)==t,'派生文档不一致 '+path)
        print(dumps(dict(p.info,校验题数=len(p.bank))))
        return
    require(a.subject and a.prefix and re.fullmatch('[A-Z]{1,8}',a.prefix) and a.source,'指定来源、--subject 和大写 --prefix')
    path=Path(a.source)
    rows,images=parse(path,a.branch)
    require(isinstance(rows,list) and rows,'题库为空，核实模块层级')
    template=(base/'interview-learning/assets/question.md').read_text(encoding='utf8')
    existing={key(q['question']):q['id'] for q in p.bank}
    nodes={q['node']:q['id'] for q in p.bank}
    serial=max([int(i[len(a.prefix):]) for i in p.items if re.fullmatch(a.prefix+r'\d+',i)]+[0])
    new,skip,conflict,files=[],[],[],{}
    for row in rows:
        q=row['question'].strip()
        mod=row['module'].strip()
        for label in (a.subject,mod):
            require(0<len(label)<=60 and not re.search(r'[\\/]',label),'分类名无效')
        k=key(q)
        require(k and '\n' not in q and '\r' not in q,'题目须为单行')
        node=row.get('node') or 'json-'+digest(k.encode())[:24]
        if node in nodes and nodes[node]!=existing.get(k):
            conflict.append([nodes[node],q])
            continue
        if k in existing:
            skip.append([existing[k],q])
            continue
        serial+=1
        i=f'{a.prefix}{serial:03}'
        existing[k]=nodes[node]=i
        card=f'02-AI详细知识库/{a.subject}/{mod}/{i}.md'
        review=f'03-个人复习资料/{a.subject}/{mod}.md'
        db.path(review)
        require(db.read(card) is None,'已有题卡 '+card)
        text=template.format(id=i,question=q,module=mod,node=node,original=re.sub(r'(?m)^## ','### ',row.get('answer') or '未提供'))
        if path.suffix.lower()=='.json':text=text.replace('XMind 节点','来源节点',1)
        for h in FIELDS:field(text,h)
        files[card]=text
        new.append(dict(id=i,question=q,module=mod,file=card,review=review,node=node,source=path.name,branch=a.branch))
    code=digest(dumps([digest(db.read(INDEX)),new,skip,conflict,files]).encode())
    result=dict(新增=len(new),新题=new,同题跳过=skip,冲突=conflict,预览码=code)
    if a.apply and new:
        require(code==a.apply and not conflict and not p.current(),'预览变化、题号冲突或会话未结束')
        result['备份']=db.backup()
        for x in new:
            p.bank.append(x)
            p.items[x['id']]=x
            p.levels[x['id']]=None
        for name,t in files.items():db.put(name,t)
        for name,raw in images.items():
            if any(name in t for t in files.values()) and db.read(name) is None:db.put(name,raw)
        db.save('01-原始资料/导入/'+code+'.json',dict(source=path.name,entries=new,cards=files))
        db.save(INDEX,p.bank)
        result['完成']=p.save(True)
    print(dumps(result))

if __name__=='__main__':main()
