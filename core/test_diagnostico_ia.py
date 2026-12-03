"""Testes de diagnóstico com transporte HTTP simulado."""
import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
import httpx2
from openai import OpenAI, APIStatusError, APITimeoutError, APIConnectionError
from django.contrib.auth.models import User
from django.db import connection, OperationalError
from django.test import TestCase, SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from .diagnostico_ia import FalhaIA
from .assistente import _interpretar_plano, consultar_ferramenta
from .ia import perguntar_openrouter
from .models import Setor, Obra, Despesa

LOG = 'core.ia.diagnostico'
SECRET = 'FAKE_SECRET_DO_NOT_LOG'
PERSON = 'PRIVATE_PERSON_DO_NOT_LOG'
SQL = 'SELECT_SECRET_DO_NOT_LOG'


def completion(text, finish='stop'):
    # Monta uma resposta mínima compatível com o formato do SDK.
    return {'id': 'fake', 'object': 'chat.completion', 'created': 1,
            'model': 'test/local-only',
            'choices': [{'index': 0, 'finish_reason': finish,
                         'message': {'role': 'assistant', 'content': text}}]}


@contextmanager
def transport_client(handler):
    # Encapsula um cliente HTTP seguro com transporte totalmente simulado.
    with httpx2.Client(transport=httpx2.MockTransport(handler)) as http_client:
        with OpenAI(api_key=SECRET, base_url='https://openrouter.ai/api/v1',
                    http_client=http_client, max_retries=0, timeout=15) as client:
            with patch('core.ia.client', client):
                yield client


class ProviderDiagnosticTests(SimpleTestCase):
    # Verifica a classificação de erros do provedor e a ausência de dados sensíveis.
    def assert_private(self, logs):
        # Confere que credenciais, dados pessoais e SQL não vazaram nos logs.
        text = '\n'.join(logs)
        for private in (SECRET, PERSON, SQL, 'Bearer ', 'Authorization'):
            self.assertNotIn(private, text)

    def test_http_statuses_are_classified_without_body_or_headers(self):
        categories = {401: 'openrouter_authentication', 402: 'openrouter_payment_or_budget',
                      429: 'openrouter_rate_limit', 500: 'openrouter_server_error',
                      502: 'openrouter_server_error', 503: 'openrouter_server_error',
                      504: 'openrouter_server_error', 404: 'openrouter_request_or_model',
                      400: 'openrouter_request_or_model', 403: 'openrouter_forbidden'}
        for status, category in categories.items():
            with self.subTest(status=status):
                requests = []
                def handler(request):
                    requests.append(request)
                    return httpx2.Response(status, json={'error': {'code': status,
                        'message': SECRET + PERSON + SQL}}, headers={'Retry-After': '30', 'X-Request-ID': SECRET})
                with self.assertLogs(LOG, level='INFO') as logs, transport_client(handler):
                    with self.assertRaises(APIStatusError):
                        perguntar_openrouter(PERSON)
                self.assertIn(category, '\n'.join(logs.output))
                self.assertIn('"http_status": %s' % status, '\n'.join(logs.output))
                self.assertIn('"retry_after_s": 30', '\n'.join(logs.output))
                self.assertEqual(len(requests), 1)
                self.assert_private(logs.output)

    def test_timeout_and_connection_errors_use_sdk_real_exceptions(self):
        for error_type, sdk_type, category in [
            (httpx2.ReadTimeout, APITimeoutError, 'openrouter_timeout'),
            (httpx2.ConnectError, APIConnectionError, 'openrouter_connection')]:
            with self.subTest(category=category):
                def handler(request):
                    raise error_type(SECRET + PERSON, request=request)
                with self.assertLogs(LOG, level='INFO') as logs, transport_client(handler):
                    with self.assertRaises(sdk_type):
                        perguntar_openrouter(PERSON)
                self.assertIn(category, '\n'.join(logs.output))
                self.assert_private(logs.output)

    def test_missing_key_client_is_logged(self):
        with patch('core.ia.client', None), self.assertLogs(LOG, level='INFO') as logs:
            with self.assertRaises(FalhaIA):
                perguntar_openrouter(PERSON)
        self.assertIn('openrouter_not_configured', '\n'.join(logs.output))
        self.assert_private(logs.output)

    def test_response_empty_choices_and_empty_content(self):
        for payload, category in [
            ({'choices': []}, 'openrouter_empty_choices'),
            (completion(None, 'length'), 'openrouter_empty_content'),
            (completion('   '), 'openrouter_empty_content')]:
            with self.subTest(category=category):
                with self.assertLogs(LOG, level='INFO') as logs, transport_client(
                        lambda request: httpx2.Response(200, json=payload)):
                    with self.assertRaises(FalhaIA):
                        perguntar_openrouter(PERSON)
                self.assertIn(category, '\n'.join(logs.output))

    def test_http_200_error_body_is_identified(self):
        payload = {'error': {'code': 429, 'message': SECRET}}
        with self.assertLogs(LOG, level='INFO') as logs, transport_client(
                lambda request: httpx2.Response(200, json=payload)):
            with self.assertRaises(FalhaIA) as ctx:
                perguntar_openrouter(PERSON)
        self.assertEqual(ctx.exception.categoria, 'openrouter_rate_limit')
        self.assert_private(logs.output)

    def test_truncated_response_metadata_is_logged_without_content(self):
        with self.assertLogs(LOG, level='INFO') as logs, transport_client(
                lambda request: httpx2.Response(200, json=completion(PERSON, 'length'))):
            with self.assertRaises(FalhaIA) as ctx:
                perguntar_openrouter(PERSON)
        self.assertEqual(ctx.exception.categoria, 'openrouter_truncated_response')
        self.assertIn('"finish_reason": "length"', '\n'.join(logs.output))
        self.assert_private(logs.output)

    def test_planner_error_categories_preserve_causes_and_redact_input(self):
        for raw, category in [
            (PERSON, 'planner_invalid_json'), ('{', 'planner_invalid_json'),
            ('[]', 'planner_invalid_schema'), ('{}', 'planner_invalid_action'),
            ('{"acao":"x"}', 'planner_invalid_action'),
            ('{"acao":"consultar","consultas":[]}', 'planner_invalid_queries'),
            (None, 'planner_content_incompatible')]:
            with self.subTest(category=category), self.assertLogs(LOG, level='INFO') as logs:
                with self.assertRaises(FalhaIA) as ctx:
                    _interpretar_plano(raw)
            self.assertEqual(ctx.exception.categoria, category)
            if category == 'planner_invalid_json':
                self.assertIsInstance(ctx.exception.__cause__, json.JSONDecodeError)
            self.assert_private(logs.output)

    def test_invalid_provider_json_never_logs_response_text(self):
        with self.assertLogs(LOG, level='INFO') as logs, transport_client(
                lambda request: httpx2.Response(200, text=SECRET, headers={'Content-Type': 'application/json'})):
            with self.assertRaises(Exception):
                perguntar_openrouter(PERSON)
        self.assert_private(logs.output)


class EndpointDiagnosticTests(TestCase):
    # Testa o contrato HTTP do assistente e o diagnóstico de falhas internas.
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_superuser('diagnostic_admin', 'private@example.com', None)
        setor = Setor.objects.create(nome=PERSON)
        cls.obra = Obra.objects.create(nome=PERSON, setor=setor, unidade=PERSON,
            responsavel=PERSON, data_inicio='2026-01-01', data_fim='2026-12-01')
        Despesa.objects.create(obra=cls.obra, data='2026-11-01', categoria='Serviços', valor=7)

    def setUp(self):
        self.client.force_login(self.user)

    def send(self):
        return self.client.post(reverse('assistente_chat'),
            json.dumps({'pergunta': 'quero saber sobre os gastos'}),
            content_type='application/json')

    def test_unstructured_provider_reply_is_rejected_without_fabrication(self):
        with patch('core.ia.perguntar_openrouter', return_value='Posso ajudar com os gastos.'):
            with self.assertLogs(LOG, level='INFO') as logs:
                response = self.send()
        self.assertEqual(response.status_code, 503)
        self.assertIn('A IA está indisponível', response.json()['erro'])
        self.assertIn('planner_invalid_json', '\n'.join(logs.output))
        self.assertNotIn('quero saber', '\n'.join(logs.output))

    def test_valid_plan_runs_real_orm_and_retains_single_trace(self):
        replies = iter([completion('{"acao":"consultar","consultas":[{"recurso":"gastos"}]}'),
                        completion('{"acao":"responder"}'), completion('Há despesas registradas no SIGO.')])
        with transport_client(lambda request: httpx2.Response(200, json=next(replies))):
            with self.assertLogs(LOG, level='INFO') as logs, CaptureQueriesContext(connection) as queries:
                response = self.send()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any('SUM(' in q['sql'].upper() for q in queries.captured_queries))
        events = [json.loads(r.getMessage()) for r in logs.records]
        self.assertEqual(len({e['trace'] for e in events}), 1)
        self.assertTrue(any(e.get('recurso') == 'gastos' for e in events))
        self.assertTrue(any(e.get('etapa') == 'memoria_salvar' and e['evento'] == 'sucesso' for e in events))
        for private in (PERSON, SECRET, 'quero saber', '7.00', 'private@example.com'):
            self.assertNotIn(private, '\n'.join(logs.output))

    def test_orm_failure_is_not_misclassified_as_provider_failure(self):
        with patch('core.ia.perguntar_openrouter', return_value='{"acao":"consultar","consultas":[{"recurso":"gastos"}]}'):
            with patch('core.assistente._consultar_ferramenta', side_effect=OperationalError(SQL + SECRET)):
                with self.assertLogs(LOG, level='INFO') as logs:
                    response = self.send()
        self.assertEqual(response.status_code, 503)
        self.assertIn('database_error', '\n'.join(logs.output))
        self.assertNotIn(SQL, '\n'.join(logs.output))
        self.assertNotIn(SECRET, '\n'.join(logs.output))

    def test_session_read_failure_is_diagnosed_and_returns_same_contract(self):
        with patch('core.memoria_ia.obras_permitidas', side_effect=OperationalError(SECRET)):
            with self.assertLogs(LOG, level='INFO') as logs:
                response = self.send()
        self.assertEqual(response.status_code, 503)
        self.assertIn('memoria_carregar', '\n'.join(logs.output))
        self.assertIn('database_error', '\n'.join(logs.output))
        self.assertNotIn(SECRET, '\n'.join(logs.output))

    def test_session_save_failure_is_diagnosed_without_saving_turn(self):
        from .memoria_ia import salvar_conversa
        class BrokenSession(dict):
            def __getitem__(self, key):
                raise RuntimeError(SECRET)
        request = SimpleNamespace(session=BrokenSession())
        with self.assertLogs(LOG, level='INFO') as logs:
            with self.assertRaises(RuntimeError):
                salvar_conversa(request, 'c', [], PERSON, PERSON)
        self.assertIn('memoria_salvar', '\n'.join(logs.output))
        self.assertNotIn(SECRET, '\n'.join(logs.output))

    def test_fallback_is_visible(self):
        from .ia import responder_pergunta_sigo
        with patch('core.ia.perguntar_openrouter', side_effect=TimeoutError(SECRET)):
            with self.assertLogs(LOG, level='INFO') as logs:
                answer = responder_pergunta_sigo('Quais obras estão em andamento?', self.user, [])
        self.assertIn('Não há obras', answer)
        self.assertIn('fallback_local', '\n'.join(logs.output))
        self.assertNotIn(SECRET, '\n'.join(logs.output))

    def test_invalid_tool_arguments_remain_recoverable_and_logged(self):
        with self.assertLogs(LOG, level='INFO') as logs:
            with self.assertRaises(ValueError):
                consultar_ferramenta({'recurso': 'gastos', 'sql': SQL}, self.user)
        self.assertIn('invalid_arguments', '\n'.join(logs.output))
        self.assertNotIn(SQL, '\n'.join(logs.output))
