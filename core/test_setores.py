from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Setor


class SetorCrudTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_setores',
            email='admin_setores@example.com',
            password='senha123',
        )
        self.client.force_login(self.admin)

    def test_admin_cria_edita_e_exclui_setor_sem_vinculos(self):
        response = self.client.post(
            reverse('novo_setor'),
            {'nome': 'Setor novo', 'ativo': 'on'},
        )
        self.assertEqual(response.status_code, 302)
        setor = Setor.objects.get(nome='Setor novo')

        response = self.client.post(
            reverse('editar_setor', args=[setor.pk]),
            {'nome': 'Setor alterado', 'ativo': 'on'},
        )
        self.assertEqual(response.status_code, 302)
        setor.refresh_from_db()
        self.assertEqual(setor.nome, 'Setor alterado')

        response = self.client.post(
            reverse('excluir_setor', args=[setor.pk]),
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Setor.objects.filter(pk=setor.pk).exists())

    def test_setor_nao_pode_ser_excluido_com_obra_vinculada(self):
        from datetime import date
        from .models import Obra

        setor = Setor.objects.create(nome='Setor protegido')
        Obra.objects.create(
            nome='Obra protegida',
            setor=setor,
            unidade='Unidade',
            responsavel='Responsável',
            data_inicio=date(2026, 1, 1),
            data_fim=date(2026, 12, 31),
            status='planejada',
            progresso=0,
            orcamento=0,
        )

        response = self.client.post(
            reverse('excluir_setor', args=[setor.pk]),
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Setor.objects.filter(pk=setor.pk).exists())

    def test_usuario_pode_ser_salvo_sem_setor(self):
        response = self.client.post(
            reverse('novo_usuario'),
            {
                'username': 'sem_setor',
                'nome': 'Usuário',
                'sobrenome': 'Sem Setor',
                'email': 'sem_setor@example.com',
                'telefone': '',
                'perfil': 'consulta',
                'setor': '',
                'obras_autorizadas': [],
                'senha': 'senha123',
                'ativo': 'on',
            },
        )
        self.assertEqual(response.status_code, 302)

        from .models import PerfilUsuario

        perfil = PerfilUsuario.objects.get(usuario__username='sem_setor')
        self.assertIsNone(perfil.setor)
