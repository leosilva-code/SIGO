# Permissões e escopo de dados por perfil do usuário.
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.db.models import QuerySet

from .models import Obra, PerfilUsuario


def perfil_do_usuario(user):
    # Superusuários têm acesso administrativo e perfis comuns vêm do cadastro.
    if not user.is_authenticated:
        return None
    if user.is_superuser:
        return 'administrador'
    try:
        return user.perfil_sigo.perfil
    except PerfilUsuario.DoesNotExist:
        return None


def usuario_administrador(user):
    # Verifica o perfil administrativo usado pelas regras internas do sistema.
    return perfil_do_usuario(user) == 'administrador'


def usuario_financeiro(user):
    # Administradores também possuem acesso às funcionalidades financeiras.
    return perfil_do_usuario(user) in {'administrador', 'financeiro'}


def usuario_pode_gerenciar_obras(user):
    # Apenas administradores e gestores podem manter o cadastro de obras.
    return perfil_do_usuario(user) in {'administrador', 'gestor'}


def usuario_pode_movimentar_material(user):
    # Responsáveis operacionais podem registrar movimentações autorizadas.
    return perfil_do_usuario(user) in {'administrador', 'gestor', 'responsavel'}


def obras_permitidas(user) -> QuerySet[Obra]:
    # Limita obras visíveis conforme o perfil e o setor do usuário.
    perfil = perfil_do_usuario(user)
    if perfil in {'administrador', 'financeiro'}:
        return Obra.objects.all()
    try:
        perfil_usuario = user.perfil_sigo
    except (AttributeError, PerfilUsuario.DoesNotExist):
        return Obra.objects.none()

    if perfil == 'responsavel':
        obras_autorizadas = perfil_usuario.obras_autorizadas.all()
        if perfil_usuario.setor_id:
            return obras_autorizadas.filter(setor_id=perfil_usuario.setor_id)
        return obras_autorizadas
    if perfil == 'consulta':
        return Obra.objects.all()
    if perfil == 'gestor' and perfil_usuario.setor_id:
        return Obra.objects.filter(setor_id=perfil_usuario.setor_id)
    return Obra.objects.none()


def exigir_perfis(*perfis_permitidos):
    # Decorator usado pelas views para bloquear perfis não autorizados.
    def decorator(view):
        @wraps(view)
        def verificar(request, *args, **kwargs):
            if perfil_do_usuario(request.user) not in perfis_permitidos:
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return verificar
    return decorator


def usuario_tem_acesso_obra(user, obra):
    # Confere o acesso completo às regras de escopo antes de abrir uma obra.
    return obras_permitidas(user).filter(pk=obra.pk).exists()


def siga_permissoes(request):
    # Disponibiliza flags de perfil aos templates e à interface do sistema.
    perfil = perfil_do_usuario(request.user)
    nomes_perfis = {
        'administrador': 'Administrador',
        'financeiro': 'Financeiro',
        'gestor': 'Gestor',
        'responsavel': 'Responsável',
        'consulta': 'Consulta',
    }
    return {
        'sigo_perfil': perfil,
        'sigo_perfil_display': nomes_perfis.get(perfil, 'Sem perfil'),
        'sigo_admin': perfil == 'administrador',
        'sigo_financeiro': perfil in {'administrador', 'financeiro'},
        'sigo_gestor': perfil == 'gestor',
        'sigo_responsavel': perfil == 'responsavel',
        'sigo_consulta': perfil == 'consulta',
        'sigo_assistente': (
            request.user.is_authenticated
            and perfil in {
                'administrador',
                'financeiro',
                'gestor',
                'responsavel',
                'consulta',
            }
        ),
    }
