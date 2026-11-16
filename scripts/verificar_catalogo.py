"""Testa catálogo com configuração temporária, sem cofre ou estado real."""
import json,os,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SKILL=ROOT/'.agents/skills/segsun-catalogo-olist'
with tempfile.TemporaryDirectory(prefix='segsun-catalog-tests-') as tmp:
    folder=Path(tmp)
    config=json.loads((SKILL/'config.example.json').read_text(encoding='utf8'))
    config.update(state_root=str(folder/'state'),workspace=str(folder/'workspace'),
                  reference_root=str(folder/'references'),credential_file=str(folder/'unused.dpapi'))
    path=folder/'config.json';path.write_text(json.dumps(config),encoding='utf8')
    result=subprocess.run([sys.executable,'-B','-m','unittest','discover','-s','scripts','-p','test_*.py'],
                          cwd=SKILL,env=dict(os.environ,SEGSUN_CATALOG_CONFIG=str(path)))
    sys.exit(result.returncode)
