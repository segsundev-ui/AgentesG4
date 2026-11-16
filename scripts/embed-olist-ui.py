from pathlib import Path
panel=Path(__file__).resolve().parents[1]/'projects/estudo-de-mercado/panel'
path=panel/'bundle.html'
text=path.read_text(encoding='utf-8')
start=text.index('function renderOlistStep(it){')
end=text.index('\nfunction ',start+10)
marker='// Embedded in bundle.html by scripts/embed-olist-ui.py.'
if marker in text[:start]:start=text.index(marker)
elif 'function olistReadable' in text[:start]:start=text.index('function olistReadable')
text=text[:start]+(panel/'olist_ui.js').read_text(encoding='utf-8').strip()+text[end:]
text=text.replace('Estudo · ERP sem escrita','ERP · gravação após confirmação')
path.write_text(text,encoding='utf-8')
