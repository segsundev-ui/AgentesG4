from test_panel import Base
from title_suggestion import build,suggest
from store import PanelError

class TitleSuggestionTests(Base):
    def setUp(self):
        super().setUp()
        self.item=self.st.create_item({'input':{'sku':'TXMAX','title':'CONTROLE REMOTO PARA PORTÃO GAREN TX MAX 2 BOTÕES','cost':5}})['item']
    def test_keeps_confirmed_terms_and_uses_sixty_character_limit(self):
        result=build('CONTROLE REMOTO PARA PORTÃO GAREN TX MAX 2 BOTÕES')
        self.assertEqual(result['title'],'Controle Remoto para Portão Garen TX Max 2 Botões')
        self.assertLessEqual(result['characters'],60)
        self.assertIn('nem garante posição',result['basis'])
    def test_kit_uses_only_declared_quantity(self):
        result=build('Controle Remoto Garen TX Max','kit',[{'quantity':2}])
        self.assertEqual(result['title'],'Kit 2 Controle Remoto Garen TX Max')
    def test_is_suggestion_only_and_checks_revision(self):
        result=suggest(self.st,{'id':self.item['id'],'expected_revision':1,'title':'CONTROLE REMOTO GAREN TX MAX','product_type':'simple'})
        self.assertFalse(result['erp_write'])
        with self.assertRaises(PanelError):suggest(self.st,{'id':self.item['id'],'expected_revision':2,'title':'Teste','product_type':'simple'})
