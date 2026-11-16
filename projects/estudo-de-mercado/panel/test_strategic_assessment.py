import copy
import unittest
from strategic_assessment import equivalent, validate_assessment
from store import PanelError


class StrategicAssessmentTests(unittest.TestCase):
    def assessment(self):
        return {'summary':'Avaliar kit de duas unidades antes de oferecer.',
                'facts':['A consulta disponível trouxe ofertas unitárias.'],
                'inferences':['Kit pode reduzir custo de envio por unidade.'],
                'missing_data':['Frete e procura pelo kit ainda desconhecidos.'],
                'absence_interpretation':'inconclusive',
                'opportunities':[{'kind':'kit','hypothesis':'Testar conjunto de duas unidades.',
                    'evidence':['Nenhum kit apareceu nesta consulta limitada.'],
                    'risks':['Ausência na busca não comprova procura ou falta de concorrentes.'],
                    'next_test':'Consultar composição exata e simular custo/frete do conjunto.'}]}

    def test_missing_search_results_remain_hypothesis(self):
        result=validate_assessment(self.assessment())
        self.assertEqual(result['absence_interpretation'],'inconclusive')
        self.assertEqual(len(result['opportunities']),1)

    def test_opportunity_needs_both_evidence_and_risk(self):
        for field in ('evidence','risks'):
            raw=self.assessment();raw['opportunities'][0][field]=[]
            with self.assertRaises(PanelError):validate_assessment(raw)

    def test_reject_certain_market_gap_from_absence(self):
        raw=self.assessment();raw['absence_interpretation']='confirmed_gap'
        with self.assertRaises(PanelError):validate_assessment(raw)

    def test_summary_and_opportunities_are_bounded(self):
        raw=self.assessment();raw['summary']='x'*601
        with self.assertRaises(PanelError):validate_assessment(raw)
        raw=self.assessment();raw['opportunities']*=5
        with self.assertRaises(PanelError):validate_assessment(raw)

    def test_similar_or_unknown_does_not_become_exact_with_matched_flag(self):
        for classification in ('similar','unverified'):
            self.assertFalse(equivalent({'matched':True,'equivalence':{
                'classification':classification,'reason':'Marca ou modelo não confirmado','differences':[]}}))

    def test_discovery_cannot_be_promoted_by_specialist_label(self):
        row={'matched':True,'identity_match':'similar','baseline_eligible':False,
             'equivalence':{'classification':'exact','reason':'Apenas título parecido','differences':[]}}
        self.assertFalse(equivalent(row))

    def test_exact_with_different_brand_is_contradictory(self):
        with self.assertRaises(PanelError):equivalent({'equivalence':{
            'classification':'exact','reason':'Mesmo tipo','differences':['Outra marca']}})

    def test_historical_format_still_readable(self):
        self.assertFalse(equivalent({'matched':True}))
        self.assertIsNone(validate_assessment(None))

    def test_unit_and_kit_are_not_same_baseline(self):
        row={'units_per_pack':10,'equivalence':{'classification':'exact',
             'reason':'Modelo igual','differences':[]}}
        self.assertFalse(equivalent(row,{'units_per_pack':1}))
