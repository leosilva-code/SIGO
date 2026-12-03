# Testes automatizados do SIGO.

from types import SimpleNamespace
import base64
import json
import re
import uuid
import zlib
from datetime import date
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from django.db import connections
from django.test import SimpleTestCase, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone
from django.urls import reverse
from django.contrib.auth.models import User
from django import forms
from .forms import (
    CompraForm,
    DespesaForm,
    FornecedorForm,
    MovimentacaoMaterialForm,
    ObraForm,
    RelatorioForm,
    UsuarioForm,
)
from .models import (
    Contato, Setor, Obra, Fornecedor, Despesa, ConfiguracaoFinanceira,
    Compra, ItemCompra, Material, PerfilUsuario, MovimentacaoMaterial,
)
from .estoque import obter_estoque_material


# Testa o cliente OpenRouter sem chamadas externas.
class OpenRouterClientTests(SimpleTestCase):
    @patch('core.ia.client')
    def test_sends_assistant_prompt_through_openrouter(self, client):
        from .ia import perguntar_openrouter

        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='Resposta mockada'))]
        )

        resposta = perguntar_openrouter('Pergunta de teste')

        self.assertEqual(resposta, 'Resposta mockada')
        client.chat.completions.create.assert_called_once()
        chamada = client.chat.completions.create.call_args.kwargs
        self.assertEqual(chamada['model'], 'openrouter/free')
        self.assertEqual(chamada['messages'][-1]['content'], 'Pergunta de teste')

    @patch('core.ia.client')
    def test_sends_json_mode_when_requested_for_planning(self, client):
        from .ia import perguntar_openrouter

        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(
                finish_reason='stop',
                message=SimpleNamespace(content='{"acao":"responder"}'),
            )]
        )

        resposta = perguntar_openrouter(
            'Planeje a resposta.', response_format={'type': 'json_object'}
        )

        self.assertEqual(resposta, '{"acao":"responder"}')
        self.assertEqual(
            client.chat.completions.create.call_args.kwargs['response_format'],
            {'type': 'json_object'},
        )


# Testa os dados e as permissões da página inicial.
class HomeDataAuditTests(TestCase):
    def setUp(self):
        self.setor_a = Setor.objects.create(nome='Setor Home A')
        self.setor_b = Setor.objects.create(nome='Setor Home B')
        self.obra_a_andamento = self.criar_obra(
            'Obra A em andamento', self.setor_a, 'andamento', 30, 1, 'Galpão A'
        )
        self.obra_a_concluida = self.criar_obra(
            'Obra A concluída', self.setor_a, 'concluida', 100, 2
        )
        self.obra_b_andamento = self.criar_obra(
            'Obra B em andamento', self.setor_b, 'andamento', 90, 1
        )
        self.obra_b_planejada = self.criar_obra(
            'Obra B planejada', self.setor_b, 'planejada', 0, 2
        )

        Fornecedor.objects.create(
            nome='Fornecedor ativo Home',
            cnpj='11.111.111/0001-11',
            categoria='Materiais',
            endereco='Rua A',
            ativo=True,
        )
        Fornecedor.objects.create(
            nome='Fornecedor inativo Home',
            cnpj='22.222.222/0001-22',
            categoria='Materiais',
            endereco='Rua B',
            ativo=False,
        )
        Material.objects.create(nome='Material Home A', categoria='Categoria A')
        Material.objects.create(nome='Material Home B', categoria='Categoria B')

        self.admin = User.objects.create_user(
            username='home_admin',
            password='senha123',
            is_superuser=True,
            is_staff=True,
        )
        self.financeiro = self.criar_usuario('home_financeiro', 'financeiro')
        self.gestor = self.criar_usuario(
            'home_gestor', 'gestor', setor=self.setor_a
        )
        self.responsavel = self.criar_usuario(
            'home_responsavel', 'responsavel', setor=self.setor_a
        )
        self.responsavel.perfil_sigo.obras_autorizadas.add(
            self.obra_a_andamento,
            self.obra_a_concluida,
            self.obra_b_andamento,
        )
        self.consulta = self.criar_usuario(
            'home_consulta', 'consulta', setor=self.setor_b
        )

    @staticmethod
    def criar_obra(nome, setor, status, progresso, ordem, local_interno=''):
        return Obra.objects.create(
            nome=nome,
            setor=setor,
            unidade=f'Unidade {setor.nome}',
            local_interno=local_interno,
            responsavel='Responsável de teste',
            data_inicio=date(2026, 1, 1),
            data_fim=date(2026, 12, 31),
            progresso=progresso,
            ordem=ordem,
            status=status,
        )

    @staticmethod
    def criar_usuario(username, perfil, setor=None):
        usuario = User.objects.create_user(username=username, password='senha123')
        PerfilUsuario.objects.create(usuario=usuario, perfil=perfil, setor=setor)
        return usuario

    def obter_home(self, usuario):
        self.client.force_login(usuario)
        return self.client.get(reverse('home'))

    def test_global_indicators_use_current_database_records(self):
        response = self.obter_home(self.admin)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['obras_ativas'], 2)
        self.assertEqual(response.context['obras_total'], 4)
        self.assertEqual(response.context['fornecedores'], 1)
        self.assertEqual(response.context['materiais'], 2)
        self.assertEqual(
            list(response.context['obras_ativas_lista'].values_list('nome', flat=True)),
            ['Obra A em andamento', 'Obra B em andamento'],
        )

    def test_home_scopes_works_to_each_profile_permissions(self):
        casos = (
            (self.financeiro, 4, 2, {'Obra A em andamento', 'Obra B em andamento'}),
            (self.gestor, 2, 1, {'Obra A em andamento'}),
            (self.responsavel, 2, 1, {'Obra A em andamento'}),
            (self.consulta, 4, 2, {'Obra A em andamento', 'Obra B em andamento'}),
        )

        for usuario, total, ativas, nomes_ativos in casos:
            with self.subTest(perfil=usuario.perfil_sigo.perfil):
                response = self.obter_home(usuario)
                self.assertEqual(response.context['obras_total'], total)
                self.assertEqual(response.context['obras_ativas'], ativas)
                self.assertEqual(
                    set(response.context['obras_ativas_lista'].values_list('nome', flat=True)),
                    nomes_ativos,
                )

    def test_suppliers_indicator_is_limited_to_financial_profiles(self):
        for usuario in (self.admin, self.financeiro):
            with self.subTest(usuario=usuario.username):
                response = self.obter_home(usuario)
                self.assertContains(response, reverse('fornecedores'))
                self.assertEqual(response.context['fornecedores'], 1)

        for usuario in (self.gestor, self.responsavel, self.consulta):
            with self.subTest(usuario=usuario.username):
                response = self.obter_home(usuario)
                self.assertNotContains(response, reverse('fornecedores'))
                self.assertNotContains(response, 'Fornecedores ativos')

    def test_quick_access_links_to_works_and_materials(self):
        response = self.obter_home(self.consulta)

        self.assertContains(response, reverse('obras'))
        self.assertContains(response, reverse('materiais'))
        self.assertContains(response, '<strong>Obras</strong>')
        self.assertContains(response, '<strong>Materiais</strong>')

    def test_progress_is_stored_and_location_fields_are_shown(self):
        response = self.obter_home(self.admin)

        self.assertContains(response, '30%')
        self.assertContains(response, '90%')
        self.assertContains(response, 'Galpão A')
        self.assertContains(response, self.obra_a_andamento.unidade)

    def test_progress_form_rejects_values_outside_zero_to_one_hundred(self):
        dados = {
            'nome': 'Obra com progresso validado',
            'setor': self.setor_a.pk,
            'unidade': 'Unidade de teste',
            'local_interno': '',
            'centro_custo': '',
            'orcamento': '0',
            'responsavel': 'Responsável de teste',
            'data_inicio': '2026-01-01',
            'data_fim': '2026-12-31',
            'ordem': '1',
            'status': 'andamento',
        }

        for progresso in (-1, 101):
            with self.subTest(progresso=progresso):
                form = ObraForm(data={**dados, 'progresso': progresso})
                self.assertFalse(form.is_valid())
                self.assertIn('progresso', form.errors)

        for progresso in (0, 100):
            with self.subTest(progresso=progresso):
                form = ObraForm(data={**dados, 'progresso': progresso})
                self.assertTrue(form.is_valid(), form.errors)

    def test_indicators_refresh_after_database_changes(self):
        self.obra_a_andamento.status = 'planejada'
        self.obra_a_andamento.progresso = 55
        self.obra_a_andamento.save()
        Fornecedor.objects.filter(ativo=True).update(ativo=False)
        Material.objects.create(nome='Material Home C', categoria='Categoria C')

        response = self.obter_home(self.admin)
        self.assertEqual(response.context['obras_ativas'], 1)
        self.assertEqual(response.context['obras_total'], 4)
        self.assertEqual(response.context['fornecedores'], 0)
        self.assertEqual(response.context['materiais'], 3)
        self.assertNotContains(response, 'Obra A em andamento')

        self.obra_a_concluida.delete()
        Fornecedor.objects.create(
            nome='Novo fornecedor Home',
            cnpj='33.333.333/0001-33',
            categoria='Materiais',
            endereco='Rua C',
            ativo=True,
        )
        response = self.obter_home(self.admin)
        self.assertEqual(response.context['obras_total'], 3)
        self.assertEqual(response.context['fornecedores'], 1)
        self.assertEqual(response.context['materiais'], 3)

    def test_shortcuts_and_destination_views_enforce_profile_permissions(self):
        urls = {
            'dashboard': reverse('dashboard'),
            'nova_obra': reverse('nova_obra'),
            'compras': reverse('compras'),
            'relatorios': reverse('relatorios'),
        }
        acessos_esperados = (
            (self.admin, (200, 200, 200, 200)),
            (self.financeiro, (200, 403, 200, 200)),
            (self.gestor, (403, 200, 403, 403)),
            (self.responsavel, (403, 403, 403, 403)),
            (self.consulta, (403, 403, 403, 403)),
        )

        for usuario, status_esperados in acessos_esperados:
            with self.subTest(perfil=usuario.username):
                home = self.obter_home(usuario)
                for nome, status_esperado in zip(urls, status_esperados):
                    with self.subTest(url=nome):
                        self.assertEqual(
                            self.client.get(urls[nome]).status_code,
                            status_esperado,
                        )
                        if status_esperado == 200:
                            self.assertContains(home, urls[nome])
                        else:
                            self.assertNotContains(home, urls[nome])

                obras = self.client.get(reverse('obras'))
                self.assertEqual(obras.status_code, 200)
                self.assertContains(home, reverse('obras'))

    def test_works_list_and_details_respect_profile_scope(self):
        casos = (
            (
                self.admin,
                {
                    self.obra_a_andamento,
                    self.obra_a_concluida,
                    self.obra_b_andamento,
                    self.obra_b_planejada,
                },
            ),
            (
                self.financeiro,
                {
                    self.obra_a_andamento,
                    self.obra_a_concluida,
                    self.obra_b_andamento,
                    self.obra_b_planejada,
                },
            ),
            (self.gestor, {self.obra_a_andamento, self.obra_a_concluida}),
            (self.responsavel, {self.obra_a_andamento, self.obra_a_concluida}),
            (
                self.consulta,
                {
                    self.obra_a_andamento,
                    self.obra_a_concluida,
                    self.obra_b_andamento,
                    self.obra_b_planejada,
                },
            ),
        )

        for usuario, obras_esperadas in casos:
            with self.subTest(perfil=usuario.username):
                self.client.force_login(usuario)
                response = self.client.get(reverse('obras'))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(set(response.context['obras']), obras_esperadas)

        for usuario, obra_sem_acesso in (
            (self.gestor, self.obra_b_andamento),
            (self.responsavel, self.obra_b_andamento),
        ):
            with self.subTest(perfil=usuario.username, obra=obra_sem_acesso.pk):
                self.client.force_login(usuario)
                response = self.client.get(
                    reverse('obra_detalhe', args=[obra_sem_acesso.pk])
                )
                self.assertEqual(response.status_code, 404)

        self.client.force_login(self.consulta)
        response = self.client.get(
            reverse('obra_detalhe', args=[self.obra_a_andamento.pk])
        )
        self.assertEqual(response.status_code, 403)

    def test_works_search_matches_responsible_and_location_within_scope(self):
        self.obra_a_andamento.responsavel = 'Ana de Obras'
        self.obra_a_andamento.save(update_fields=['responsavel'])
        self.client.force_login(self.admin)

        casos = (
            ('Ana de Obras', [self.obra_a_andamento]),
            ('Galpão A', [self.obra_a_andamento]),
            (
                self.obra_a_andamento.unidade,
                [self.obra_a_andamento, self.obra_a_concluida],
            ),
        )
        for termo, obras_esperadas in casos:
            with self.subTest(termo=termo):
                response = self.client.get(reverse('obras'), {'busca': termo})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context['obras']), obras_esperadas)

    def test_home_with_no_records_renders_zero_indicators_and_empty_state(self):
        Obra.objects.all().delete()
        Fornecedor.objects.all().delete()
        Material.objects.all().delete()

        response = self.obter_home(self.admin)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['obras_ativas'], 0)
        self.assertEqual(response.context['obras_total'], 0)
        self.assertEqual(response.context['fornecedores'], 0)
        self.assertEqual(response.context['materiais'], 0)
        self.assertContains(response, 'Nenhuma obra em andamento no momento.')


# Testa o acesso às mensagens de contato.
class ContatoRecentMessagesVisibilityTests(TestCase):
    def setUp(self):
        self.normal_user = User.objects.create_user(
            username='normaluser',
            password='senha123',
            is_staff=False,
            is_superuser=False,
        )


        self.admin_user = User.objects.create_user(
            username='adminuser',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )

        Contato.objects.create(
            nome='João da Silva',
            email='joao@example.com',
            assunto='suporte',
            mensagem='Mensagem de teste para o contato.',
        )

    def test_admin_user_can_see_recent_messages(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('contato'))

        self.assertContains(response, 'Mensagens recentes')
        self.assertContains(response, 'Mensagem de teste para o contato.')

    def test_non_admin_user_cannot_see_recent_messages(self):
        self.client.force_login(self.normal_user)
        response = self.client.get(reverse('contato'))

        self.assertNotContains(response, 'Mensagens recentes')
        self.assertNotContains(response, 'Mensagem de teste para o contato.')


# Testa autenticação, CSRF e respostas da API do assistente.
class AssistenteChatEndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='assistenteuser',
            password='senha123',
            is_superuser=True,
            is_staff=True,
        )
        self.url = reverse('assistente_chat')

    def test_authenticated_post_returns_assistant_answer_as_json(self):
        self.client.force_login(self.user)

        with patch('core.views.responder_pergunta_sigo', return_value='Há duas obras em andamento.') as responder:
            response = self.client.post(
                self.url,
                data=json.dumps({'pergunta': 'Quais obras estão em andamento?'}),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'resposta': 'Há duas obras em andamento.'})
        responder.assert_called_once_with(
            'Quais obras estão em andamento?',
            self.user,
            historico=[],
        )

    def test_endpoint_requires_authentication(self):
        response = self.client.post(
            self.url,
            data=json.dumps({'pergunta': 'Quais materiais estão em falta?'}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_consulta_can_use_assistant(self):
        user = User.objects.create_user(username='assistenteconsulta', password='senha123')
        PerfilUsuario.objects.create(usuario=user, perfil='consulta')
        self.client.force_login(user)

        with patch('core.views.responder_pergunta_sigo', return_value='Informação autorizada.') as responder:
            response = self.client.post(
                self.url,
                data=json.dumps({'pergunta': 'Mostre os gastos.'}),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 200)
        responder.assert_called_once()

    def test_all_recognized_profiles_can_use_assistant(self):
        setor = Setor.objects.create(nome='Setor IA')
        profiles = ('administrador', 'financeiro', 'gestor', 'responsavel', 'consulta')
        for index, profile in enumerate(profiles):
            with self.subTest(profile=profile):
                user = User.objects.create_user(
                    username=f'assistente-{index}',
                    password='senha123',
                )
                PerfilUsuario.objects.create(
                    usuario=user,
                    perfil=profile,
                    setor=setor if profile != 'administrador' else None,
                )
                self.client.force_login(user)
                with patch('core.views.responder_pergunta_sigo', return_value='Informação autorizada.'):
                    response = self.client.post(
                        self.url,
                        data=json.dumps({'pergunta': 'Como estão as informações permitidas?'}),
                        content_type='application/json',
                    )
                self.assertEqual(response.status_code, 200)

    def test_user_without_profile_cannot_use_assistant(self):
        user = User.objects.create_user(username='semperfil', password='senha123')
        self.client.force_login(user)
        with patch('core.views.responder_pergunta_sigo') as responder:
            response = self.client.post(
                self.url,
                data=json.dumps({'pergunta': 'Mostre dados.'}),
                content_type='application/json',
            )
        self.assertEqual(response.status_code, 403)
        responder.assert_not_called()

    def test_endpoint_requires_csrf_token(self):
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(
            self.url,
            data=json.dumps({'pergunta': 'Quais obras estão em andamento?'}),
            content_type='application/json',
        )

        self.assertEqual(response.status_code, 403)

    def test_temporary_ai_test_route_is_not_registered(self):
        response = self.client.get('/ia/teste/')

        self.assertEqual(response.status_code, 404)

    def test_endpoint_rejects_empty_and_oversized_questions(self):
        self.client.force_login(self.user)

        for pergunta in ('  ', 'x' * 501):
            with self.subTest(tamanho=len(pergunta)):
                response = self.client.post(
                    self.url,
                    data=json.dumps({'pergunta': pergunta}),
                    content_type='application/json',
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn('erro', response.json())

    def test_gemini_error_returns_friendly_json_without_internal_details(self):
        self.client.force_login(self.user)

        with patch('core.views.responder_pergunta_sigo', side_effect=RuntimeError('segredo interno')):
            response = self.client.post(
                self.url,
                data=json.dumps({'pergunta': 'Quais fornecedores estão cadastrados?'}),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {
                'erro': (
                    'A IA está indisponível neste momento. Perguntas sobre materiais em falta, '
                    'obras em andamento, gastos deste mês e fornecedores cadastrados podem ser '
                    'respondidas diretamente pelo SIGO.'
                )
            },
        )
        self.assertNotContains(response, 'segredo interno', status_code=503)


# Testa os dados de estoque e despesas usados pela IA.
class AssistenteContextDataTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='assistant_context_admin',
            email='assistant_context_admin@example.com',
            password='senha123',
        )

    @patch('core.ia.timezone.localdate', return_value=date(2026, 10, 8))
    def test_context_uses_real_stock_and_monthly_purchase_expenses(self, _localdate):
        from .ia import consultar_dados_sigo
        from .models import MovimentacaoMaterial

        setor = Setor.objects.create(nome='Setor do assistente')
        obra = Obra.objects.create(
            nome='Obra em andamento',
            setor=setor,
            unidade='Unidade A',
            responsavel='Responsável A',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
            status='andamento',
        )
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor do assistente',
            cnpj='88.888.888/0001-88',
            categoria='Materiais',
            endereco='Rua Teste, 1',
        )
        material = Material.objects.create(
            nome='Cimento',
            categoria='Construção',
            quantidade_total='6.00',
            estoque_minimo='5.00',
        )
        compra = Compra.objects.create(
            obra=obra,
            fornecedor=fornecedor,
            data_compra='2026-10-03',
        )
        ItemCompra.objects.create(
            compra=compra,
            material=material,
            quantidade='2.00',
            valor_unitario='10.00',
        )
        Despesa.objects.create(
            obra=obra,
            compra=compra,
            data='2026-10-03',
            categoria='Materiais',
            valor='20.00',
        )
        Despesa.objects.create(
            obra=obra,
            data='2026-10-05',
            categoria='Manutenção',
            valor='15.00',
        )
        MovimentacaoMaterial.objects.create(
            material=material,
            obra=obra,
            tipo='utilizacao',
            quantidade='3.00',
            data='2026-10-06',
        )

        contexto = consultar_dados_sigo(self.user)

        self.assertEqual(contexto['materiais_em_falta']['total'], 1)
        self.assertEqual(contexto['materiais_em_falta']['itens'][0]['saldo'], '5.00')
        self.assertEqual(contexto['obras_em_andamento']['total'], 1)
        self.assertEqual(contexto['fornecedores_cadastrados']['total'], 1)
        self.assertEqual(Decimal(contexto['gastos_mes_atual']['compras']), Decimal('20.0000'))
        self.assertEqual(Decimal(contexto['gastos_mes_atual']['despesas_manuais']), Decimal('15.00'))
        self.assertEqual(Decimal(contexto['gastos_mes_atual']['total']), Decimal('35.0000'))


# Testa as respostas locais do assistente sem OpenRouter.
class AssistenteOperationalFallbackTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='assistant_operational_admin',
            email='assistant_operational_admin@example.com',
            password='senha123',
        )
        self.contexto = {
            'materiais_em_falta': {
                'total': 1,
                'itens': [{'nome': 'Cimento', 'saldo': '2.00', 'estoque_minimo': '5.00'}],
            },
            'obras_em_andamento': {
                'total': 1,
                'itens': [{
                    'nome': 'Escola', 'setor__nome': 'Obras', 'unidade': 'Unidade A',
                    'progresso': 40, 'data_fim': '2026-12-31',
                }],
            },
            'gastos_mes_atual': {
                'mes': '2026-10', 'compras': '1000.0000',
                'despesas_manuais': '250.00', 'total': '1250.0000',
            },
            'fornecedores_cadastrados': {
                'total': 1,
                'itens': [{
                    'nome': 'Fornecedor A', 'categoria': 'Materiais',
                    'cidade': 'São Paulo', 'ativo': True,
                }],
            },
        }

    @patch('core.ia.consultar_dados_sigo')
    @patch('core.ia.consultar_fornecedores')
    @patch('core.ia.perguntar_openrouter')
    def test_common_operational_questions_do_not_need_gemini(
        self, perguntar_openrouter, consultar_fornecedores, consultar_dados
    ):
        from .ia import responder_pergunta_sigo

        consultar_dados.return_value = self.contexto
        consultar_fornecedores.return_value = (
            1,
            [{
                'nome': 'Fornecedor A', 'categoria': 'Materiais',
                'cidade': 'São Paulo', 'ativo': True,
            }],
        )
        casos = (
            ('Quais materiais estão em falta?', 'Cimento'),
            ('Quais obras estão em andamento?', 'Escola'),
            ('Quanto gastamos este mês?', 'R$ 1.250,00'),
            ('Quais fornecedores estão cadastrados?', 'Fornecedor A'),
            ('informações dos fornecedores', 'Fornecedor A'),
        )

        for pergunta, trecho_esperado in casos:
            with self.subTest(pergunta=pergunta):
                resposta = responder_pergunta_sigo(pergunta, self.user)
                self.assertIn(trecho_esperado, resposta)

        perguntar_openrouter.assert_not_called()

    def test_supplier_name_search_filters_real_orm_results(self):
        from .ia import consultar_fornecedores

        Fornecedor.objects.create(
            nome='Construtora Atlas',
            cnpj='11.222.333/0001-44',
            categoria='Construção',
            endereco='Rua A, 10',
            cidade='Campinas',
        )
        Fornecedor.objects.create(
            nome='Materiais Horizonte',
            cnpj='22.333.444/0001-55',
            categoria='Materiais',
            endereco='Rua B, 20',
            cidade='Santos',
        )

        total, fornecedores = consultar_fornecedores(
            'informações da Construtora Atlas',
            self.user,
        )

        self.assertEqual(total, 1)
        self.assertEqual(fornecedores[0]['nome'], 'Construtora Atlas')


# Testa a busca global e suas permissões.
class GlobalSearchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='buscador',
            password='senha123',
        )
        setor = Setor.objects.create(nome='Infraestrutura')
        obra = Obra.objects.create(
            nome='Obra Biblioteca',
            setor=setor,
            unidade='Unidade A',
            responsavel='Ana',
            data_inicio='2025-01-01',
            data_fim='2025-12-31',
        )
        PerfilUsuario.objects.create(usuario=self.user, perfil='consulta', setor=setor)

    def test_global_search_returns_matching_records(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('buscar'), {'q': 'Biblioteca'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Obra Biblioteca')
        self.assertContains(response, 'Obra')

    def test_global_search_suggestions_return_matching_records_as_json(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('buscar'), {
            'q': 'Biblioteca',
            'sugestoes': '1',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['resultados'][0]['nome'], 'Obra Biblioteca')
        self.assertEqual(response.json()['resultados'][0]['tipo'], 'Obra')

    def test_global_search_returns_all_records_for_section_name(self):
        Fornecedor.objects.create(
            nome='Fornecedor da Busca',
            cnpj='77.777.777/0001-77',
            categoria='Materiais',
            endereco='Rua Teste, 1',
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse('buscar'), {'q': 'Fornecedores'})

        self.assertNotContains(response, 'Fornecedor da Busca')

    def test_finance_profile_can_search_suppliers(self):
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor Financeiro',
            cnpj='77.777.777/0001-78',
            categoria='Materiais',
            endereco='Rua Teste, 2',
        )
        financeiro = User.objects.create_user(username='buscadorfinanceiro', password='senha123')
        PerfilUsuario.objects.create(usuario=financeiro, perfil='financeiro')
        self.client.force_login(financeiro)
        response = self.client.get(reverse('buscar'), {'q': fornecedor.nome})

        self.assertContains(response, 'Fornecedor Financeiro')


# Testa o dashboard com diferentes dados e configurações.
class DashboardRegressionTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='adminuser',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )

        setor = Setor.objects.create(nome='Infraestrutura', ativo=True)
        Obra.objects.create(
            nome='Obra sem orçamento',
            setor=setor,
            unidade='Unidade A',
            local_interno='Local A',
            centro_custo='CC1',
            responsavel='Responsável A',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
            progresso=0,
            ordem=1,
            status='andamento',
        )

    def test_dashboard_does_not_crash_when_obra_has_no_orcamento_field(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)

    def test_dashboard_shows_operational_counts_inside_their_cards(self):
        setor = Setor.objects.first()
        Obra.objects.create(
            nome='Obra planejada',
            setor=setor,
            unidade='Unidade B',
            local_interno='Local B',
            centro_custo='CC2',
            responsavel='Responsável B',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
            progresso=0,
            ordem=2,
            status='planejada',
        )

        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.context['obras_ativas'], 1)
        self.assertEqual(response.context['obras_planejadas'], 1)
        self.assertContains(response, '<div class="painel-indicador-resumo">', html=False)
        self.assertContains(response, '1 planejadas')
        self.assertContains(response, '1 ativos')

    def test_dashboard_counts_only_materials_below_minimum_stock(self):
        Material.objects.create(
            nome='Abaixo do mínimo',
            categoria='Geral',
            quantidade_total='4.99',
            estoque_minimo='5.00',
        )
        Material.objects.create(
            nome='No mínimo',
            categoria='Geral',
            quantidade_total='5.00',
            estoque_minimo='5.00',
        )
        Material.objects.create(
            nome='Acima do mínimo',
            categoria='Geral',
            quantidade_total='5.01',
            estoque_minimo='5.00',
        )

        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.context['materiais_estoque_baixo'], 1)
        self.assertContains(response, '1 material com estoque baixo')

    def test_dashboard_calculates_total_gasto_from_work_budgets(self):
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor Dashboard',
            cnpj='55.555.555/0001-55',
            categoria='Materiais',
            endereco='Rua Teste, 1',
        )
        material = Material.objects.create(nome='Material Dashboard', categoria='Geral')
        obra = Obra.objects.first()
        compra = Compra.objects.create(
            obra=obra,
            fornecedor=fornecedor,
            data_compra='2026-09-22',
        )
        ItemCompra.objects.create(
            compra=compra,
            material=material,
            quantidade=2,
            valor_unitario='125.50',
        )
        Despesa.objects.create(
            obra=obra,
            compra=compra,
            data='2026-09-22',
            categoria='Materiais',
            valor='251.00',
        )
        obra.orcamento = '1000.00'
        obra.save(update_fields=['orcamento'])
        ConfiguracaoFinanceira.objects.create(orcamento_total='1000.00', total_gasto='0.00')

        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.context['total_gasto'], Decimal('1000.00'))
        self.assertNotContains(response, 'name="total_gasto"')

        financeiro_response = self.client.get(reverse('financeiro'))
        self.assertEqual(financeiro_response.status_code, 200)
        self.assertEqual(financeiro_response.context['total_gasto_formatado'], 'R$ 1.000,00')
        self.assertEqual(financeiro_response.context['saldo_formatado'], 'R$ 0,00')

    def test_dashboard_uses_configured_budget_over_sum_of_works(self):
        obra = Obra.objects.first()
        obra.orcamento = '500000.00'
        obra.save(update_fields=['orcamento'])
        ConfiguracaoFinanceira.objects.create(orcamento_total='1000000.00', total_gasto='0.00')

        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('dashboard'))

        self.assertEqual(str(response.context['orcamento_total']), '1000000.00')
        self.assertContains(response, 'R$ 1,0 milhão')

    def test_obra_detail_formats_currency_with_thousand_separators(self):
        setor = Setor.objects.first()
        obra = Obra.objects.create(
            nome='Obra com orçamento grande',
            setor=setor,
            unidade='Unidade C',
            local_interno='Local C',
            centro_custo='CC3',
            responsavel='Responsável C',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
            progresso=40,
            ordem=3,
            status='andamento',
            orcamento='12345.67',
        )
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor da obra',
            cnpj='88.888.888/0001-88',
            categoria='Materiais',
            endereco='Rua Teste, 2',
        )
        material = Material.objects.create(nome='Material da obra', categoria='Geral')
        compra = Compra.objects.create(
            obra=obra,
            fornecedor=fornecedor,
            data_compra='2026-06-01',
        )
        ItemCompra.objects.create(
            compra=compra,
            material=material,
            quantidade='1.00',
            valor_unitario='1234.56',
        )

        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('obra_detalhe', args=[obra.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'R$ 12.345,67')


# Testes funcionais e de usabilidade.
class CoreRequiredAcceptanceTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='core_acceptance_admin',
            email='core_acceptance_admin@example.com',
            password='Senha123!segura',
        )
        self.setor = Setor.objects.create(nome='Setor de aceitação')
        self.obra = Obra.objects.create(
            nome='Obra de aceitação',
            setor=self.setor,
            unidade='Unidade de teste',
            responsavel='Responsável de teste',
            data_inicio=date(2026, 1, 1),
            data_fim=date(2026, 12, 31),
            status='andamento',
        )
        self.fornecedor = Fornecedor.objects.create(
            nome='Fornecedor de aceitação',
            cnpj='66.555.444/0001-33',
            categoria='Materiais',
            endereco='Rua de teste, 1',
        )
        self.material = Material.objects.create(
            nome='Material base de aceitação',
            categoria='Base',
            quantidade_total='10.00',
            estoque_minimo='2.00',
            valor=10.00,
        )

    def criar_compra_com_item(self, *, data_compra, quantidade, valor_unitario):
        compra = Compra.objects.create(
            obra=self.obra,
            fornecedor=self.fornecedor,
            data_compra=data_compra,
        )
        ItemCompra.objects.create(
            compra=compra,
            material=self.material,
            quantidade=quantidade,
            valor_unitario=valor_unitario,
        )
        return compra

    def test_tu01_login_accepts_valid_credentials(self):
        response = self.client.post(reverse('login'), {
            'username': self.admin.username,
            'password': 'Senha123!segura',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_tu02_purchase_total_sums_item_values(self):
        compra = self.criar_compra_com_item(
            data_compra=date(2026, 3, 5),
            quantidade=Decimal('2.00'),
            valor_unitario=Decimal('12.50'),
        )
        ItemCompra.objects.create(
            compra=compra,
            material=self.material,
            quantidade=Decimal('3.00'),
            valor_unitario=Decimal('7.25'),
        )

        self.assertEqual(compra.total, Decimal('46.75'))

    def postar_compra(self, materiais, quantidades):
        self.client.force_login(self.admin)
        return self.client.post(reverse('nova_compra'), {
            'obra': str(self.obra.pk),
            'fornecedor': str(self.fornecedor.pk),
            'data_compra': timezone.localdate().isoformat(),
            'status': 'pago',
            'materiais': [str(material.pk) for material in materiais],
            'quantidade': quantidades,
        })

    def test_purchase_larger_than_stock_is_added_once_and_used_by_stock_consumers(self):
        self.material.quantidade_total = Decimal('77.00')
        self.material.estoque_minimo = Decimal('100.00')
        self.material.valor = 2.50
        self.material.save()

        response = self.postar_compra([self.material], ['78'])

        self.assertRedirects(response, reverse('compras'))
        self.assertEqual(Compra.objects.count(), 1)
        self.assertEqual(ItemCompra.objects.count(), 1)
        self.assertEqual(obter_estoque_material(self.material), Decimal('155.00'))
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantidade_total, Decimal('77.00'))
        self.assertEqual(Compra.objects.get().total, Decimal('195.00'))

        materiais_response = self.client.get(reverse('materiais'))
        saldo_materiais = next(
            item['saldo']
            for item in materiais_response.context['materiais']
            if item['material'].pk == self.material.pk
        )
        self.assertEqual(saldo_materiais, Decimal('155.00'))
        dashboard_response = self.client.get(reverse('dashboard'))
        self.assertEqual(dashboard_response.context['materiais_estoque_baixo'], 0)

        from .ia import consultar_dados_sigo
        contexto_ia = consultar_dados_sigo(self.admin)
        saldo_ia = next(
            item['saldo']
            for item in contexto_ia['materiais_estoque']['itens']
            if item['nome'] == self.material.nome
        )
        self.assertEqual(saldo_ia, '155.00')

    def test_purchase_accepts_material_with_zero_or_positive_stock(self):
        sem_estoque = Material.objects.create(
            nome='Material sem estoque',
            categoria='Base',
            quantidade_total='0.00',
            valor=3.00,
        )

        resposta_sem_estoque = self.postar_compra([sem_estoque], ['5'])
        self.assertRedirects(resposta_sem_estoque, reverse('compras'))
        self.assertEqual(obter_estoque_material(sem_estoque), Decimal('5.00'))

        resposta_estoque_positivo = self.postar_compra([self.material], ['2'])
        self.assertRedirects(resposta_estoque_positivo, reverse('compras'))
        self.assertEqual(obter_estoque_material(self.material), Decimal('12.00'))

    def test_purchase_with_multiple_materials_saves_every_item_and_total(self):
        segundo_material = Material.objects.create(
            nome='Segundo material de compra',
            categoria='Base',
            quantidade_total='4.00',
            valor=4.50,
        )

        response = self.postar_compra(
            [self.material, segundo_material],
            ['2', '3'],
        )

        self.assertRedirects(response, reverse('compras'))
        compra = Compra.objects.get()
        self.assertEqual(compra.itens.count(), 2)
        self.assertEqual(compra.total, Decimal('33.50'))
        self.assertEqual(obter_estoque_material(self.material), Decimal('12.00'))
        self.assertEqual(obter_estoque_material(segundo_material), Decimal('7.00'))

    def test_purchase_rejects_zero_negative_and_non_numeric_quantities(self):
        for quantidade in ('0', '-1', 'invalida', 'Infinity', '1.001'):
            with self.subTest(quantidade=quantidade):
                response = self.postar_compra([self.material], [quantidade])

                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['form'].non_field_errors())
                self.assertFalse(Compra.objects.exists())
                self.assertFalse(ItemCompra.objects.exists())
                self.assertEqual(obter_estoque_material(self.material), Decimal('10.00'))

    def test_purchase_post_preserves_profile_permissions(self):
        consulta = User.objects.create_user(
            username='compra_consulta',
            password='senha123',
        )
        PerfilUsuario.objects.create(usuario=consulta, perfil='consulta')
        self.client.force_login(consulta)

        response = self.client.post(reverse('nova_compra'), {
            'obra': str(self.obra.pk),
            'fornecedor': str(self.fornecedor.pk),
            'data_compra': timezone.localdate().isoformat(),
            'status': 'pago',
            'materiais': [str(self.material.pk)],
            'quantidade': ['1'],
        })

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Compra.objects.exists())

        financeiro = User.objects.create_user(
            username='compra_financeiro',
            password='senha123',
        )
        PerfilUsuario.objects.create(usuario=financeiro, perfil='financeiro')
        self.client.force_login(financeiro)
        resposta_financeiro = self.client.post(reverse('nova_compra'), {
            'obra': str(self.obra.pk),
            'fornecedor': str(self.fornecedor.pk),
            'data_compra': timezone.localdate().isoformat(),
            'status': 'pago',
            'materiais': [str(self.material.pk)],
            'quantidade': ['1'],
        })

        self.assertRedirects(resposta_financeiro, reverse('compras'))
        self.assertEqual(Compra.objects.count(), 1)

    def test_purchase_page_shows_stock_and_forecast_without_stock_limit_warning(self):
        self.material.quantidade_total = Decimal('77.00')
        self.material.save(update_fields=['quantidade_total'])
        self.client.force_login(self.admin)

        response = self.client.get(reverse('compras'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Estoque previsto')
        self.assertNotContains(response, 'Adicionar material')
        self.assertNotContains(response, 'Desculpa, a quantidade desejada está acima do estoque')
        self.assertContains(response, 'data-estoque="77')

    def test_purchase_rejects_unknown_material(self):
        self.client.force_login(self.admin)

        response = self.client.post(reverse('nova_compra'), {
            'obra': str(self.obra.pk),
            'fornecedor': str(self.fornecedor.pk),
            'data_compra': timezone.localdate().isoformat(),
            'status': 'pago',
            'materiais': ['99999999'],
            'quantidade': ['1'],
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertFalse(Compra.objects.exists())

    def test_tu03_registration_rejects_invalid_data(self):
        response = self.client.post(reverse('cadastro'), {
            'nome': 'Usuário inválido',
            'email': 'cadastro-invalido@example.com',
            'senha': '123',
            'confirmar_senha': '456',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'A senha deve ter pelo menos 6 caracteres.')
        self.assertContains(response, 'As senhas não coincidem.')
        self.assertFalse(User.objects.filter(username='cadastro-invalido@example.com').exists())

    def test_tu04_materials_page_lists_registered_products(self):
        Material.objects.create(nome='Cabo de teste', categoria='Elétrica')
        self.client.force_login(self.admin)

        response = self.client.get(reverse('materiais'))

        self.assertEqual(response.status_code, 200)
        nomes = {item['material'].nome for item in response.context['materiais']}
        self.assertIn('Cabo de teste', nomes)
        self.assertIn('Material base de aceitação', nomes)

    def test_tu05_material_filters_apply_search_and_category(self):
        Material.objects.create(nome='Cabo flexível', categoria='Elétrica')
        Material.objects.create(nome='Cabo de aço', categoria='Estrutural')
        self.client.force_login(self.admin)

        response = self.client.get(reverse('materiais'), {
            'busca': 'cabo',
            'categoria': 'Elétrica',
        })

        self.assertEqual(response.status_code, 200)
        nomes = [item['material'].nome for item in response.context['materiais']]
        self.assertEqual(nomes, ['Cabo flexível'])

    def test_tus01_user_registration_allows_login(self):
        dados_cadastro = {
            'nome': 'Pessoa Usuária',
            'email': 'pessoa@example.com',
            'senha': 'SenhaSegura123',
            'confirmar_senha': 'SenhaSegura123',
        }
        cadastro = self.client.post(reverse('cadastro'), dados_cadastro)

        self.assertRedirects(cadastro, reverse('login'))
        usuario = User.objects.get(username='pessoa@example.com')
        self.assertEqual(usuario.perfil_sigo.perfil, 'consulta')

        resposta_login = self.client.post(reverse('login'), {
            'username': dados_cadastro['email'],
            'password': dados_cadastro['senha'],
        }, follow=True)

        self.assertTrue(resposta_login.wsgi_request.user.is_authenticated)
        self.assertEqual(resposta_login.request['PATH_INFO'], reverse('home'))
        self.assertEqual(usuario.perfil_sigo.perfil, 'consulta')
        self.assertIsNone(usuario.perfil_sigo.setor_id)
        self.assertFalse(usuario.is_staff)
        self.assertFalse(usuario.is_superuser)

        obras = self.client.get(reverse('obras'))
        self.assertEqual(obras.status_code, 200)
        self.assertEqual(list(obras.context['obras']), [])
        self.assertContains(obras, 'Solicite ao administrador')

        usuario.perfil_sigo.setor = self.setor
        usuario.perfil_sigo.save(update_fields=['setor'])
        obras = self.client.get(reverse('obras'))
        self.assertEqual(list(obras.context['obras']), [self.obra])

    def test_tus02_authenticated_user_can_navigate_core_pages(self):
        self.client.force_login(self.admin)
        paginas = ('home', 'dashboard', 'obras', 'materiais', 'compras')

        for pagina in paginas:
            with self.subTest(pagina=pagina):
                response = self.client.get(reverse(pagina))
                self.assertEqual(response.status_code, 200)

    def test_tus03_dashboard_shows_clear_indicators_and_current_alerts(self):
        Material.objects.create(
            nome='Material abaixo do mínimo',
            categoria='Construção',
            quantidade_total='1.00',
            estoque_minimo='5.00',
        )
        self.client.force_login(self.admin)

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Orçamento total')
        self.assertContains(response, 'Obras ativas')
        self.assertContains(response, 'Andamento por Setor')
        self.assertContains(response, '1 material com estoque baixo')

    def test_tus04_materials_page_has_navigation_labels_and_table_structure(self):
        self.client.force_login(self.admin)

        response = self.client.get(reverse('materiais'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<nav>', html=False)
        self.assertContains(response, '<main class="estrutura-principal">', html=False)
        self.assertContains(response, 'Buscar material')
        self.assertContains(response, 'Categoria')
        self.assertContains(response, '<table>', html=False)
        self.assertContains(response, 'Quantidade')
        self.assertContains(response, 'Situação')

    def test_tus05_dashboard_chart_contains_work_budget_data(self):
        self.obra.orcamento = Decimal('23.50')
        self.obra.data_inicio = date(2026, 3, 5)
        self.obra.save(update_fields=['orcamento', 'data_inicio'])
        self.criar_compra_com_item(
            data_compra=date(2026, 3, 5),
            quantidade=Decimal('2.00'),
            valor_unitario=Decimal('11.75'),
        )
        self.client.force_login(self.admin)

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Evolução dos gastos')
        self.assertContains(response, 'dashboard-gastos-json')
        self.assertContains(response, 'grafico-gastos-apex')
        self.assertEqual(response.context['grafico_meses'][2]['gasto'], 23.5)


# Testa os limites de data dos formulários.
class DateValidationTests(TestCase):
    def test_date_forms_reject_dates_before_2025_and_invalid_dates(self):
        for form_class, field_name in (
            (ObraForm, 'data_inicio'),
            (CompraForm, 'data_compra'),
            (MovimentacaoMaterialForm, 'data'),
            (DespesaForm, 'data'),
        ):
            form = form_class(data={field_name: '2024-12-31'})
            self.assertFalse(form.is_valid(), form_class.__name__)
            self.assertIn(field_name, form.errors)

        report = RelatorioForm(data={'data_inicio': '2024-12-31'})
        self.assertFalse(report.is_valid())
        self.assertIn('data_inicio', report.errors)

        invalid = ObraForm(data={'data_inicio': '2025-02-30'})
        self.assertFalse(invalid.is_valid())
        self.assertIn('data_inicio', invalid.errors)

    def test_date_forms_accept_valid_dates_from_2025(self):
        report = RelatorioForm(data={
            'data_inicio': '2025-01-01',
            'data_fim': '2025-12-31',
        })
        self.assertTrue(report.is_valid(), report.errors)


# Testa a proteção da data de início da obra.
class EditObraStartDateTests(TestCase):
    def test_edit_ignores_submitted_start_date(self):
        user = User.objects.create_user(
            username='editor',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )
        setor = Setor.objects.create(nome='Setor da obra')
        obra = Obra.objects.create(
            nome='Obra com data fixa',
            setor=setor,
            unidade='Unidade A',
            responsavel='Responsável A',
            data_inicio='2026-01-15',
            data_fim='2026-12-31',
        )
        self.client.force_login(user)

        response = self.client.post(reverse('editar_obra', args=[obra.pk]), {
            'nome': obra.nome,
            'setor': setor.pk,
            'unidade': obra.unidade,
            'local_interno': '',
            'centro_custo': '',
            'orcamento': '0',
            'responsavel': obra.responsavel,
            'data_inicio': '2026-09-30',
            'data_fim': '2026-12-31',
            'progresso': '0',
            'ordem': '0',
            'status': 'planejada',
        })

        self.assertRedirects(response, reverse('obra_detalhe', args=[obra.pk]))
        obra.refresh_from_db()
        self.assertEqual(obra.data_inicio.isoformat(), '2026-01-15')


# Testa cadastro, estoque e permissões das movimentações.
class MovimentacoesMateriaisTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.usuario = User.objects.create_user(
            username='responsavelmovimentacao',
            password='senha123',
        )
        setor = Setor.objects.create(nome='Setor movimentação')
        self.obra = Obra.objects.create(
            nome='Obra movimentação',
            setor=setor,
            unidade='Unidade A',
            responsavel='Responsável A',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
        )
        perfil = PerfilUsuario.objects.create(
            usuario=self.usuario,
            perfil='responsavel',
            setor=setor,
        )
        perfil.obras_autorizadas.add(self.obra)
        self.material = Material.objects.create(
            nome='Cimento movimentação',
            categoria='Construção',
            unidade='saco',
            quantidade_total='10.00',
        )
        self.url = reverse('nova_movimentacao_material')

    def payload(self, *, tipo='utilizacao', quantidade='3.00', request_id=None):
        return {
            'material': str(self.material.pk),
            'obra': str(self.obra.pk),
            'tipo': tipo,
            'quantidade': quantidade,
            'data': timezone.localdate().isoformat(),
            'observacao': 'Registro de teste',
            'request_id': str(request_id or uuid.uuid4()),
        }

    def test_registers_utilization_and_attributes_it_to_authenticated_user(self):
        self.client.force_login(self.usuario)

        response = self.client.post(self.url, self.payload(quantidade='3.25'))

        self.assertRedirects(response, reverse('movimentacoes_materiais'))
        movimentacao = MovimentacaoMaterial.objects.get()
        self.assertEqual(movimentacao.tipo, 'utilizacao')
        self.assertEqual(movimentacao.quantidade, Decimal('3.25'))
        self.assertEqual(movimentacao.criado_por, self.usuario)
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantidade_total, Decimal('10.00'))
        self.assertEqual(obter_estoque_material(self.material), Decimal('6.75'))

    def test_registers_loss_as_a_single_stock_deduction(self):
        self.client.force_login(self.usuario)

        response = self.client.post(
            self.url,
            self.payload(tipo='perda', quantidade='2.00'),
        )

        self.assertRedirects(response, reverse('movimentacoes_materiais'))
        self.assertEqual(MovimentacaoMaterial.objects.get().tipo, 'perda')
        self.assertEqual(obter_estoque_material(self.material), Decimal('8.00'))
        self.material.refresh_from_db()
        self.assertEqual(self.material.quantidade_total, Decimal('10.00'))

    def test_stock_check_includes_purchase_and_previous_movement_once(self):
        self.material.quantidade_total = Decimal('400.00')
        self.material.save(update_fields=['quantidade_total'])
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor movimentação',
            cnpj='33.333.333/0001-33',
            categoria='Materiais',
            endereco='Rua Teste, 3',
        )
        compra = Compra.objects.create(
            obra=self.obra,
            fornecedor=fornecedor,
            data_compra='2026-06-01',
        )
        ItemCompra.objects.create(
            compra=compra,
            material=self.material,
            quantidade='6.00',
            valor_unitario='2.00',
        )
        MovimentacaoMaterial.objects.create(
            material=self.material,
            obra=self.obra,
            tipo='utilizacao',
            quantidade='2.00',
            data='2026-06-02',
        )
        self.client.force_login(self.usuario)

        response = self.client.post(
            self.url,
            self.payload(quantidade='3.00'),
        )

        self.assertRedirects(response, reverse('movimentacoes_materiais'))
        self.assertEqual(obter_estoque_material(self.material), Decimal('401.00'))

    def test_rejects_zero_negative_and_over_stock_quantities(self):
        self.client.force_login(self.usuario)

        for quantidade in ('0', '-1', '10.01'):
            with self.subTest(quantidade=quantidade):
                response = self.client.post(
                    self.url,
                    self.payload(quantidade=quantidade),
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn('quantidade', response.context['form'].errors)

        self.assertFalse(MovimentacaoMaterial.objects.exists())
        self.assertEqual(obter_estoque_material(self.material), Decimal('10.00'))

    def test_repeated_request_token_does_not_create_duplicate_movements(self):
        self.client.force_login(self.usuario)
        request_id = uuid.uuid4()
        payload = self.payload(request_id=request_id)

        first_response = self.client.post(self.url, payload)
        repeated_response = self.client.post(self.url, payload)

        self.assertRedirects(first_response, reverse('movimentacoes_materiais'))
        self.assertRedirects(repeated_response, reverse('movimentacoes_materiais'))
        self.assertEqual(MovimentacaoMaterial.objects.count(), 1)
        self.assertEqual(obter_estoque_material(self.material), Decimal('7.00'))

    def test_form_uses_current_local_date_and_material_page_shows_action(self):
        self.client.force_login(self.usuario)

        form_response = self.client.get(self.url)
        material_response = self.client.get(reverse('materiais'))

        self.assertEqual(form_response.context['form']['data'].value(), timezone.localdate())
        self.assertContains(material_response, reverse('nova_movimentacao_material'))
        self.assertContains(material_response, 'Registrar movimentação')
        self.assertContains(material_response, reverse('movimentacoes_materiais'))

    def test_consultation_profile_cannot_register_movements(self):
        consulta = User.objects.create_user(username='consulta_movimentacao', password='senha123')
        PerfilUsuario.objects.create(usuario=consulta, perfil='consulta')
        self.client.force_login(consulta)

        response = self.client.post(self.url, self.payload())

        self.assertEqual(response.status_code, 403)
        self.assertFalse(MovimentacaoMaterial.objects.exists())

    def test_list_filters_and_paginates_movements(self):
        self.client.force_login(self.usuario)
        for indice in range(21):
            MovimentacaoMaterial.objects.create(
                material=self.material,
                obra=self.obra,
                tipo='perda' if indice == 0 else 'utilizacao',
                quantidade='0.01',
                data='2026-06-01',
                observacao=f'Registro {indice}',
                criado_por=self.usuario,
            )

        response = self.client.get(reverse('movimentacoes_materiais'), {
            'tipo': 'perda',
            'busca': 'Cimento',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['indicadores']['total'], 1)
        self.assertEqual(response.context['pagina'].paginator.count, 1)
        self.assertContains(response, 'Perda')

    @skipUnlessDBFeature('has_select_for_update')
    def test_simultaneous_withdrawals_cannot_exceed_available_stock(self):
        self.material.quantidade_total = Decimal('5.00')
        self.material.save(update_fields=['quantidade_total'])
        payloads = [
            self.payload(quantidade='4.00'),
            self.payload(quantidade='4.00'),
        ]

        def submit(payload):
            connections.close_all()
            client = self.client_class()
            client.force_login(self.usuario)
            response = client.post(self.url, payload)
            connections.close_all()
            return response.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = list(executor.map(submit, payloads))

        self.assertCountEqual(statuses, [200, 302])
        self.assertEqual(MovimentacaoMaterial.objects.count(), 1)
        self.assertEqual(obter_estoque_material(self.material), Decimal('1.00'))


class NovaDespesaAdminTests(TestCase):
    def test_new_expense_page_loads_successfully(self):
        user = User.objects.create_user(
            username='despesaadmin',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(user)

        response = self.client.get(reverse('nova_despesa'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Nova despesa')


# Testa os filtros do relatório PDF.
class RelatorioPdfTests(TestCase):
    @staticmethod
    def extrair_texto_pdf(pdf_bytes):
        textos = []
        for bloco in re.findall(rb'stream\r?\n(.*?)endstream', pdf_bytes, re.S):
            try:
                dados = base64.a85decode(bloco.strip(), adobe=True)
                texto = zlib.decompress(dados).decode('latin-1', errors='replace')
                textos.append(texto)
            except Exception:
                continue

        texto = '\n'.join(textos)
        texto = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), texto)
        return texto

    def test_selected_obra_uses_its_dates_and_includes_purchase_values(self):
        user = User.objects.create_user(
            username='relatorio',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )
        setor = Setor.objects.create(nome='Setor do relatório')
        obra = Obra.objects.create(
            nome='Obra do relatório',
            setor=setor,
            unidade='Unidade A',
            responsavel='Responsável A',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
            orcamento='1000.00',
        )
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor do relatório',
            cnpj='66.666.666/0001-66',
            categoria='Materiais',
            endereco='Rua Teste, 1',
        )
        material = Material.objects.create(nome='Material do relatório', categoria='Geral')
        compra = Compra.objects.create(
            obra=obra,
            fornecedor=fornecedor,
            data_compra='2026-06-01',
        )
        ItemCompra.objects.create(
            compra=compra,
            material=material,
            quantidade='1.00',
            valor_unitario='100.00',
        )
        Despesa.objects.create(
            obra=obra,
            data='2026-05-01',
            categoria='Manutenção',
            valor='50.00',
        )
        Despesa.objects.create(
            obra=obra,
            data='2027-01-01',
            categoria='Fora do período',
            valor='999.00',
        )
        MovimentacaoMaterial.objects.create(
            material=material,
            obra=obra,
            tipo='utilizacao',
            quantidade='2.00',
            data='2026-06-10',
            observacao='Uso da obra',
        )
        outra_obra = Obra.objects.create(
            nome='Outra obra',
            setor=setor,
            unidade='Unidade B',
            responsavel='Responsável B',
            data_inicio='2026-02-01',
            data_fim='2026-11-30',
            orcamento='2000.00',
        )
        Compra.objects.create(
            obra=outra_obra,
            fornecedor=fornecedor,
            data_compra='2026-07-01',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('gerar_relatorio_pdf'), {
            'obra': obra.pk,
            'resumo_financeiro': 'on',
            'materias_saldo': 'on',
        })

        texto_pdf = self.extrair_texto_pdf(response.content)

        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn('R$ 850,00', texto_pdf)
        self.assertNotIn('R$ 999,00', texto_pdf)
        self.assertNotIn('Outra obra', texto_pdf)
        self.assertIn('Relatorio de gestao', texto_pdf)
        self.assertIn('Utilizacoes e perdas registradas', texto_pdf)


# Testa a formatação dos valores do dashboard.
class DashboardBudgetFormattingTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='admindashboardbudget',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )
        setor = Setor.objects.create(nome='Setor do orçamento', ativo=True)
        Obra.objects.create(
            nome='Obra do orçamento',
            setor=setor,
            unidade='Unidade A',
            responsavel='Responsável A',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
            orcamento='1500000.00',
        )

    def test_dashboard_uses_million_label_without_percentages(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '1,5')
        self.assertContains(response, 'milhão')
        self.assertNotContains(response, '+4%')
        self.assertNotContains(response, '41%')
        self.assertNotContains(response, '59%')

    def test_dashboard_uses_plural_million_label_for_large_values(self):
        Obra.objects.update(orcamento='2500000.00')
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('dashboard'))

        self.assertContains(response, '2,5')
        self.assertContains(response, 'milhões')

    def test_saving_same_budget_repeatedly_does_not_append_zeroes(self):
        self.client.force_login(self.admin_user)

        for _ in range(2):
            response = self.client.post(reverse('dashboard'), {
                'orcamento_total': '1000000.00',
            })
            self.assertRedirects(response, reverse('dashboard'))

        configuracao = ConfiguracaoFinanceira.objects.get()
        self.assertEqual(str(configuracao.orcamento_total), '1000000.00')


# Testa o acesso ao menu de usuários.
class UserNavigationAccessTests(TestCase):
    def setUp(self):
        self.normal_user = User.objects.create_user(
            username='normaluser',
            password='senha123',
            is_staff=False,
            is_superuser=False,
        )

        self.admin_user = User.objects.create_user(
            username='adminuser',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )

    def test_non_admin_user_does_not_see_users_menu_item(self):
        self.client.force_login(self.normal_user)
        response = self.client.get(reverse('home'))

        self.assertNotContains(response, 'href="/usuarios/"')
        self.assertNotContains(response, '>Usuários<')

    def test_admin_user_sees_users_menu_item(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('home'))

        self.assertContains(response, 'href="/usuarios/"')
        self.assertContains(response, '>Usuários<')

    def test_staff_user_without_admin_profile_does_not_see_users_menu_item(self):
        staff_user = User.objects.create_user(
            username='staffwithoutadminprofile',
            password='senha123',
            is_staff=True,
        )
        PerfilUsuario.objects.create(usuario=staff_user, perfil='consulta')

        self.client.force_login(staff_user)
        response = self.client.get(reverse('home'))

        self.assertNotContains(response, 'href="/usuarios/"')
        self.assertNotContains(response, '>Usuários<')


class DedicatedUserEditPageTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='admineditpage',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )
        self.target_user = User.objects.create_user(
            username='usuarioeditado',
            password='senha123',
            first_name='Usuário',
            last_name='Teste',
        )
        self.client.force_login(self.admin_user)

    def test_users_list_links_to_dedicated_edit_page(self):
        response = self.client.get(reverse('usuarios'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            reverse('editar_usuario', args=[self.target_user.pk]),
        )
        self.assertNotContains(response, f'id="edit-{self.target_user.pk}"')

    def test_dedicated_edit_page_uses_main_layout_and_displays_user_form(self):
        response = self.client.get(
            reverse('editar_usuario', args=[self.target_user.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Editar usuário')
        self.assertContains(response, 'estrutura-aplicacao')
        self.assertContains(response, 'SALVAR ALTERAÇÕES')
        self.assertContains(response, 'usuarioeditado')

    def test_user_can_be_deleted(self):
        response = self.client.post(
            reverse('excluir_usuario', args=[self.target_user.pk])
        )

        self.assertRedirects(response, reverse('usuarios'))
        self.assertFalse(User.objects.filter(pk=self.target_user.pk).exists())


class DedicatedNewUserPageTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='adminnewpage',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )
        self.setor = Setor.objects.create(nome='Setor autorizado')
        self.obra = Obra.objects.create(
            nome='Obra autorizada',
            setor=self.setor,
            unidade='Unidade A',
            responsavel='Responsável A',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
        )
        self.client.force_login(self.admin_user)

    def test_users_list_links_to_dedicated_new_user_page(self):
        response = self.client.get(reverse('usuarios'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse('novo_usuario'))
        self.assertNotContains(response, 'novo-usuario-modal')

    def test_dedicated_new_user_page_uses_edit_user_layout_and_form_fields(self):
        response = self.client.get(reverse('novo_usuario'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Novo usuário')
        self.assertContains(response, 'estrutura-aplicacao')
        self.assertContains(response, 'formulario-editar-usuario')
        self.assertContains(response, 'id="id_obras_autorizadas"')
        self.assertContains(response, 'name="obras_autorizadas"')
        self.assertContains(response, 'type="checkbox"')
        self.assertIsInstance(
            response.context['form'].fields['obras_autorizadas'].widget,
            forms.CheckboxSelectMultiple,
        )
        self.assertContains(response, 'CRIAR USUÁRIO')
        self.assertEqual(response.context['form']['perfil'].value(), 'consulta')

    def test_dedicated_edit_user_page_renders_authorized_works_as_checkboxes(self):
        perfil = PerfilUsuario.objects.create(
            usuario=self.admin_user,
            perfil='responsavel',
            setor=self.setor,
        )
        perfil.obras_autorizadas.add(self.obra)
        response = self.client.get(
            reverse('editar_usuario', args=[self.admin_user.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'type="checkbox"')
        self.assertContains(response, 'checked')
        self.assertIsInstance(
            response.context['form'].fields['obras_autorizadas'].widget,
            forms.CheckboxSelectMultiple,
        )

    def test_edit_post_saves_selected_authorized_works(self):
        usuario = User.objects.create_user(
            username='responsavelparaeditar',
            password='senha123',
            first_name='Responsável',
            last_name='Teste',
            email='responsavel.editar@example.com',
        )
        PerfilUsuario.objects.create(
            usuario=usuario,
            perfil='responsavel',
            setor=self.setor,
        )

        response = self.client.post(
            reverse('editar_usuario', args=[usuario.pk]),
            {
                'username': usuario.username,
                'nome': usuario.first_name,
                'sobrenome': usuario.last_name,
                'email': usuario.email,
                'telefone': '',
                'perfil': 'responsavel',
                'setor': self.setor.pk,
                'obras_autorizadas': [self.obra.pk],
                'senha': '',
                'ativo': 'on',
            },
        )

        self.assertRedirects(response, reverse('usuarios'))
        self.assertQuerySetEqual(
            usuario.perfil_sigo.obras_autorizadas.all(),
            [self.obra],
        )

    def test_new_responsible_user_saves_selected_authorized_works(self):
        obra_b = Obra.objects.create(
            nome='Obra autorizada B',
            setor=self.setor,
            unidade='Unidade B',
            responsavel='Responsável B',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
        )

        response = self.client.post(
            reverse('novo_usuario'),
            {
                'username': 'responsavelnovocadastro',
                'nome': 'Responsável',
                'sobrenome': 'Novo',
                'email': 'responsavel.novo@example.com',
                'telefone': '',
                'perfil': 'responsavel',
                'setor': self.setor.pk,
                'obras_autorizadas': [self.obra.pk, obra_b.pk],
                'senha': 'SenhaForte123!',
                'ativo': 'on',
            },
        )

        self.assertRedirects(response, reverse('usuarios'))
        perfil = User.objects.get(
            username='responsavelnovocadastro'
        ).perfil_sigo
        self.assertSetEqual(
            set(perfil.obras_autorizadas.values_list('pk', flat=True)),
            {self.obra.pk, obra_b.pk},
        )

    def test_responsible_user_cannot_be_assigned_a_work_from_another_sector(self):
        outro_setor = Setor.objects.create(nome='Outro setor')
        obra_nao_autorizada = Obra.objects.create(
            nome='Obra de outro setor',
            setor=outro_setor,
            unidade='Unidade externa',
            responsavel='Responsável externo',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
        )
        form = UsuarioForm(
            data={
                'username': 'responsaveloutrosetor',
                'nome': 'Responsável',
                'sobrenome': 'Setor',
                'email': 'responsavel.setor@example.com',
                'telefone': '',
                'perfil': 'responsavel',
                'setor': self.setor.pk,
                'obras_autorizadas': [obra_nao_autorizada.pk],
                'senha': 'SenhaForte123!',
                'ativo': 'on',
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn('obras_autorizadas', form.errors)

    def test_dedicated_new_user_page_creates_user_and_profile(self):
        response = self.client.post(
            reverse('novo_usuario'),
            {
                'username': 'novousuario',
                'nome': 'Novo',
                'sobrenome': 'Usuário',
                'email': 'novo@example.com',
                'telefone': '11999990000',
                'perfil': 'administrador',
                'senha': 'SenhaForte123!',
                'ativo': 'on',
            },
        )

        self.assertRedirects(response, reverse('usuarios'))
        created_user = User.objects.get(username='novousuario')
        self.assertTrue(created_user.check_password('SenhaForte123!'))
        self.assertTrue(created_user.is_active)
        self.assertEqual(created_user.perfil_sigo.perfil, 'administrador')


class ProfileAndSectorPermissionsTests(TestCase):
    def setUp(self):
        self.setor_a = Setor.objects.create(nome='Setor A')
        self.setor_b = Setor.objects.create(nome='Setor B')
        self.obra_a = Obra.objects.create(
            nome='Obra A',
            setor=self.setor_a,
            unidade='Unidade A',
            responsavel='Pessoa A',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
        )
        self.obra_b = Obra.objects.create(
            nome='Obra B',
            setor=self.setor_b,
            unidade='Unidade B',
            responsavel='Pessoa B',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
        )
        self.admin = User.objects.create_superuser(
            username='perfil_admin',
            password='senha123',
            email='admin@example.com',
        )
        self.financeiro = User.objects.create_user(
            username='perfil_financeiro',
            password='senha123',
            is_staff=True,
        )
        PerfilUsuario.objects.create(usuario=self.financeiro, perfil='financeiro')
        self.gestor = User.objects.create_user(
            username='perfil_gestor',
            password='senha123',
        )
        PerfilUsuario.objects.create(
            usuario=self.gestor,
            perfil='gestor',
            setor=self.setor_a,
        )
        self.responsavel = User.objects.create_user(
            username='perfil_responsavel',
            password='senha123',
        )
        perfil_responsavel = PerfilUsuario.objects.create(
            usuario=self.responsavel,
            perfil='responsavel',
            setor=self.setor_a,
        )
        perfil_responsavel.obras_autorizadas.add(self.obra_a)
        self.consulta = User.objects.create_user(
            username='perfil_consulta',
            password='senha123',
        )
        PerfilUsuario.objects.create(
            usuario=self.consulta,
            perfil='consulta',
            setor=self.setor_a,
        )

    def _login(self, user):
        self.client.force_login(user)

    def test_only_admin_and_finance_can_view_financial_surfaces(self):
        for user in (self.admin, self.financeiro):
            with self.subTest(profile=user.username):
                self._login(user)
                for route in ('dashboard', 'compras', 'financeiro', 'relatorios'):
                    response = self.client.get(reverse(route))
                    self.assertEqual(response.status_code, 200, route)

        for user in (self.gestor, self.responsavel, self.consulta):
            with self.subTest(profile=user.username):
                self._login(user)
                for route in ('dashboard', 'compras', 'financeiro', 'relatorios'):
                    response = self.client.get(reverse(route))
                    self.assertEqual(response.status_code, 403, route)

    def test_work_queries_are_scoped_by_sector_or_explicit_assignment(self):
        for user in (self.gestor, self.responsavel):
            with self.subTest(profile=user.username):
                self._login(user)
                response = self.client.get(reverse('obras'))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    set(response.context['obras'].values_list('pk', flat=True)),
                    {self.obra_a.pk},
                )

        self._login(self.consulta)
        response = self.client.get(reverse('obras'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.context['obras'].values_list('pk', flat=True)),
            {self.obra_a.pk, self.obra_b.pk},
        )
        self.assertNotContains(response, reverse('obra_detalhe', args=[self.obra_a.pk]))
        response = self.client.get(reverse('buscar'), {'q': self.obra_a.nome})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context['resultados'][0]['url'],
            reverse('obras'),
        )
        self.assertEqual(
            self.client.get(reverse('obra_detalhe', args=[self.obra_a.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(reverse('editar_obra', args=[self.obra_a.pk])).status_code,
            403,
        )

        self._login(self.responsavel)
        self.assertEqual(
            self.client.get(reverse('obra_detalhe', args=[self.obra_a.pk])).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse('obra_detalhe', args=[self.obra_b.pk])).status_code,
            404,
        )

        perfil = self.responsavel.perfil_sigo
        perfil.obras_autorizadas.clear()
        self.assertEqual(
            self.client.get(reverse('movimentacoes_materiais')).status_code,
            200,
        )

    def test_consulta_without_sector_can_list_all_works(self):
        self.consulta.perfil_sigo.setor = None
        self.consulta.perfil_sigo.save(update_fields=['setor'])
        self._login(self.consulta)

        response = self.client.get(reverse('obras'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.context['obras'].values_list('pk', flat=True)),
            {self.obra_a.pk, self.obra_b.pk},
        )
        self.assertFalse(response.context['acesso_obras_pendente'])

    def test_work_creation_is_admin_or_sector_manager_only(self):
        for user in (self.admin, self.gestor):
            self._login(user)
            self.assertEqual(self.client.get(reverse('nova_obra')).status_code, 200)

        for user in (self.financeiro, self.responsavel, self.consulta):
            self._login(user)
            self.assertEqual(self.client.get(reverse('nova_obra')).status_code, 403)

    def test_only_authorized_operational_profiles_can_register_movements(self):
        for user in (self.admin, self.gestor, self.responsavel):
            self._login(user)
            self.assertEqual(
                self.client.get(reverse('nova_movimentacao_material')).status_code,
                200,
            )

        for user in (self.financeiro, self.consulta):
            self._login(user)
            self.assertEqual(
                self.client.post(reverse('nova_movimentacao_material'), {}).status_code,
                403,
            )

    def test_material_posts_and_logout_get_are_rejected(self):
        self._login(self.consulta)
        self.assertEqual(
            self.client.post(reverse('materiais'), {}).status_code,
            403,
        )
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        self.assertEqual(self.client.post(reverse('logout')).status_code, 302)

    def test_finance_staff_cannot_use_django_admin_site(self):
        self._login(self.financeiro)
        self.assertEqual(self.client.get('/admin/').status_code, 403)


# Testa busca e edição de materiais.
class MaterialsSearchRegressionTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='adminmaterials',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )

    def test_materials_page_does_not_render_none_when_search_is_empty(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('materiais'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Buscar material')
        self.assertNotContains(response, 'value="None"')


# Testa a edição de materiais.
class MaterialEditTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='adminmaterialedit',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )
        self.material = Material.objects.create(
            nome='Cimento',
            categoria='Construção',
            unidade='saco',
            valor=49.90,
            quantidade_total=8000,
            estoque_minimo=10,
        )

    def test_materials_page_uses_edit_action_and_updates_material(self):
        self.client.force_login(self.admin_user)

        response = self.client.get(reverse('materiais'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Editar')
        self.assertContains(response, reverse('editar_material', args=[self.material.pk]))

        edit_response = self.client.get(reverse('editar_material', args=[self.material.pk]))
        self.assertEqual(edit_response.status_code, 200)
        self.assertContains(edit_response, 'Estoque mínimo')
        self.assertEqual(edit_response.context['form']['quantidade_total'].value(), '')

        payload = {
            'nome': 'Cimento Portland',
            'categoria': 'Construção Civil',
            'unidade': 'saco',
            'valor': '59.90',
            'quantidade_total': '4000',
            'estoque_minimo': '15',
        }
        response = self.client.post(reverse('editar_material', args=[self.material.pk]), payload)

        self.assertEqual(response.status_code, 302)
        self.material.refresh_from_db()
        self.assertEqual(self.material.nome, 'Cimento Portland')
        self.assertEqual(self.material.categoria, 'Construção Civil')
        self.assertEqual(float(self.material.valor), 59.9)
        self.assertEqual(str(self.material.quantidade_total), '12000.00')
        self.assertEqual(str(self.material.estoque_minimo), '15.00')

    def test_item_compra_allows_quantity_to_be_edited_above_0_01(self):
        setor = Setor.objects.create(nome='Obras')
        obra = Obra.objects.create(
            nome='Obra teste',
            setor=setor,
            unidade='Unidade A',
            responsavel='Responsável A',
            data_inicio='2026-01-01',
            data_fim='2026-12-31',
        )
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor teste',
            cnpj='11.111.111/0001-11',
            categoria='Materiais',
            endereco='Rua Teste, 123',
        )
        compra = Compra.objects.create(
            obra=obra,
            fornecedor=fornecedor,
            data_compra='2026-02-01',
        )
        material = Material.objects.create(
            nome='Tijolo',
            categoria='Construção',
            unidade='unidade',
            valor=3.50,
            quantidade_total='100.00',
            estoque_minimo='10.00',
        )

        item = ItemCompra(
            compra=compra,
            material=material,
            quantidade='15.50',
            valor_unitario='3.50',
        )

        item.full_clean()
        item.save()

        self.assertEqual(str(item.quantidade), '15.50')


# Testa a página e os formulários de fornecedores.
class FornecedorPageTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='adminfornecedor',
            password='senha123',
            is_staff=True,
            is_superuser=True,
        )

        self.fornecedor = Fornecedor.objects.create(
            nome='Depósito Central',
            cnpj='12.345.678/0001-99',
            telefone='(11) 3333-2200',
            categoria='Materiais básicos',
            endereco='Rua Industrial, 300',
            cidade='São Paulo',
            ativo=True,
            ultima_compra='2026-08-16',
        )

    def test_fornecedores_page_has_expected_summary_context(self):
        self.client.force_login(self.admin_user)
        response = self.client.get(reverse('fornecedores'), {'q': '', 'categoria': ''})

        self.assertEqual(response.status_code, 200)
        self.assertIn('ativos', response.context)
        self.assertIn('categorias', response.context)
        self.assertIn('total_compras_agosto', response.context)
        self.assertContains(response, 'Depósito Central')
        self.assertContains(response, 'Buscar')

    def test_categoria_fornecedor_requires_between_4_and_25_characters(self):
        invalid_short = FornecedorForm(data={
            'nome': 'Fornecedor A',
            'cnpj': '11.111.111/0001-10',
            'telefone': '(11) 3333-4444',
            'categoria': 'abc',
            'endereco': 'Rua Teste, 123',
            'cidade': 'São Paulo',
            'prazo_medio_entrega': 7,
            'ativo': True,
        })
        self.assertFalse(invalid_short.is_valid())
        self.assertIn('categoria', invalid_short.errors)

        invalid_long = FornecedorForm(data={
            'nome': 'Fornecedor B',
            'cnpj': '22.222.222/0001-22',
            'telefone': '(11) 5555-6666',
            'categoria': '12345678901234567890123456',
            'endereco': 'Rua Teste, 456',
            'cidade': 'Rio de Janeiro',
            'prazo_medio_entrega': 10,
            'ativo': True,
        })
        self.assertFalse(invalid_long.is_valid())
        self.assertIn('categoria', invalid_long.errors)

        valid = FornecedorForm(data={
            'nome': 'Fornecedor C',
            'cnpj': '33.333.333/0001-33',
            'telefone': '(11) 7777-8888',
            'categoria': 'Mobiliario',
            'endereco': 'Rua Teste, 789',
            'cidade': 'Belo Horizonte',
            'prazo_medio_entrega': 15,
            'ativo': True,
        })
        self.assertTrue(valid.is_valid(), valid.errors)

    def test_fornecedor_form_renders_category_as_select(self):
        Fornecedor.objects.create(
            nome='Fornecedor A',
            cnpj='44.444.444/0001-44',
            telefone='(11) 2222-3333',
            categoria='Mobiliario',
            endereco='Rua Original, 100',
            cidade='Campinas',
            ativo=True,
        )
        Fornecedor.objects.create(
            nome='Fornecedor B',
            cnpj='55.555.555/0001-55',
            telefone='(11) 3333-4444',
            categoria='Estrutural',
            endereco='Rua Nova, 200',
            cidade='São Paulo',
            ativo=True,
        )

        form = FornecedorForm()
        self.assertIsInstance(form.fields['categoria'].widget, forms.Select)
        self.assertIn('Mobiliario', [choice[0] for choice in form.fields['categoria'].choices])
        self.assertIn('Estrutural', [choice[0] for choice in form.fields['categoria'].choices])

    def test_fornecedor_edit_route_updates_data(self):
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor Original',
            cnpj='44.444.444/0001-44',
            telefone='(11) 2222-3333',
            categoria='Mobiliario',
            endereco='Rua Original, 100',
            cidade='Campinas',
            ativo=True,
        )

        self.client.force_login(self.admin_user)
        response = self.client.post(
            reverse('editar_fornecedor', args=[fornecedor.pk]),
            {
                'nome': 'Fornecedor Atualizado',
                'cnpj': '44.444.444/0001-44',
                'telefone': '(11) 9999-8888',
                'categoria': 'Materiais',
                'endereco': 'Rua Nova, 200',
                'cidade': 'São Paulo',
                'prazo_medio_entrega': 9,
                'ativo': 'on',
            },
        )

        fornecedor.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(fornecedor.nome, 'Fornecedor Atualizado')
        self.assertEqual(fornecedor.categoria, 'Materiais')
        self.assertEqual(fornecedor.cidade, 'São Paulo')

    def test_fornecedor_can_be_deleted_from_edit_route(self):
        fornecedor = Fornecedor.objects.create(
            nome='Fornecedor para Excluir',
            cnpj='66.666.666/0001-66',
            categoria='Materiais',
            endereco='Rua Teste, 1',
        )

        self.client.force_login(self.admin_user)
        response = self.client.post(reverse('excluir_fornecedor', args=[fornecedor.pk]))

        self.assertRedirects(response, reverse('fornecedores'))
        self.assertFalse(Fornecedor.objects.filter(pk=fornecedor.pk).exists())

    def test_fornecedor_form_restricts_prazo_and_accepts_masked_values(self):
        invalid = FornecedorForm(data={
            'nome': 'Fornecedor D',
            'cnpj': '12.345.678/0001-99',
            'telefone': '(11) 98888-7777',
            'categoria': 'Materiais',
            'endereco': 'Rua Teste, 99',
            'cidade': 'São Paulo',
            'prazo_medio_entrega': -5,
            'ativo': True,
        })
        self.assertFalse(invalid.is_valid())
        self.assertIn('prazo_medio_entrega', invalid.errors)

        invalid_max = FornecedorForm(data={
            'nome': 'Fornecedor E',
            'cnpj': '32.154.987/0001-44',
            'telefone': '(21) 97777-6666',
            'categoria': 'Canalizacao',
            'endereco': 'Rua Teste, 100',
            'cidade': 'Rio',
            'prazo_medio_entrega': 95,
            'ativo': True,
        })
        self.assertFalse(invalid_max.is_valid())
        self.assertIn('prazo_medio_entrega', invalid_max.errors)

        valid = FornecedorForm(data={
            'nome': 'Fornecedor F',
            'cnpj': '98.765.432/0001-10',
            'telefone': '(31) 99999-1234',
            'categoria': 'Revestimento',
            'endereco': 'Rua Teste, 101',
            'cidade': 'Belo Horizonte',
            'prazo_medio_entrega': 30,
            'ativo': True,
        })
        self.assertTrue(valid.is_valid(), valid.errors)
