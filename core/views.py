# Views, formulários e respostas HTTP das funcionalidades do SIGO.
from .diagnostico_ia import etapa, registrar
import re
import json
import logging
import mimetypes
import uuid
from decimal import Decimal
from datetime import date
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, connections, transaction
from django.db.models import Count, Q, Sum
from django.db.models.deletion import ProtectedError
from django.core.mail import send_mail
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor, white
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas
from .forms import (
    ObraForm,FornecedorForm,SetorForm,
    CompraForm,ItemCompraForm,
    MaterialForm,MovimentacaoMaterialForm,MovimentacaoMaterialFiltroForm,
    DespesaForm,UsuarioForm,
    ContatoForm,RelatorioForm,ComprovanteObraForm,
    ConfiguracaoFinanceiraForm,
)
from .models import (
    Setor,Obra,
    Fornecedor,Material,
    Compra,ItemCompra,
    MovimentacaoMaterial,Despesa,
    PerfilUsuario,Contato,ComprovanteObra,
    ConfiguracaoFinanceira,
)
from .estoque import obter_estoque_material
from .ia import responder_pergunta_sigo
from .permissions import (
    exigir_perfis,
    obras_permitidas,
    perfil_do_usuario,
    usuario_administrador,
    usuario_financeiro,
    usuario_pode_gerenciar_obras,
    usuario_pode_movimentar_material,
    usuario_tem_acesso_obra,
)
logger = logging.getLogger(__name__)

def valor_brl(valor):
    # Padroniza valores monetários no formato brasileiro.
    if valor is None:
        valor = Decimal('0.00')
    
    valor = Decimal(valor)
    
    return f'R$ {valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def formatar_quantidade(valor):
    # Exibe inteiros sem casas decimais e frações com até duas casas.
    valor = Decimal(str(valor or 0))
    if valor == valor.to_integral_value():
        return f'{valor:,.0f}'.replace(',', 'X').replace('.', ',').replace('X', '.')

    return f'{valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def formatar_valor_dashboard(valor):
    # Compacta valores grandes do dashboard para mil, milhão ou reais.
    valor_decimal = Decimal(str(valor or 0))

    if valor_decimal >= Decimal('1000000'):
        valor_em_milhoes = valor_decimal / Decimal('1000000')
        rotulo = 'milhão' if valor_em_milhoes < 2 else 'milhões'
        numero = valor_em_milhoes.quantize(Decimal('0.1'))
        numero_formatado = f'{numero:,.1f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
        return f'R$ {numero_formatado} {rotulo}'

    if valor_decimal >= Decimal('1000'):
        valor_em_mil = valor_decimal / Decimal('1000')
        numero = valor_em_mil.quantize(Decimal('0.1'))
        numero_formatado = f'{numero:,.1f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
        return f'R$ {numero_formatado} mil'

    return f'R$ {valor_decimal:,.0f}'.replace(',', '.')


def calcular_orcamento_base():
    # Usa o orçamento das obras como fallback quando não há configuração global.
    return sum(
        (
            Decimal(str(getattr(obra, 'orcamento', 0) or 0))
            for obra in Obra.objects.all()
        ),
        Decimal('0.00'),
    )


def calcular_total_gasto_orcamentos():
    # Considera o valor integral dos orçamentos das obras como gasto previsto.
    return sum(
        (
            Decimal(str(getattr(obra, 'orcamento', 0) or 0))
            for obra in Obra.objects.all()
        ),
        Decimal('0.00'),
    )


def obter_perfil(user):
    try:
        return user.perfil_sigo
    except PerfilUsuario.DoesNotExist:
        return None


def cadastro(request):
    # Cria uma conta com perfil de consulta após validar os dados informados.
    if request.method == 'POST':
        nome = request.POST.get('nome', '').strip()
        email = request.POST.get('email', '').strip().lower()
        senha = request.POST.get('senha', '')
        confirmar_senha = request.POST.get('confirmar_senha', '')

        erros = []
        if not nome:
            erros.append('Informe seu nome.')
        if not email:
            erros.append('Informe seu e-mail.')
        elif User.objects.filter(username__iexact=email).exists():
            erros.append('Este e-mail já está cadastrado.')
        if len(senha) < 6:
            erros.append('A senha deve ter pelo menos 6 caracteres.')
        if senha != confirmar_senha:
            erros.append('As senhas não coincidem.')

        if not erros:
            usuario = User.objects.create_user(
                username=email,
                email=email,
                first_name=nome,
                password=senha,
            )
            PerfilUsuario.objects.create(usuario=usuario, perfil='consulta')
            messages.success(
                request,
                'Cadastro realizado. Faça login para consultar as obras disponíveis.',
            )
            return redirect('login')

        return render(request, 'auth/cadastrar.html', {
            'erros_cadastro': erros,
            'nome': nome,
            'email': email,
        })

    return render(request, 'auth/cadastrar.html')
    

@login_required
def home(request):
    # Monta os indicadores da tela inicial dentro do escopo do usuário.
    obras_visiveis = obras_permitidas(request.user)
    obras_ativas_lista = obras_visiveis.filter(
        status='andamento'
    ).select_related('setor')[:4]
    obras_ativas = obras_visiveis.filter(status='andamento').count()
    obras_total = obras_visiveis.count()
    fornecedores = (
        Fornecedor.objects.filter(ativo=True).count()
        if usuario_financeiro(request.user) else 0
    )
    materiais = Material.objects.count()
    primeiro_nome = (request.user.first_name or request.user.username).split()[0]
    context = {
        'obras_ativas': obras_ativas,
        'obras_total': obras_total,
        'fornecedores': fornecedores,
        'materiais': materiais,
        'pode_ver_fornecedores': usuario_financeiro(request.user),
        'pode_gerenciar_obras': usuario_pode_gerenciar_obras(request.user),
        'obras_ativas_lista': obras_ativas_lista,
        'primeiro_nome': primeiro_nome,
    }
    return render(request, 'core/home.html', context)



@login_required
def buscar(request):
    # Pesquisa entidades disponíveis e respeita as permissões de cada perfil.
    termo = (request.GET.get('q') or '').strip()
    resultados = []
    categoria = {
        'fornecedor': 'fornecedor',
        'fornecedores': 'fornecedor',
        'obra': 'obra',
        'obras': 'obra',
        'material': 'material',
        'materiais': 'material',
        'compra': 'compra',
        'compras': 'compra',
        'usuario': 'usuario',
        'usuarios': 'usuario',
    }.get(termo.lower())

    perfil = perfil_do_usuario(request.user)
    pode_ver_financeiro = usuario_financeiro(request.user)
    obras_visiveis = obras_permitidas(request.user)
    url_fornecedor = reverse('fornecedores')
    url_material = reverse('materiais')

    if termo:
        if categoria == 'fornecedor':
            fornecedores = Fornecedor.objects.all()[:50] if pode_ver_financeiro else []
            resultados.extend({
                'tipo': 'Fornecedor',
                'nome': item.nome,
                'detalhe': f'{item.cnpj} · {item.cidade}',
                'url': url_fornecedor,
            } for item in fornecedores)
        elif categoria == 'obra':
            resultados.extend({
                'tipo': 'Obra',
                'nome': item.nome,
                'detalhe': item.unidade,
                'url': (
                    reverse('obras')
                    if perfil == 'consulta'
                    else reverse('obra_detalhe', args=[item.pk])
                ),
            } for item in obras_visiveis[:50])
        elif categoria == 'material':
            resultados.extend({
                'tipo': 'Material',
                'nome': item.nome,
                'detalhe': item.categoria,
                'url': url_material,
            } for item in Material.objects.all()[:50])
        elif categoria == 'compra':
            compras_visiveis = (
                Compra.objects.select_related('fornecedor', 'obra').all()[:50]
                if pode_ver_financeiro else []
            )
            resultados.extend({
                'tipo': 'Compra',
                'nome': f'Compra #{item.pk}',
                'detalhe': f'{item.fornecedor.nome} · {item.obra.nome} · {item.data_compra:%d/%m/%Y}',
                'url': reverse('compras'),
            } for item in compras_visiveis)
        elif categoria == 'usuario':
            usuarios_visiveis = User.objects.all()[:50] if perfil == 'administrador' else []
            resultados.extend({
                'tipo': 'Usuário',
                'nome': item.get_full_name() or item.username,
                'detalhe': item.email or item.username,
                'url': reverse('usuarios'),
            } for item in usuarios_visiveis)
        else:
            if pode_ver_financeiro:
                resultados.extend({
                    'tipo': 'Fornecedor',
                    'nome': item.nome,
                    'detalhe': f'{item.cnpj} · {item.cidade}',
                    'url': url_fornecedor,
                } for item in Fornecedor.objects.filter(
                    Q(nome__icontains=termo) | Q(cnpj__icontains=termo)
                    | Q(cidade__icontains=termo) | Q(categoria__icontains=termo)
                )[:20])
            resultados.extend({
                'tipo': 'Obra',
                'nome': item.nome,
                'detalhe': item.unidade,
                'url': (
                    reverse('obras')
                    if perfil == 'consulta'
                    else reverse('obra_detalhe', args=[item.pk])
                ),
            } for item in obras_visiveis.filter(
                Q(nome__icontains=termo) | Q(unidade__icontains=termo)
                | Q(local_interno__icontains=termo) | Q(responsavel__icontains=termo)
            )[:20])
            resultados.extend({
                'tipo': 'Material',
                'nome': item.nome,
                'detalhe': item.categoria,
                'url': url_material,
            } for item in Material.objects.filter(
                Q(nome__icontains=termo) | Q(categoria__icontains=termo)
            )[:20])
            if pode_ver_financeiro:
                resultados.extend({
                    'tipo': 'Compra',
                    'nome': f'Compra #{item.pk}',
                    'detalhe': f'{item.fornecedor.nome} · {item.obra.nome} · {item.data_compra:%d/%m/%Y}',
                    'url': reverse('compras'),
                } for item in Compra.objects.select_related('fornecedor', 'obra').filter(
                    Q(numero_nota__icontains=termo) | Q(observacao__icontains=termo)
                    | Q(fornecedor__nome__icontains=termo) | Q(obra__nome__icontains=termo)
                )[:20])
            if perfil == 'administrador':
                resultados.extend({
                    'tipo': 'Usuário',
                    'nome': item.get_full_name() or item.username,
                    'detalhe': item.email or item.username,
                    'url': reverse('usuarios'),
                } for item in User.objects.filter(
                    Q(username__icontains=termo) | Q(first_name__icontains=termo)
                    | Q(last_name__icontains=termo) | Q(email__icontains=termo)
                )[:20])

    if request.GET.get('sugestoes') == '1':
        return JsonResponse({'resultados': resultados[:8]})

    return render(request, 'core/busca.html', {
        'termo': termo,
        'resultados': resultados,
    })



@login_required
@exigir_perfis('administrador', 'financeiro')
def dashboard(request):
    # Consolida orçamento, despesas e indicadores financeiros no painel.
    if request.method == 'POST' and not usuario_administrador(request.user):
        raise PermissionDenied
    configuracao = ConfiguracaoFinanceira.objects.first()
    total_compras = sum((compra.total for compra in Compra.objects.all()), Decimal('0.00'))
    despesas = Despesa.objects.filter(compra__isnull=True)
    total_despesas = sum((despesa.valor for despesa in despesas), Decimal('0.00'))
    orcamento_base = calcular_orcamento_base()
    total_gasto = calcular_total_gasto_orcamentos()

    if request.method == 'POST' and usuario_administrador(request.user):
        form = ConfiguracaoFinanceiraForm(request.POST, instance=configuracao or ConfiguracaoFinanceira())
        if form.is_valid():
            form.save()
            messages.success(request, 'Configuração financeira atualizada com sucesso.')
            return redirect('dashboard')
    else:
        dados_iniciais = {
            'orcamento_total': configuracao.orcamento_total if configuracao else orcamento_base,
        }
        form = ConfiguracaoFinanceiraForm(instance=configuracao, initial=dados_iniciais)
    
    obras = Obra.objects.all()

    orcamento_total = configuracao.orcamento_total if configuracao else orcamento_base
    saldo = orcamento_total - total_gasto
    
    obras_ativas = Obra.objects.filter(
        status = 'andamento'
    ).count()
    obras_planejadas = Obra.objects.filter(
        status = 'planejada'
    ).count()
    materiais_estoque_baixo = sum(
        obter_estoque_material(material) < material.estoque_minimo
        for material in Material.objects.prefetch_related(
            'itens_compra', 'movimentacoes'
        )
    )
    
    setores = Setor.objects.filter(
        ativo = True
    )
    
    setores_dados = []
    
    for setor in setores:
        obras_setor = setor.obras.all()
        quantidade = obras_setor.count()
        gasto = sum(
            (
                Decimal(str(getattr(obra, 'orcamento', 0) or 0))
                for obra in obras_setor
            ),
            Decimal('0.00'),
        )
                
        setores_dados.append({
            'setor': setor.nome,
            'quantidade': quantidade,
            'gasto': gasto,
        })
        
    meses = [
        'Janeiro',
        'Fevereiro',
        'Março',
        'Abril',
        'Maio',
        'Junho',
        'Julho',
        'Agosto',
        'Setembro',
        'Outubro',
        'Novembro',
        'Dezembro'
    ]
    
    gastos_meses = [Decimal('0.00') for _ in range(12)]
    ano_grafico = date.today().year

    for obra_grafico in Obra.objects.all():
        if obra_grafico.data_inicio and obra_grafico.data_inicio.year == ano_grafico:
            gastos_meses[obra_grafico.data_inicio.month - 1] += Decimal(
                str(getattr(obra_grafico, 'orcamento', 0) or 0)
            )

    saldo_acumulado = orcamento_total
    grafico_meses = []
    mes_atual = date.today().month
    for indice, (nome_mes, gasto) in enumerate(zip(meses, gastos_meses), start=1):
        saldo_acumulado -= gasto
        grafico_meses.append({
            'nome': nome_mes,
            'abreviacao': nome_mes[:3],
            'atual': indice == mes_atual,
            'gasto': float(gasto),
            'gasto_formatado': formatar_valor_dashboard(gasto),
            'saldo_formatado': formatar_valor_dashboard(saldo_acumulado),
            'orcamento_formatado': formatar_valor_dashboard(orcamento_total),
        })
        
    context = {
        'orcamento_total': orcamento_total,
        'total_gasto':total_gasto,
        'saldo':saldo,
        'orcamento_total_formatado': formatar_valor_dashboard(orcamento_total),
        'total_gasto_formatado': formatar_valor_dashboard(total_gasto),
        'saldo_formatado': formatar_valor_dashboard(saldo),
        'obras_ativas':obras_ativas,
        'obras_planejadas': obras_planejadas,
        'materiais_estoque_baixo': materiais_estoque_baixo,
        'setores_dados':setores_dados,
        'meses':meses,
        'gastos_meses': [float(valor) for valor in gastos_meses],
        'grafico_meses': grafico_meses,
        'ano_grafico': ano_grafico,
        'etapas_prazo':0,
        'form_config_financeira': form,
        'is_admin': usuario_administrador(request.user),
    }
    
    return render (request,'core/dashboard.html',context)
    
    

def _setores_visiveis(user):
    # Limita a seleção de setor conforme o perfil do usuário.
    perfil = perfil_do_usuario(user)
    if perfil in {'administrador', 'financeiro', 'consulta'}:
        return Setor.objects.filter(ativo=True)
    try:
        setor_id = user.perfil_sigo.setor_id
    except (AttributeError, PerfilUsuario.DoesNotExist):
        setor_id = None
    return Setor.objects.filter(pk=setor_id, ativo=True) if setor_id else Setor.objects.none()


def _configurar_formulario_obra(form, user):
    # Restringe setor e orçamento para gestores ao criar ou editar obras.
    if perfil_do_usuario(user) == 'gestor':
        form.fields['setor'].queryset = _setores_visiveis(user)
        form.fields.pop('orcamento', None)


# Gerencia o cadastro, o acompanhamento e os documentos das obras.
@login_required
def obras(request):
    lista_obras = obras_permitidas(request.user).select_related('setor')
    busca = (request.GET.get("busca") or '').strip()
    status = request.GET.get("status") 
    setor = request.GET.get("setor")
    
    if busca:
        lista_obras = lista_obras.filter(
            Q(nome__icontains=busca)
            | Q(responsavel__icontains=busca)
            | Q(unidade__icontains=busca)
            | Q(local_interno__icontains=busca)
        )
    if status:
            lista_obras= lista_obras.filter(status=status)
    if setor:
            lista_obras= lista_obras.filter(setor_id=setor)

    for obra in lista_obras:
        obra.orcamento_formatado = valor_brl(obra.orcamento)
    
    formulario = ObraForm()
    _configurar_formulario_obra(formulario, request.user)
    perfil_usuario = obter_perfil(request.user)
    perfil = perfil_do_usuario(request.user)
    context = {
        'obras': lista_obras,
        'setores': _setores_visiveis(request.user),
        'status_choices': Obra.STATUS_CHOICES,
        'busca': busca,
        'status_atual': status,
        'setor_atual': setor,
        'obra_form': formulario,
        'is_admin': usuario_administrador(request.user),
        'exibir_financeiro': usuario_financeiro(request.user),
        'pode_gerenciar_obras': usuario_pode_gerenciar_obras(request.user),
        }
        
    return render(request, 'core/obras.html', context)
    
        
        
        
        

# Formata o cadastro de uma nova obra conforme os perfis autorizados.
@login_required
@exigir_perfis('administrador', 'gestor')
def nova_obra(request):
    if request.method == 'POST':
        form = ObraForm(request.POST)
        _configurar_formulario_obra(form, request.user)
        if form.is_valid():
            obra = form.save(commit=False)
            if perfil_do_usuario(request.user) == 'gestor':
                obra.setor = request.user.perfil_sigo.setor
            obra.save()
            
            messages.success(
                request,
                'Obra cadastrada com sucesso!'
                
            )
            return redirect('obras')
    else:
        form = ObraForm()
        _configurar_formulario_obra(form, request.user)
        
    return render(
        request,
        'core/nova_obra.html',
        {'form': form}
        
    )


@login_required
def obra_detalhes(request, pk):
    # Mostra dados financeiros e operacionais conforme o perfil autorizado.
    if perfil_do_usuario(request.user) == 'consulta':
        raise PermissionDenied

    obra = get_object_or_404(
        obras_permitidas(request.user).select_related('setor'),
        pk=pk
    )
    exibir_financeiro = usuario_financeiro(request.user)
    compras = (
        obra.compras.select_related('fornecedor').all()
        if exibir_financeiro else Compra.objects.none()
    )
    despesas = (
        obra.despesas.filter(compra__isnull=True).select_related('fornecedor').all()
        if exibir_financeiro else Despesa.objects.none()
    )
    
    movimentacoes = obra.movimentacoes_materiais.select_related(
        'material'
    ).all()
    
    total_compras = sum((compra.total for compra in compras), Decimal('0.00'))
    total_despesas = sum((despesa.valor for despesa in despesas), Decimal('0.00'))
    obra_orcamento = getattr(obra, 'orcamento', Decimal('0.00')) if exibir_financeiro else None
    total_gasto = obra_orcamento or Decimal('0.00')
    saldo = obra_orcamento - total_gasto if exibir_financeiro else None
    comprovantes = (
        obra.comprovantes.all()
        if exibir_financeiro else ComprovanteObra.objects.none()
    )
    
    context = {
        'obra': obra,
        'is_admin': usuario_administrador(request.user),
        'exibir_financeiro': exibir_financeiro,
        'pode_gerenciar_obras': usuario_pode_gerenciar_obras(request.user),
        'pode_adicionar_comprovante': exibir_financeiro,
        'pode_remover_comprovante': usuario_administrador(request.user),
        'compras': compras,
        'despesas': despesas,
        'movimentacoes': movimentacoes,
        'total_compras': total_compras,
        'total_despesas': total_despesas,
        'total_gasto': total_gasto,
        'total_gasto_formatado': valor_brl(total_gasto),
        'saldo': saldo,
        'saldo_formatado': valor_brl(saldo),
        'orcamento_formatado': valor_brl(obra_orcamento),
        'comprovantes': comprovantes,
        'comprovante_form': ComprovanteObraForm(),
    }
    
    return render(request,'core/obra_detalhes.html',context)



@login_required
@exigir_perfis('administrador', 'financeiro')
@require_POST
def adicionar_comprovante(request, pk):
    # Valida o tipo e o limite de comprovantes antes de salvar o arquivo.
    obra = get_object_or_404(obras_permitidas(request.user), pk=pk)

    if obra.comprovantes.count() >= 3:
        messages.error(request, 'Esta obra já possui o limite de 3 comprovantes.')
        return redirect('obra_detalhe', pk=pk)

    form = ComprovanteObraForm(request.POST, request.FILES)
    if form.is_valid():
        comprovante = form.save(commit=False)
        comprovante.obra = obra
        comprovante.save()
        messages.success(request, 'Comprovante adicionado com sucesso.')
    else:
        messages.error(request, form.errors.get('arquivo', ['Arquivo inválido.'])[0])
    return redirect('obra_detalhe', pk=pk)



@login_required
@exigir_perfis('administrador')
@require_POST
def remover_comprovante(request, pk, comprovante_id):
    # Remove o arquivo e o registro vinculado à obra informada.
    comprovante = get_object_or_404(
        ComprovanteObra,
        pk=comprovante_id,
        obra_id=pk,
    )
    if comprovante.arquivo:
        comprovante.arquivo.delete(save=False)
    comprovante.delete()
    messages.success(request, 'Comprovante removido com sucesso.')
    return redirect('obra_detalhe', pk=pk)


@login_required
def acessar_documento(request, caminho):
    # Libera documentos apenas para perfis financeiros com acesso à obra.
    comprovante_obra = ComprovanteObra.objects.select_related('obra').filter(
        arquivo=caminho
    ).first()
    if comprovante_obra:
        if (
            not usuario_financeiro(request.user)
            or not usuario_tem_acesso_obra(request.user, comprovante_obra.obra)
        ):
            raise Http404
        arquivo = comprovante_obra.arquivo
    else:
        compra = Compra.objects.select_related('obra').filter(
            comprovante=caminho
        ).first()
        if not compra or not usuario_financeiro(request.user):
            raise Http404
        arquivo = compra.comprovante

    content_type = mimetypes.guess_type(arquivo.name)[0] or 'application/octet-stream'
    return FileResponse(
        arquivo.open('rb'),
        content_type=content_type,
        as_attachment=content_type == 'application/pdf',
    )
    
    
   
# Permite editar obra e mantém a data de início após o cadastro.
@login_required
@exigir_perfis('administrador', 'gestor')
def editar_obra(request, pk):
    obra = get_object_or_404(obras_permitidas(request.user), pk=pk)

    if request.method == 'POST':
        form = ObraForm(request.POST, instance=obra)
        _configurar_formulario_obra(form, request.user)
        form.fields['data_inicio'].disabled = True
        if form.is_valid():
            form.save()
            obra = Obra.objects.select_related('setor').get(pk=obra.pk)
            messages.success(request, 'Obra atualizada com sucesso.')
            return redirect('obra_detalhe', pk=obra.pk)
    else:
        form = ObraForm(instance=obra)
        _configurar_formulario_obra(form, request.user)
        form.fields['data_inicio'].disabled = True

    return render(request, 'core/editar_obra.html', {'form': form, 'obra': obra})



@login_required
@exigir_perfis('administrador')
@require_POST
def excluir_obra(request, pk):
    # Bloqueia a exclusão quando existirem registros protegidos.
    obra = get_object_or_404(Obra, pk=pk)

    nome_obra = obra.nome
    try:
        obra.delete()
    except ProtectedError:
        messages.error(request, 'Esta obra possui registros vinculados e não pode ser excluída.')
    else:
        messages.success(request, f'Obra "{nome_obra}" excluída com sucesso.')

    return redirect('obras')



@login_required
@exigir_perfis('administrador')
def setores(request):
    # Lista setores para cadastro, edição e controle de atividade.
    busca = (request.GET.get('busca') or '').strip()
    setores = Setor.objects.all()
    if busca:
        setores = setores.filter(nome__icontains=busca)

    context = {
        'setores': setores,
        'busca': busca,
    }
    return render(request, 'core/setores.html', context)


@login_required
@exigir_perfis('administrador')
def novo_setor(request):
    # Cadastra um setor novo.
    form = SetorForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Setor cadastrado com sucesso.')
        return redirect('setores')
    return render(request, 'core/novo_setor.html', {'form': form})


@login_required
@exigir_perfis('administrador')
def editar_setor(request, pk):
    # Edita os dados e a situação do setor.
    setor = get_object_or_404(Setor, pk=pk)
    form = SetorForm(request.POST or None, instance=setor)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Setor atualizado com sucesso.')
        return redirect('setores')
    return render(
        request,
        'core/editar_setor.html',
        {'form': form, 'setor': setor},
    )


@login_required
@exigir_perfis('administrador')
@require_POST
def excluir_setor(request, pk):
    # Impede excluir setores usados por obras ou perfis.
    setor = get_object_or_404(Setor, pk=pk)
    try:
        setor.delete()
    except ProtectedError:
        messages.error(
            request,
            'Este setor possui obras ou usuários vinculados e não pode ser excluído.',
        )
    else:
        messages.success(request, 'Setor excluído com sucesso.')
    return redirect('setores')


# Gerencia fornecedores disponíveis para perfis financeiros e administradores.
@login_required
@exigir_perfis('administrador', 'financeiro')
def fornecedores(request):
    lista = Fornecedor.objects.all().order_by('nome')

    busca = (request.GET.get('q') or '').strip()
    categoria = (request.GET.get('categoria') or '').strip()

    if busca:
        lista = lista.filter(
            Q(nome__icontains=busca)
            | Q(cnpj__icontains=busca)
            | Q(cidade__icontains=busca)
        )

    if categoria:
        lista = lista.filter(categoria__iexact=categoria)

    categorias = sorted({
        fornecedor.categoria
        for fornecedor in Fornecedor.objects.exclude(categoria='').all()
        if fornecedor.categoria
    })

    ativos = Fornecedor.objects.filter(ativo=True).count()

    total_compras_agosto = Decimal('0.00')
    compras_agosto = Compra.objects.filter(data_compra__year=2026, data_compra__month=8).prefetch_related('itens').all()
    for compra in compras_agosto:
        total_compras_agosto += compra.total

    context = {
        'fornecedores': lista,
        'busca': busca,
        'categoria_atual': categoria,
        'categorias': categorias,
        'ativos': ativos,
        'total_compras_agosto': total_compras_agosto,
        'fornecedor_form': FornecedorForm(),
        'pode_gerenciar_fornecedores': usuario_administrador(request.user),
    }
    return render(request, 'core/fornecedores.html', context)



@login_required
@exigir_perfis('administrador')
def novo_fornecedor(request):
    # Cadastra um fornecedor ativo após validar os dados do formulário.
    if request.method == 'POST':
        form = FornecedorForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(
                request,
                'Fornecedor cadastrado com sucesso!'
            )
            return redirect('fornecedores')
    else:
        form = FornecedorForm()
        
    return render(
        request,
        'core/novo_fornecedor.html',
        {'form': form}
    )



@login_required
@exigir_perfis('administrador')
def editar_fornecedor(request, pk):
    # Atualiza os dados cadastrais preservando o registro do fornecedor.
    fornecedor = get_object_or_404(Fornecedor, pk=pk)

    if request.method == 'POST':
        form = FornecedorForm(request.POST, instance=fornecedor)
        if form.is_valid():
            form.save()
            messages.success(request, 'Fornecedor atualizado com sucesso.')
            return redirect('fornecedores')
    else:
        form = FornecedorForm(instance=fornecedor)

    return render(request, 'core/editar_fornecedor.html', {'form': form, 'fornecedor': fornecedor})



@login_required
@exigir_perfis('administrador')
@require_POST
def excluir_fornecedor(request, pk):
    # Impede a exclusão de fornecedores vinculados a compras.
    fornecedor = get_object_or_404(Fornecedor, pk=pk)
    nome = fornecedor.nome
    try:
        fornecedor.delete()
    except ProtectedError:
        messages.error(request, f'O fornecedor "{nome}" possui compras vinculadas.')
    else:
        messages.success(request, f'Fornecedor "{nome}" excluído com sucesso.')
    return redirect('fornecedores')


# Exibe materiais com saldo derivado das operações registradas no estoque.
@login_required
@ensure_csrf_cookie
def materiais(request):
    if request.method == 'POST' and not usuario_administrador(request.user):
        raise PermissionDenied
    lista = Material.objects.all()
    busca = (request.GET.get('busca') or '').strip()
    categoria = (request.GET.get('categoria') or '').strip()

    if busca:
        lista = lista.filter(nome__icontains=busca)
    if categoria:
        lista = lista.filter(categoria__icontains=categoria)
        
    materiais_dados =[]
    for material in lista:
        total_comprado =Decimal('0.00')
        total_utilizado =Decimal('0.00')
        total_perdido =Decimal('0.00')
        itens = material.itens_compra.all()
        
        for item in itens:
            total_comprado += item.quantidade

        movimentacoes = material.movimentacoes.all()
        
        for movimentacao in movimentacoes:
            if movimentacao.tipo == 'utilizacao':
                total_utilizado += movimentacao.quantidade
            elif movimentacao.tipo == 'perda':
                total_perdido += movimentacao.quantidade
        
        saldo = obter_estoque_material(material)
        valor_produtos = saldo * Decimal(str(material.valor or 0))

        materiais_dados.append({
            'material':material,
            'total_comprado':total_comprado,
            'total_comprado_formatado': formatar_quantidade(total_comprado),
            'total_utilizado':total_utilizado,
            'total_perdido':total_perdido,
            'saldo':saldo,
            'saldo_formatado': formatar_quantidade(saldo),
            'valor_produtos': valor_produtos,
            'estoque_minimo': material.estoque_minimo,
            'estoque_baixo': saldo <= material.estoque_minimo,
        })

    if not usuario_financeiro(request.user):
        for item in materiais_dados:
            item['material'].valor = None
            item['valor_produtos'] = None
        
    if request.method == 'POST' and usuario_administrador(request.user):
        form = MaterialForm(request.POST)
        if form.is_valid():
            form.save()
            
            messages.success( request, 'Material cadastrado com sucesso.')
            return redirect('materiais')
        else:
            pass
    else:
        form = MaterialForm()

    categorias = sorted({
        material.categoria
        for material in Material.objects.exclude(categoria='').all()
        if material.categoria
    })

    context = {
        'materiais': materiais_dados,
        'form': form,
        'is_admin': usuario_administrador(request.user),
        'pode_registrar_movimentacao': usuario_pode_movimentar_material(request.user),
        'busca': busca,
        'categoria_atual': categoria,
        'categorias': categorias,
    }
    return render(request, 'core/materiais.html', context)
        
            
            
            
            
            
            

@login_required
@exigir_perfis('administrador')
def editar_material(request, material_id):
    # Atualiza o estoque inicial somando o valor informado à quantidade atual.
    material = get_object_or_404(
        Material,
        pk=material_id
    )

    if request.method == 'POST':
        quantidade_atual = material.quantidade_total
        form = MaterialForm(
            request.POST,
            instance=material
        )

        if form.is_valid():
            quantidade_adicionada = form.cleaned_data.get('quantidade_total') or Decimal('0.00')
            form.instance.quantidade_total = quantidade_atual + quantidade_adicionada
            form.save()

            messages.success(
                request,
                'Material atualizado com sucesso.'
            )
            return redirect('materiais')

    else:
        form = MaterialForm(instance=material)

    return render(
        request,
        'core/editar_material.html',
        {
            'form': form,
            'material': material,
        }
    )



@login_required
@exigir_perfis('administrador')
@require_POST
def excluir_material(request, material_id):
    # Impede excluir materiais utilizados por movimentações ou compras.
    material = get_object_or_404(Material, pk=material_id)

    nome = material.nome
    try:
        material.delete()
    except ProtectedError:
        messages.error(request, f'O material "{nome}" possui movimentações ou compras vinculadas.')
    else:
        messages.success(request, f'Material "{nome}" excluído com sucesso.')

    return redirect('materiais')


# Mantém compatibilidade com links antigos de movimentação.
@login_required
@exigir_perfis('administrador', 'gestor', 'responsavel')
def movimentar_material(request, material_id):
    return redirect(
        f'{reverse("nova_movimentacao_material")}?material={material_id}'
    )


@login_required
@exigir_perfis('administrador', 'gestor', 'responsavel')
def movimentacoes_materiais(request):
    # Aplica filtros e indicadores às movimentações visíveis ao usuário.
    filtro_form = MovimentacaoMaterialFiltroForm(request.GET or None)
    filtro_form.fields['obra'].queryset = obras_permitidas(request.user)
    movimentacoes = MovimentacaoMaterial.objects.select_related(
        'material',
        'obra',
        'criado_por',
    ).filter(obra__in=obras_permitidas(request.user))

    if filtro_form.is_valid():
        filtros = filtro_form.cleaned_data
        if filtros.get('busca'):
            movimentacoes = movimentacoes.filter(
                material__nome__icontains=filtros['busca'].strip()
            )
        if filtros.get('tipo'):
            movimentacoes = movimentacoes.filter(tipo=filtros['tipo'])
        if filtros.get('obra'):
            movimentacoes = movimentacoes.filter(obra=filtros['obra'])
        if filtros.get('data_inicio'):
            movimentacoes = movimentacoes.filter(data__gte=filtros['data_inicio'])
        if filtros.get('data_fim'):
            movimentacoes = movimentacoes.filter(data__lte=filtros['data_fim'])

    indicadores = movimentacoes.aggregate(
        total=Count('pk'),
        utilizacoes=Count('pk', filter=Q(tipo='utilizacao')),
        perdas=Count('pk', filter=Q(tipo='perda')),
    )
    totais_por_unidade = [
        {
            'unidade': item['material__unidade'] or 'Unidade não informada',
            'quantidade': formatar_quantidade(item['total'] or 0),
        }
        for item in movimentacoes.values('material__unidade')
        .annotate(total=Sum('quantidade'))
        .order_by('material__unidade')
    ]

    pagina = Paginator(movimentacoes, 20).get_page(request.GET.get('page'))
    for movimentacao in pagina.object_list:
        movimentacao.quantidade_formatada = formatar_quantidade(movimentacao.quantidade)
        responsavel = movimentacao.criado_por
        movimentacao.responsavel_nome = (
            (responsavel.get_full_name() or responsavel.username)
            if responsavel else '—'
        )
    parametros = request.GET.copy()
    parametros.pop('page', None)
    return render(
        request,
        'core/movimentacoes_materiais.html',
        {
            'filtro_form': filtro_form,
            'pagina': pagina,
            'movimentacoes': pagina.object_list,
            'indicadores': indicadores,
            'totais_por_unidade': totais_por_unidade,
            'query_sem_pagina': parametros.urlencode(),
            'pode_registrar_movimentacao': usuario_pode_movimentar_material(request.user),
        },
    )


# Registra uma movimentação após validar disponibilidade e estoque atual.
@login_required
@exigir_perfis('administrador', 'gestor', 'responsavel')
def nova_movimentacao_material(request):
    material_inicial = None
    if request.method == 'GET':
        material_id = request.GET.get('material', '')
        if material_id.isdigit():
            material_inicial = Material.objects.filter(pk=int(material_id)).first()

    if request.method == 'POST':
        form = MovimentacaoMaterialForm(request.POST)
        form.fields['obra'].queryset = obras_permitidas(request.user)
        if form.is_valid():
            try:
                with transaction.atomic():
                    material = Material.objects.select_for_update().filter(
                        pk=form.cleaned_data['material'].pk
                    ).first()

                    if material is None:
                        form.add_error('material', 'O material selecionado não está mais disponível.')
                    else:
                        quantidade = form.cleaned_data['quantidade']
                        estoque_disponivel = obter_estoque_material(material)

                        if quantidade > estoque_disponivel:
                            form.add_error(
                                'quantidade',
                                (
                                    'Quantidade acima do estoque disponível: '
                                    f'{formatar_quantidade(estoque_disponivel)} '
                                    f'{material.unidade}.'
                                ),
                            )
                        else:
                            movimentacao = form.save(commit=False)
                            movimentacao.material = material
                            movimentacao.criado_por = request.user
                            movimentacao.chave_requisicao = form.cleaned_data['request_id']
                            movimentacao.save()
                            messages.success(request, 'Movimentação registrada com sucesso.')
                            return redirect('movimentacoes_materiais')
            except IntegrityError:
                if not MovimentacaoMaterial.objects.filter(
                    chave_requisicao=form.cleaned_data['request_id']
                ).exists():
                    raise
                messages.info(request, 'Esta movimentação já havia sido registrada.')
                return redirect('movimentacoes_materiais')
    else:
        form = MovimentacaoMaterialForm(initial={
            'material': material_inicial,
            'data': timezone.localdate(),
            'request_id': uuid.uuid4(),
        })
        form.fields['obra'].queryset = obras_permitidas(request.user)

    estoques_materiais = [
        {
            'id': material.pk,
            'estoque': str(obter_estoque_material(material)),
            'unidade': material.unidade,
        }
        for material in Material.objects.all()
    ]
    return render(
        request,
        'core/nova_movimentacao_material.html',
        {
            'form': form,
            'estoques_materiais': estoques_materiais,
        },
    )
    
# Inclui preço e saldo atual para a página de compras.
def _materiais_com_ultimos_valores():
    materiais = list(Material.objects.all())
    for material in materiais:
        material.valor_unitario_ultimo = material.valor or 0
        material.estoque_atual = obter_estoque_material(material)

    return materiais



# Lista compras e apresenta os últimos valores conhecidos dos materiais.
@login_required
@exigir_perfis('administrador', 'financeiro')
def compras(request):
    lista = Compra.objects.select_related(
        'obra',
        'fornecedor'
    ).all()
    
    busca = request.GET.get('busca', '')
    status = request.GET.get('status', '')
    obra = request.GET.get('obra', '')
    
    if busca:
        lista = lista.filter(
            numero_nota__icontains = busca
        )
    
    if status:
        lista = lista.filter(
            status = status
        )
        
    if obra:
        lista = lista.filter(
            obra_id = obra
        )
        
    context = {
        'compras': lista,
        'obras': Obra.objects.all(),
        'status_choice': Compra.STATUS_CHOICES,
        'form': CompraForm(),
        'item_form': ItemCompraForm(),
        'materiais': _materiais_com_ultimos_valores(),
        'busca': busca,
        'status_atual': status,
        'obra_atual': obra,
    }
    
    return render(
        request,
        'core/compras.html',
        context
    )

# Cria uma compra com vários itens em uma única operação.
@login_required
@exigir_perfis('administrador', 'financeiro')
def nova_compra(request):
    if request.method == 'POST':
        compra_form = CompraForm(
            request.POST,
            request.FILES
        )

        materiais = request.POST.getlist('materiais')
        quantidades = request.POST.getlist('quantidade')

        if compra_form.is_valid():
            itens_validos = []
            campo_quantidade = ItemCompraForm.base_fields['quantidade']

            if len(materiais) != len(quantidades):
                compra_form.add_error(
                    None,
                    'Os materiais e as quantidades informados são inválidos.'
                )
            else:
                for material_id, quantidade_texto in zip(
                    materiais, quantidades
                ):
                    if not material_id and not quantidade_texto:
                        continue

                    if not material_id:
                        compra_form.add_error(
                            None,
                            'Selecione um material para cada quantidade informada.'
                        )
                        break

                    try:
                        material_id = int(material_id)
                    except (ValueError, TypeError):
                        compra_form.add_error(
                            None,
                            'Selecione um material válido para todos os itens.'
                        )
                        break

                    try:
                        quantidade = campo_quantidade.clean(
                            str(quantidade_texto).replace(',', '.')
                        )
                    except ValidationError:
                        compra_form.add_error(
                            None,
                            'Informe uma quantidade válida maior que zero, com até duas casas decimais.'
                        )
                        break

                    itens_validos.append({
                        'material_id': material_id,
                        'quantidade': quantidade,
                    })

            if not compra_form.errors and not itens_validos:
                compra_form.add_error(
                    None,
                    'Selecione pelo menos um material para a compra.'
                )

            if not compra_form.errors:
                with transaction.atomic():
                    material_ids = sorted({
                        item['material_id'] for item in itens_validos
                    })
                    materiais_bloqueados = {
                        material.pk: material
                        for material in Material.objects.select_for_update()
                        .filter(pk__in=material_ids)
                        .order_by('pk')
                    }

                    if len(materiais_bloqueados) != len(material_ids):
                        compra_form.add_error(
                            None,
                            'Um ou mais materiais selecionados não estão mais disponíveis.'
                        )
                    else:
                        itens_para_salvar = []
                        for item in itens_validos:
                            material = materiais_bloqueados[item['material_id']]
                            valor_unitario = Decimal(str(material.valor or 0))
                            if not valor_unitario.is_finite() or valor_unitario < 0:
                                compra_form.add_error(
                                    None,
                                    f'O valor unitário de {material.nome} é inválido.'
                                )
                                break

                            valor_unitario = valor_unitario.quantize(Decimal('0.01'))
                            try:
                                valor_unitario = ItemCompraForm.base_fields[
                                    'valor_unitario'
                                ].clean(str(valor_unitario))
                            except ValidationError:
                                compra_form.add_error(
                                    None,
                                    f'O valor unitário de {material.nome} é inválido.'
                                )
                                break

                            itens_para_salvar.append({
                                'material': material,
                                'quantidade': item['quantidade'],
                                'valor_unitario': valor_unitario,
                            })

                        if not compra_form.errors:
                            compra = compra_form.save(commit=False)
                            compra.criado_por = request.user
                            compra.save()

                            for item in itens_para_salvar:
                                ItemCompra.objects.create(
                                    compra=compra,
                                    material=item['material'],
                                    quantidade=item['quantidade'],
                                    valor_unitario=item['valor_unitario']
                                )

                            compra.fornecedor.ultima_compra = compra.data_compra
                            compra.fornecedor.save(
                                update_fields=['ultima_compra']
                            )

            if not compra_form.errors:
                messages.success(
                    request,
                    'Compra cadastrada com sucesso! '
                    'Os materiais foram adicionados ao estoque.'
                )
                return redirect('compras')

        item_form = ItemCompraForm()

        context = {
            'form': compra_form,
            'item_form': item_form,
            'materiais': _materiais_com_ultimos_valores(),
            'obras': Obra.objects.select_related('setor').all(),
            'fornecedores': Fornecedor.objects.all(),
        }

        return render(
            request,
            'core/compras.html',
            context
        )

    return redirect('compras')

# Consolida compras e despesas no painel financeiro.
@login_required
@exigir_perfis('administrador', 'financeiro')
def financeiro(request):
    configuracao = ConfiguracaoFinanceira.objects.first()
    despesas = list(Despesa.objects.filter(compra__isnull=True).select_related(
        'obra__setor', 'fornecedor', 'compra'
    ).all())
    compras = list(Compra.objects.select_related(
        'obra__setor', 'fornecedor'
    ).prefetch_related('itens__material').all())

    registros = []
    for despesa in despesas:
        try:
            data_exibicao = date.fromisoformat(str(despesa.data)[:10]).strftime('%d/%m/%Y')
        except ValueError:
            data_exibicao = despesa.data

        registros.append({
            'data': despesa.data,
            'data_exibicao': data_exibicao,
            'descricao': despesa.local or 'Despesa manual',
            'setor': despesa.obra.setor,
            'categoria': despesa.categoria,
            'fornecedor': despesa.fornecedor,
            'obra': despesa.obra,
            'valor': despesa.valor,
            'valor_formatado': valor_brl(despesa.valor),
            'status': despesa.status,
        })

    for compra in compras:
        itens = list(compra.itens.all())
        categorias = sorted({item.material.categoria for item in itens if item.material.categoria})
        descricao = ', '.join(item.material.nome for item in itens) or 'Compra'
        registros.append({
            'data': compra.data_compra,
            'data_exibicao': compra.data_compra.strftime('%d/%m/%Y'),
            'descricao': descricao,
            'setor': compra.obra.setor,
            'categoria': ', '.join(categorias) or 'Compra',
            'fornecedor': compra.fornecedor,
            'obra': compra.obra,
            'valor': compra.total,
            'valor_formatado': valor_brl(compra.total),
            'status': compra.status,
        })

    registros.sort(key=lambda registro: str(registro['data']))
    categorias_disponiveis = sorted({registro['categoria'] for registro in registros})

    busca = (request.GET.get('busca') or '').strip().lower()
    descricao_atual = (request.GET.get('descricao') or '').strip()
    setor_atual = request.GET.get('setor') or ''
    categoria_atual = (request.GET.get('categoria') or '').strip()
    fornecedor_atual = request.GET.get('fornecedor') or ''

    if busca:
        registros = [registro for registro in registros if busca in ' '.join([
            registro['descricao'], registro['categoria'],
            str(registro['fornecedor'] or ''), str(registro['obra']),
        ]).lower()]
    if descricao_atual:
        registros = [registro for registro in registros if descricao_atual.lower() in registro['descricao'].lower()]
    if setor_atual:
        registros = [registro for registro in registros if str(registro['setor'].pk) == setor_atual]
    if categoria_atual:
        registros = [registro for registro in registros if categoria_atual.lower() in registro['categoria'].lower()]
    if fornecedor_atual:
        registros = [registro for registro in registros if registro['fornecedor'] and str(registro['fornecedor'].pk) == fornecedor_atual]

    total_compras = sum((compra.total for compra in compras), Decimal('0.00'))
    total_despesas = sum((despesa.valor for despesa in despesas), Decimal('0.00'))
    orcamento_base = calcular_orcamento_base()
    orcamento_total = configuracao.orcamento_total if configuracao else orcamento_base
    total_gasto = calcular_total_gasto_orcamentos()

    context = {
        'registros': registros,
        'orcamento_total_formatado': valor_brl(orcamento_total),
        'total_gasto_formatado': valor_brl(total_gasto),
        'saldo_formatado': valor_brl(orcamento_total - total_gasto),
        'setores': Setor.objects.filter(ativo=True),
        'categorias': categorias_disponiveis,
        'fornecedores': Fornecedor.objects.filter(ativo=True),
        'busca': request.GET.get('busca', ''),
        'descricao_atual': descricao_atual,
        'setor_atual': setor_atual,
        'categoria_atual': categoria_atual,
        'fornecedor_atual': fornecedor_atual,
    }
    
    return render(
        request,'core/financeiro.html',context
    )
    
    
        
        

@login_required
@exigir_perfis('administrador', 'financeiro')
def nova_despesa(request):
    # Registra uma despesa manual vinculada à obra e ao fornecedor escolhidos.
    if request.method == 'POST':
        form = DespesaForm(
            request.POST
        )
        
        if form.is_valid():
            despesa = form.save()
            
            messages.success(
                request,
                'Despesa cadastrada com sucesso.'
            )
            
            return redirect('financeiro')
    else:
        form = DespesaForm()
    return render(
        request,
        'core/nova_despesa.html',
        {'form': form}
    )
    

@login_required
@exigir_perfis('administrador', 'financeiro')
def relatorios(request):
    # Prepara filtros e dados disponíveis para os relatórios do sistema.
    form = RelatorioForm(request.GET or None)
    form.fields['obra'].queryset = obras_permitidas(request.user)
    form.fields['setor'].queryset = _setores_visiveis(request.user)
    usuarios = (
        User.objects.select_related('perfil_sigo').order_by('first_name', 'username')
        if usuario_administrador(request.user) else User.objects.none()
    )
    
    context = {
        'form': form,
        'obras': obras_permitidas(request.user),
        'obras_dados': list(obras_permitidas(request.user).values(
            'pk', 'setor_id', 'data_inicio', 'data_fim'
        )),
        'setores': Setor.objects.filter(
            ativo = True
        ),
        'usuarios': usuarios,
        'is_admin': usuario_administrador(request.user),
    }
    
    return render(
        request,
        'core/relatorios.html',
        context
    )



@login_required
@exigir_perfis('administrador', 'financeiro')
def gerar_relatorio_pdf(request):
    # Gera um relatório PDF a partir dos filtros autorizados.
    form = RelatorioForm(request.GET or request.POST)
    form.fields['obra'].queryset = obras_permitidas(request.user)
    form.fields['setor'].queryset = _setores_visiveis(request.user)
    if not form.is_valid():
        context = {
            'form': form,
            'obras': obras_permitidas(request.user),
            'obras_dados': list(obras_permitidas(request.user).values(
                'pk', 'setor_id', 'data_inicio', 'data_fim'
            )),
            'setores': Setor.objects.filter(ativo=True),
            'usuarios': (
                User.objects.select_related('perfil_sigo').order_by('first_name', 'username')
                if usuario_administrador(request.user) else User.objects.none()
            ),
            'is_admin': usuario_administrador(request.user),
        }
        return render(request, 'core/relatorios.html', context, status=400)

    obra = form.cleaned_data.get('obra')
    setor = form.cleaned_data.get('setor')
    data_inicio = form.cleaned_data.get('data_inicio')
    data_fim = form.cleaned_data.get('data_fim')

    if obra:
        # O filtro da obra define o escopo dos dados; os demais filtros o refinam.
        setor = obra.setor
        data_inicio = data_inicio or obra.data_inicio
        data_fim = data_fim or obra.data_fim

    obras = obras_permitidas(request.user).select_related('setor').all()
    despesas = Despesa.objects.filter(compra__isnull=True).select_related('obra').all()
    compras = Compra.objects.select_related(
        'obra', 'fornecedor'
    ).prefetch_related('itens__material').all()
    movimentacoes = MovimentacaoMaterial.objects.select_related('material', 'obra').all()

    if obra:
        obras = obras.filter(pk=obra.pk)
        despesas = despesas.filter(obra=obra)
        compras = compras.filter(obra=obra)
        movimentacoes = movimentacoes.filter(obra=obra)

    if setor:
        obras = obras.filter(setor=setor)
        despesas = despesas.filter(obra__setor=setor)
        compras = compras.filter(obra__setor=setor)
        movimentacoes = movimentacoes.filter(obra__setor=setor)

    if data_inicio:
        despesas = despesas.filter(data__gte=data_inicio.isoformat())
        compras = compras.filter(data_compra__gte=data_inicio)
        movimentacoes = movimentacoes.filter(data__gte=data_inicio)

    if data_fim:
        despesas = despesas.filter(data__lte=data_fim.isoformat())
        compras = compras.filter(data_compra__lte=data_fim)
        movimentacoes = movimentacoes.filter(data__lte=data_fim)

    opcoes = {
        'resumo_financeiro': form.cleaned_data.get('resumo_financeiro'),
        'compras_fornecedores': form.cleaned_data.get('compras_fornecedores'),
        'materias_saldo': form.cleaned_data.get('materias_saldo'),
        'etapas_progresso': form.cleaned_data.get('etapas_progresso'),
    }
    if not any(opcoes.values()):
        opcoes['resumo_financeiro'] = True

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="relatorio_sigo.pdf"'
    pdf = canvas.Canvas(response, pagesize=A4)
    largura, altura = A4
    margem = 42
    azul = HexColor('#123f6d')
    azul_claro = HexColor('#eaf1f7')
    laranja = HexColor('#ffb52e')
    cinza = HexColor('#5f6b75')
    linha_cinza = HexColor('#d9e0e5')
    y = altura - 42
    pagina = 1

    filtros = []
    if obra:
        filtros.append(f'Obra: {obra.nome}')
    if setor:
        filtros.append(f'Setor: {setor.nome}')
    if data_inicio:
        filtros.append(f'A partir de: {data_inicio.strftime("%d/%m/%Y")}')
    if data_fim:
        filtros.append(f'Ate: {data_fim.strftime("%d/%m/%Y")}')
    filtro_texto = ', '.join(filtros) if filtros else 'Todos os registros'

    def rodape():
        pdf.setStrokeColor(linha_cinza)
        pdf.line(margem, 29, largura - margem, 29)
        pdf.setFillColor(cinza)
        pdf.setFont('Helvetica', 7)
        pdf.drawString(margem, 17, 'SIGO - Sistema Integrado de Gestao de Obras')
        pdf.drawRightString(largura - margem, 17, f'Pagina {pagina}')

    def cabecalho():
        nonlocal y
        pdf.setFillColor(azul)
        pdf.rect(0, altura - 92, largura, 92, fill=1, stroke=0)
        pdf.setFillColor(laranja)
        pdf.roundRect(margem, altura - 71, 39, 30, 4, fill=1, stroke=0)
        pdf.setFillColor(azul)
        pdf.setFont('Helvetica-Bold', 10)
        pdf.drawCentredString(margem + 19.5, altura - 59, 'SIGO')
        pdf.setFillColor(white)
        pdf.setFont('Helvetica-Bold', 21)
        pdf.drawString(margem + 52, altura - 52, 'Relatorio de gestao')
        pdf.setFont('Helvetica', 8)
        pdf.drawString(margem + 53, altura - 68, 'Obras, compras, materiais e desempenho operacional')
        pdf.setFont('Helvetica', 8)
        pdf.drawRightString(largura - margem, altura - 52, date.today().strftime('%d/%m/%Y'))
        y = altura - 119

    def nova_pagina():
        nonlocal y, pagina
        rodape()
        pdf.showPage()
        pagina += 1
        cabecalho()

    def garantir_espaco(necessario=35):
        if y - necessario < 48:
            nova_pagina()

    def texto(texto, tamanho=9, cor=cinza, negrito=False, x=margem):
        nonlocal y
        garantir_espaco(tamanho + 12)
        pdf.setFillColor(cor)
        pdf.setFont('Helvetica-Bold' if negrito else 'Helvetica', tamanho)
        pdf.drawString(x, y, str(texto)[:115])
        y -= tamanho + 7

    def titulo_secao(titulo, subtitulo=''):
        nonlocal y
        garantir_espaco(42)
        y -= 7
        pdf.setFillColor(azul)
        pdf.setFont('Helvetica-Bold', 13)
        pdf.drawString(margem, y, titulo)
        pdf.setStrokeColor(laranja)
        pdf.setLineWidth(2)
        pdf.line(margem, y - 6, margem + 34, y - 6)
        y -= 19
        if subtitulo:
            texto(subtitulo, tamanho=8)

    def tabela(cabecalhos, linhas, larguras):
        nonlocal y
        tamanho_fonte = 8
        altura_texto = 10
        linhas_cabecalho = [
            simpleSplit(str(cabecalho), 'Helvetica-Bold', tamanho_fonte, largura_coluna - 12)
            for cabecalho, largura_coluna in zip(cabecalhos, larguras)
        ]
        altura_cabecalho = max(22, max(len(linhas) for linhas in linhas_cabecalho) * altura_texto + 8)

        def desenhar_cabecalho():
            nonlocal y
            pdf.setFillColor(azul)
            pdf.roundRect(
                margem, y - altura_cabecalho + 2, sum(larguras), altura_cabecalho,
                4, fill=1, stroke=0
            )
            pdf.setFillColor(white)
            pdf.setFont('Helvetica-Bold', tamanho_fonte)
            x = margem
            for linhas_coluna, largura_coluna in zip(linhas_cabecalho, larguras):
                for indice, linha in enumerate(linhas_coluna):
                    pdf.drawString(x + 6, y - 8 - indice * altura_texto, linha)
                x += largura_coluna
            y -= altura_cabecalho

        garantir_espaco(altura_cabecalho + 22)
        desenhar_cabecalho()
        for indice, valores in enumerate(linhas):
            valores_quebrados = [
                simpleSplit(str(valor), 'Helvetica', tamanho_fonte, largura_coluna - 12)
                for valor, largura_coluna in zip(valores, larguras)
            ]
            altura_linha = max(22, max(len(linhas_coluna) for linhas_coluna in valores_quebrados) * altura_texto + 10)
            if y - altura_linha < 48:
                nova_pagina()
                desenhar_cabecalho()
            x = margem
            if indice % 2 == 0:
                pdf.setFillColor(HexColor('#f4f7f9'))
                pdf.rect(margem, y - altura_linha, sum(larguras), altura_linha, fill=1, stroke=0)
            pdf.setFillColor(cinza)
            pdf.setFont('Helvetica', tamanho_fonte)
            for linhas_coluna, largura_coluna in zip(valores_quebrados, larguras):
                for linha_indice, linha in enumerate(linhas_coluna):
                    pdf.drawString(x + 6, y - 10 - linha_indice * altura_texto, linha)
                x += largura_coluna
            y -= altura_linha
        pdf.setStrokeColor(linha_cinza)
        pdf.line(margem, y + 3, margem + sum(larguras), y + 3)
        y -= 9

    cabecalho()
    texto('Relatorio personalizado', tamanho=10, cor=azul, negrito=True)
    texto(f'Filtros aplicados: {filtro_texto}', tamanho=8)

    total_orcamento = sum(
        (getattr(item, 'orcamento', Decimal('0.00')) or Decimal('0.00') for item in obras),
        Decimal('0.00')
    )
    total_despesas = sum((item.valor for item in despesas), Decimal('0.00'))
    total_compras = sum((item.total for item in compras), Decimal('0.00'))

    if opcoes['resumo_financeiro']:
        garantir_espaco(80)
        titulo_secao('Resumo financeiro', 'Visao consolidada dos valores encontrados')
        cards = [
            ('ORCAMENTO', valor_brl(total_orcamento), azul),
            ('DESPESAS', valor_brl(total_despesas), HexColor('#b74b45')),
            ('COMPRAS', valor_brl(total_compras), HexColor('#3d8061')),
            ('SALDO', valor_brl(total_orcamento - total_despesas - total_compras), laranja),
        ]
        largura_card = (largura - (2 * margem) - 24) / 4
        for indice, (rotulo, valor, cor) in enumerate(cards):
            x = margem + indice * (largura_card + 8)
            pdf.setFillColor(azul_claro if indice != 3 else HexColor('#fff4d8'))
            pdf.roundRect(x, y - 47, largura_card, 47, 6, fill=1, stroke=0)
            pdf.setFillColor(cor)
            pdf.setFont('Helvetica-Bold', 7)
            pdf.drawString(x + 8, y - 14, rotulo)
            pdf.setFont('Helvetica-Bold', 10)
            pdf.drawString(x + 8, y - 33, valor)
        y -= 66

        linhas_despesas = [
            (
                item.data,
                item.categoria,
                item.fornecedor.nome if item.fornecedor else '-',
                item.local or '-',
                valor_brl(item.valor),
                item.get_status_display(),
            )
            for item in despesas
        ]
        titulo_secao('Despesas registradas', 'Despesas da obra no periodo selecionado')
        tabela(
            ['Data', 'Categoria', 'Fornecedor', 'Local', 'Valor', 'Status'],
            linhas_despesas or [('-', 'Nenhuma despesa encontrada', '-', '-', '-', '-')],
            [58, 92, 105, 100, 82, 74],
        )

    if opcoes['etapas_progresso']:
        titulo_secao('Etapas e progresso', 'Acompanhamento das obras selecionadas')
        linhas = [
            (
                item.nome,
                item.setor.nome,
                item.get_status_display(),
                f'{item.progresso}%',
                item.data_inicio.strftime('%d/%m/%Y'),
                item.data_fim.strftime('%d/%m/%Y'),
                item.responsavel,
                valor_brl(item.orcamento),
            )
            for item in obras
        ]
        tabela(
            ['Obra', 'Setor', 'Status', '%', 'Inicio', 'Fim', 'Responsavel', 'Orcamento'],
            linhas or [('-', 'Nenhuma obra encontrada', '-', '-', '-', '-', '-', '-')],
            [98, 60, 53, 40, 50, 50, 80, 80],
        )

    if opcoes['compras_fornecedores']:
        titulo_secao('Compras e fornecedores', 'Movimentacoes de compra no periodo filtrado')
        linhas = []
        for compra in compras:
            itens = list(compra.itens.all())
            if itens:
                linhas.extend(
                    (
                        f'#{compra.pk}',
                        compra.data_compra.strftime('%d/%m/%Y'),
                        compra.fornecedor.nome,
                        item.material.nome,
                        str(item.quantidade),
                        valor_brl(item.subtotal),
                    )
                    for item in itens
                )
            else:
                linhas.append((
                    f'#{compra.pk}',
                    compra.data_compra.strftime('%d/%m/%Y'),
                    compra.fornecedor.nome,
                    'Sem itens',
                    '-',
                    valor_brl(compra.total),
                ))
        tabela(
            ['Compra', 'Data', 'Fornecedor', 'Material', 'Qtd.', 'Subtotal'],
            linhas or [('-', '-', 'Nenhuma compra encontrada', '-', '-', '-')],
            [45, 58, 105, 145, 58, 100],
        )

    if opcoes['materias_saldo']:
        titulo_secao('Materiais e movimentacoes', 'Utilizacoes e perdas registradas')
        linhas = [
            (
                item.data.strftime('%d/%m/%Y'),
                item.material.nome,
                item.get_tipo_display(),
                str(item.quantidade),
                valor_brl(Decimal(str(item.material.valor or 0))),
                valor_brl(Decimal(str(item.material.valor or 0)) * item.quantidade),
            )
            for item in movimentacoes
        ]
        tabela(
            ['Data', 'Material', 'Tipo', 'Qtd.', 'Valor unitario', 'Valor movimentado'],
            linhas or [('-', 'Nenhuma movimentacao encontrada', '-', '-', '-', '-')],
            [55, 115, 80, 55, 95, 111],
        )

    rodape()
    pdf.save()
    return response


# Administração dos usuários e dos perfis de acesso.
@login_required
@exigir_perfis('administrador')
def usuarios(request):
    queryset = User.objects.select_related('perfil_sigo').order_by('-date_joined', 'first_name', 'username')

    busca = request.GET.get('busca', '')

    if busca:
        queryset = queryset.filter(
            username__icontains=busca
        ) | queryset.filter(
            first_name__icontains=busca
        ) | queryset.filter(
            last_name__icontains=busca
        )

    usuarios_rows = []
    for usuario in queryset.distinct():
        perfil = getattr(usuario, 'perfil_sigo', None)
        usuarios_rows.append({
            'user': usuario,
            'telefone': perfil.telefone if perfil and perfil.telefone else '—',
            'perfil': perfil.get_perfil_display() if perfil else 'Consulta',
            'ativo': usuario.is_active,
            'data_entrada': usuario.date_joined.strftime('%d/%m/%Y') if usuario.date_joined else '—',
        })

    context = {
        'usuarios': queryset,
        'usuarios_rows': usuarios_rows,
        'busca': busca,
        'is_admin': usuario_administrador(request.user),
    }
    return render(request, 'core/usuarios.html', context)
       
       
       

@login_required
@exigir_perfis('administrador')
def novo_usuario(request):
    if request.method == 'POST':
        form = UsuarioForm(request.POST)
        if form.is_valid():
            form.save()
            
            messages.success(request,'Usuario cadastrado com sucesso')
            
            return redirect('usuarios')
    else:
        form = UsuarioForm()

    return render(request, 'core/novo_usuario.html', {'form': form})



@login_required
@exigir_perfis('administrador')
def editar_usuario(request, user_id):
    usuario = get_object_or_404(User, pk=user_id)
    if request.method == 'POST':
        form = UsuarioForm(request.POST, usuario=usuario)
        if form.is_valid():
            form.save()
            messages.success(request, 'Usuario atualizado com sucesso.')
            return redirect('usuarios')
    else:
        form = UsuarioForm(usuario=usuario)

    return render(request, 'core/editar_usuario.html', {'form': form, 'Usuario': usuario})
        
   
        
# Impede que o usuário remova a própria conta.
@login_required
@exigir_perfis('administrador')
@require_POST
def excluir_usuario(request, user_id):
    usuario = get_object_or_404(User, pk=user_id)

    if usuario == request.user:
        messages.error(request, "Você não pode excluir o próprio usuário.")
        return redirect('usuarios')

    try:
        with transaction.atomic():
            usuario.delete()
    except IntegrityError:
        logger.exception(
            'Não foi possível excluir o usuário %s por causa de registros vinculados.',
            usuario.pk,
        )
        messages.error(
            request,
            'Não foi possível excluir o usuário porque existem registros vinculados a ele.',
        )
        return redirect('usuarios')

    messages.success(request, 'Usuário excluido com sucesso.')
    return redirect('usuarios')
    
    
    

# Recebe mensagens enviadas pelo formulário público de contato.
@login_required
def contato(request):
    if request.method == 'POST':
        form = ContatoForm(request.POST)
        if form.is_valid():
            contato_enviado = form.save()
            send_mail(
                subject=f'Novo contato SIGO: {contato_enviado.get_assunto_display()}',
                message=(
                    f'Nome: {contato_enviado.nome}\n'
                    f'E-mail: {contato_enviado.email}\n\n'
                    f'{contato_enviado.mensagem}'
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[settings.CONTACT_EMAIL],
                fail_silently=True,
            )
            messages.success(request,'Mensagem enviada com sucesso')
            return redirect('contato')
    else:
        form = ContatoForm()

    is_admin = usuario_administrador(request.user)

    context = {
        'form': form,
        'is_admin': is_admin,
        'contatos': Contato.objects.all()[:10] if is_admin else [],
    }
    return render(request, 'core/contato.html', context)
      

@require_POST
def sair(request):
    logout(request)
    return redirect('login')


# Processa uma pergunta mantendo a memória isolada por usuário e conversa.
@login_required
@require_POST
@exigir_perfis('administrador', 'financeiro', 'gestor', 'responsavel', 'consulta')
@etapa('chat')
def assistente_chat(request):
    tamanho_corpo = request.META.get('CONTENT_LENGTH', '')
    if tamanho_corpo.isdigit() and int(tamanho_corpo) > 4096:
        return JsonResponse({'erro': 'A pergunta deve ter no máximo 500 caracteres.'}, status=413)

    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({'erro': 'Não foi possível ler sua mensagem.'}, status=400)

    pergunta = payload.get('pergunta') if isinstance(payload, dict) else None
    if not isinstance(pergunta, str):
        return JsonResponse({'erro': 'Escreva uma pergunta para o assistente.'}, status=400)

    pergunta = pergunta.strip()
    if not pergunta:
        return JsonResponse({'erro': 'Escreva uma pergunta para o assistente.'}, status=400)
    if len(pergunta) > 500:
        return JsonResponse({'erro': 'A pergunta deve ter no máximo 500 caracteres.'}, status=400)

    from .memoria_ia import carregar_conversa, salvar_conversa
    conversa = payload.get('conversa', 'principal')
    if not isinstance(conversa, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', conversa):
        return JsonResponse({'erro': 'Conversa inválida.'}, status=400)
    try:
        historico, chave = carregar_conversa(request, conversa)
        resposta = responder_pergunta_sigo(pergunta, request.user, historico=historico)
        if not isinstance(resposta, str) or not resposta.strip():
            raise ValueError('O assistente retornou uma resposta vazia.')
        salvar_conversa(request, chave, historico, pergunta, resposta)
    except Exception as exc:
        # Registra somente a classificação, sem incluir a mensagem da exceção.
        from .diagnostico_ia import classificar
        registrar('resposta_indisponivel', etapa='chat', categoria=classificar(exc),
                  excecao=type(exc).__name__, nivel=logging.ERROR)
        return JsonResponse(
            {
                'erro': (
                    'A IA está indisponível neste momento. Perguntas sobre materiais em falta, '
                    'obras em andamento, gastos deste mês e fornecedores cadastrados podem ser '
                    'respondidas diretamente pelo SIGO.'
                )
            },
            status=503,
        )

    return JsonResponse({'resposta': resposta.strip()})