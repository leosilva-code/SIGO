from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.decorators.csrf import ensure_csrf_cookie
from . import views

# Mantém o cookie CSRF disponível na tela de login.
login_view = ensure_csrf_cookie(
    auth_views.LoginView.as_view(template_name='auth/login.html')
)

urlpatterns = [
    path('media/<path:caminho>', views.acessar_documento, name='acessar_documento'),
    path('assistente/perguntar/', views.assistente_chat, name='assistente_chat'),
    path('login/', login_view, name='login'),
    path('cadastro/', views.cadastro, name='cadastro'),
    path('', views.home, name='home'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('buscar/', views.buscar, name='buscar'),

    path('obras/', views.obras, name='obras'),
    path('obra/nova/', views.nova_obra, name='nova_obra'),
    path('obra/<int:pk>/', views.obra_detalhes, name='obra_detalhe'),
    path('obra/<int:pk>/comprovante/adicionar/', views.adicionar_comprovante, name='adicionar_comprovante'),
    path('obra/<int:pk>/comprovante/<int:comprovante_id>/remover/', views.remover_comprovante, name='remover_comprovante'),
    path('obra/<int:pk>/editar/', views.editar_obra, name='editar_obra'),
    path('obra/<int:pk>/excluir/', views.excluir_obra, name='excluir_obra'),

    path('setores/', views.setores, name='setores'),
    path('setor/novo/', views.novo_setor, name='novo_setor'),
    path('setor/<int:pk>/editar/', views.editar_setor, name='editar_setor'),
    path('setor/<int:pk>/excluir/', views.excluir_setor, name='excluir_setor'),

    path('fornecedores/', views.fornecedores, name='fornecedores'),
    path('fornecedor/novo/', views.novo_fornecedor, name='novo_fornecedor'),
    path('fornecedor/<int:pk>/editar/', views.editar_fornecedor, name='editar_fornecedor'),
    path('fornecedor/<int:pk>/excluir/', views.excluir_fornecedor, name='excluir_fornecedor'),

    path('materiais/', views.materiais, name='materiais'),
    path('material/<int:material_id>/editar/', views.editar_material, name='editar_material'),
    path('material/<int:material_id>/excluir/', views.excluir_material, name='excluir_material'),
    path('material/<int:material_id>/movimentar/', views.movimentar_material, name='movimentar_material'),
    path('movimentacoes/', views.movimentacoes_materiais, name='movimentacoes_materiais'),
    path('movimentacoes/nova/', views.nova_movimentacao_material, name='nova_movimentacao_material'),

    path('compras/', views.compras, name='compras'),
    path('compra/nova/', views.nova_compra, name='nova_compra'),

    path('financeiro/', views.financeiro, name='financeiro'),
    path('despesa/nova/', views.nova_despesa, name='nova_despesa'),

    path('relatorios/', views.relatorios, name='relatorios'),
    path('relatorio/pdf/', views.gerar_relatorio_pdf, name='gerar_relatorio_pdf'),

    path('usuarios/', views.usuarios, name='usuarios'),
    path('usuario/novo/', views.novo_usuario, name='novo_usuario'),
    path('usuario/<int:user_id>/editar/', views.editar_usuario, name='editar_usuario'),
    path('usuario/<int:user_id>/excluir/', views.excluir_usuario, name='excluir_usuario'),

    path('contato/', views.contato, name='contato'),
    path('logout/', views.sair, name='logout'),
]