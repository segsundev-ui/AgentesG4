from pathlib import Path,PurePosixPath
import zipfile,json,re,hashlib,yaml
root=Path(__file__).resolve().parents[1]/'plugins'
report=[]
for z in sorted((root/'pacotes').glob('*.zip')):
 with zipfile.ZipFile(z) as arc:
  names=set(arc.namelist());assert 'plugin.json' in names
  m=json.loads(arc.read('plugin.json'));assert m['$schema']=='https://agent-plugins.org/schemas/1.0.0/plugin.schema.json'
  assert re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',m['name']);assert m['version']=='1.0.1'
  assert len(m['extensions']['com.openai']['interface']['shortDescription'])<=30
  skills=[n for n in names if re.fullmatch('skills/[^/]+/SKILL.md',n)];assert len(skills)==1
  for n in names:
   assert not n.startswith('/') and '..' not in PurePosixPath(n).parts
   assert not any(s in n for s in ['config.json','state.json','.dpapi','__pycache__','node_modules'])
   if not n.endswith(('.md','.py','.json')):continue
   text=arc.read(n).decode('utf8')
   assert not re.search(r'sk-(?:proj-)?[A-Za-z0-9_-]{30,}|APP_USR-[A-Za-z0-9_-]{35,}',text),n
   if n in skills:
    front=yaml.safe_load(text.split('---',2)[1]);assert front['name']==m['name'] and front['description']
   if n.endswith('.md'):
    for target in re.findall(r'\]\(([^)#]+)(?:#[^)]*)?\)',text):
     if '://' in target:continue
     import posixpath
     resolved=posixpath.normpath(posixpath.join(posixpath.dirname(n),target));assert resolved in names,(z.name,n,target)
  for name in ['mobibox-dimensoes.jpg','mobibox-instalacao.jpg']:
   match=next(n for n in names if n.endswith('/assets/'+name))
   source=root.parent/'.agents/skills/segsun-catalogo-olist/assets'/name
   assert hashlib.sha256(arc.read(match)).digest()==hashlib.sha256(source.read_bytes()).digest()
 report.append({'pacote':z.name,'validado':True,'skills':len(skills),'arquivos':len(names),'privacidade':'PUBLICAÇÃO NÃO SOLICITADA; criar somente PRIVATE'})
(root/'validacao.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
print('OK:',len(report),'pacotes: manifests, YAML, links, arquivos e referências Mobi Box.')
