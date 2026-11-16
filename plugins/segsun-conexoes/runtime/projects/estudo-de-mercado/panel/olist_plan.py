"""Persist reviewable ERP drafts. No approval or ERP write endpoint."""
import copy,secrets
from store import PanelError
from commercial_plan import preview

def save_draft(store,body):
    if not isinstance(body,dict):raise PanelError(422,'Plano inválido')
    def change(state):
        item=store._find_item(state,body.get('id'))
        if not item:raise PanelError(404,'Estudo não encontrado')
        if body.get('expected_revision')!=item['revision']:raise PanelError(409,'Produto alterado; releia antes de preparar o plano')
        kind=body.get('product_type')
        if kind not in ('simple','kit','variations','kit_variations'):raise PanelError(422,'Tipo de produto inválido')
        if body.get('operation') not in ('create','update'):raise PanelError(422,'Escolha cadastrar ou atualizar')
        try:price=preview(body.get('final_price'),body.get('discount_pct'),item['channel'])
        except Exception:raise PanelError(422,'Informe preço final e desconto válidos')
        components=body.get('components','');variations=body.get('variations','')
        if not isinstance(components,str) or not isinstance(variations,str) or max(len(components),len(variations))>10000:raise PanelError(422,'Composição ou variações inválidas')
        pending=['Conferir SKU exato inclusive inativos na Olist e capturar snapshot anterior',
                 'Conferir EAN, peso e dimensões reais de envio',
                 'Revisor independente conferir o plano completo',
                 'Aprovação humana do plano exato com revisão e preço cheio',
                 'Executor Olist ainda não implementado; não existe gravação automática neste fluxo',
                 'Após execução, reler produto, vínculos, tag e lista comercial']
        if not item['input'].get('sku'):pending.insert(0,'Definir SKU antes de executar')
        if kind in ('kit','kit_variations'):pending.insert(0,'Validar componentes e quantidades: '+('informados para revisão' if components.strip() else 'não informados'))
        if kind in ('variations','kit_variations'):pending.insert(0,'Validar SKU, tipo e atributos de cada filho: '+('informados para revisão' if variations.strip() else 'não informados'))
        plan={'id':'oplan-'+secrets.token_hex(8),'item_revision':item['revision'],'result_generation':item.get('result_generation',0),
              'created_at':store.now_iso(),'operation':body['operation'],'product_type':kind,
              'sku':item['input'].get('sku'),'title':item['input'].get('title'),'cost':item['input']['cost'],
              'pricing':price,'components':components.strip(),'variations':variations.strip(),
              'tag':'Descrição e foto','pending':pending,'status':'draft_pending_review',
              'approved':False,'erp_write':False}
        if item.get('olist_plan'):item['history'].append({'type':'olist_plan_replaced','at':store.now_iso(),'previous':copy.deepcopy(item['olist_plan'])})
        item['olist_plan']=plan
        return {'plan':plan,'erp_write':False},True
    value,revision=store._mutate(change)
    return dict(value,revision=revision)
