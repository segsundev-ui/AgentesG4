"""Confere a seleção compartilhável, links, sintaxe e pacotes sem usar contas."""
from pathlib import Path
import ast,hashlib,json,re,zipfile,subprocess,sys

ROOT=Path(__file__).resolve().parents[1]
issues=[]
files=[p for p in ROOT.rglob('*') if p.is_file() and '.git' not in p.parts]
for p in files:
    rel=p.relative_to(ROOT).as_posix()
    if any(x in p.parts for x in ('node_modules','__pycache__','data','.aws')) or p.suffix in ('.dpapi','.pyc','.pem','.key'):
        issues.append('Arquivo de execução/segredo: '+rel)
    if p.name in ('config.json','credentials.json','auth.json') or (p.name.startswith('.env') and not p.name.endswith('.example')):
        issues.append('Configuração privada: '+rel)
    if p.suffix not in ('.py','.md','.json','.js','.cjs','.ps1'):continue
    text=p.read_text(encoding='utf-8-sig')
    if re.search(r'\bsk-(?:proj-)?[A-Za-z0-9_-]{30,}|\bAPP_USR-[A-Za-z0-9_-]{35,}',text):
        issues.append('Possível credencial em '+rel)
    if p.suffix=='.py':
        try:ast.parse(text,filename=rel)
        except SyntaxError:issues.append('Sintaxe Python: '+rel)
    if p.suffix=='.md':
        for target in re.findall(r'\]\(([^)#]+)(?:#[^)]*)?\)',text):
            if '://' in target or target.startswith('#'):continue
            if not (p.parent/target).exists():issues.append('Link local ausente: '+rel+' -> '+target)
manifest=json.loads((ROOT/'plugins/manifesto-pacotes.json').read_text(encoding='utf8'))
assert len(manifest)==9
for row in manifest:
    path=ROOT/row['arquivo']
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:
        issues.append('Hash de pacote: '+row['slug']);continue
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:issues.append('CRC de pacote: '+row['slug'])
        if len(z.namelist())!=len(set(z.namelist())):issues.append('Entrada duplicada no ZIP: '+row['slug'])
        source_folder=ROOT/'plugins'/row['slug']
        source_names={p.relative_to(source_folder).as_posix() for p in source_folder.rglob('*') if p.is_file()}
        if set(z.namelist())!=source_names:issues.append('Lista de arquivos fonte/pacote divergente: '+row['slug'])
        for name in z.namelist():
            source=ROOT/'plugins'/row['slug']/name
            if not source.is_file() or source.read_bytes()!=z.read(name):issues.append('Fonte/pacote divergente: '+row['slug']+'/'+name)
        if any('runtime' in n for n in z.namelist()) and 'runtime/projects/estudo-de-mercado/calculate.py' not in z.namelist():
            issues.append('Runtime sem calculate.py: '+row['slug'])
        for i in range(1,9):
            n=f"skills/{row['slug']}/assets/exemplo-oito-fotos/{i:02}.jpg"
            if n not in z.namelist():issues.append('Exemplo visual ausente: '+row['slug'])
        prefix=f"skills/{row['slug']}/references/"
        for name in z.namelist():
            if name.startswith(prefix) and name.endswith('.md'):
                filename=Path(name).name
                candidates=[ROOT/'docs'/filename,ROOT/'docs/procedimentos-segsun'/filename,
                            ROOT/'.agents/skills/segsun-catalogo-olist/references'/filename]
                canonical=next((p for p in candidates if p.is_file()),None)
                if canonical:
                    expected=canonical.read_text(encoding='utf8').replace('../.agents/skills/segsun-catalogo-olist/assets/','../assets/')
                    if z.read(name).decode('utf8').replace('\r\n','\n')!=expected:issues.append('Referência desatualizada: '+row['slug']+'/'+filename)
            if name.startswith('runtime/'):
                canonical=ROOT/name.removeprefix('runtime/')
                if not canonical.is_file() or canonical.read_bytes()!=z.read(name):issues.append('Runtime desatualizado: '+row['slug']+'/'+name)
original=ROOT/'references/planilha-original.xlsx'
if hashlib.sha256(original.read_bytes()).hexdigest()!='d07be6507d5dd2e92899f81e5395db253122045e6ebe747c441223fca6e8e363':
    issues.append('Original XLSX alterado')
runtime_probe='''import sys
from pathlib import Path
r=Path(sys.argv[1])
sys.path[:0]=[str(r/'projects/estudo-de-mercado'),str(r/'projects/estudo-de-mercado/panel'),str(r/'scripts')]
import calculate,olist_api,olist_gtin_lote,gerar_identificador_erp
from engine.pricing_spreadsheet import commercial_default_pricing,evaluate_pricing
p=commercial_default_pricing('ML_CLASSICO')
p.update(shipping_mode='manual',manual_shipping=20,manual_shipping_source='Teste isolado')
a=evaluate_pricing({'cost':100,'pricing':p},'ML_CLASSICO')
assert (a['calculated_price'],a['commercial_list_price'])==(184.62,307.69)
'''
for slug in ['segsun-precos','segsun-cadastro','segsun-mercado','segsun-conexoes']:
    probe=subprocess.run([sys.executable,'-B','-c',runtime_probe,str(ROOT/'plugins'/slug/'runtime')],capture_output=True,text=True)
    if probe.returncode:issues.append('Falha de importação/cálculo no runtime: '+slug)
for panel_file in (ROOT/'projects/estudo-de-mercado/panel').glob('*.py'):
    if not panel_file.name.startswith('test_') and re.search(r'(?<!commercial_)default_pricing\(',panel_file.read_text(encoding='utf8')):
        issues.append('Perfil histórico como padrão operacional: '+panel_file.name)
result={'date':'2026-11-16','files':len(files),'plugins':len(manifest),'local_syntax_links_packages_checked':True,
        'api_runtimes_import_and_calculation_checked':4,
        'credential_scan':'Padrões conhecidos e nomes de arquivos; não é garantia universal de ausência de segredos',
        'issues':issues}
if issues:
    print(json.dumps(result,ensure_ascii=True,indent=2));raise SystemExit(1)
print(json.dumps(result,ensure_ascii=True,indent=2))
