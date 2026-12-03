import hashlib
import json
import time
from .diagnostico_ia import etapa
from .permissions import obras_permitidas, perfil_do_usuario

@etapa('memoria_carregar')
def carregar_conversa(request, conversa):
    user = request.user
    assinatura = hashlib.sha256(json.dumps([
        user.pk, perfil_do_usuario(user), user.is_active,
        list(obras_permitidas(user).order_by('pk').values_list('pk', flat=True)),
    ]).encode()).hexdigest()
    chave = str(user.pk) + ':' + conversa
    agora = time.time()
    conversas = request.session.get('sigo_ia', {})
    conversas = {k: v for k, v in conversas.items()
                 if k.startswith(str(user.pk) + ':') and agora - v.get('em', 0) < 1800
                 and v.get('assinatura') == assinatura}
    anterior = conversas.get(chave, {}).get('mensagens', [])
    conversas[chave] = {'assinatura': assinatura, 'em': agora, 'mensagens': anterior}
    request.session['sigo_ia'] = dict(sorted(conversas.items(), key=lambda kv: kv[1]['em'])[-5:])
    return anterior, chave

@etapa('memoria_salvar')
def salvar_conversa(request, chave, historico, pergunta, resposta):
    mensagens = (historico + [{'role': 'user', 'content': pergunta},
                             {'role': 'assistant', 'content': resposta[:1200]}])[-12:]
    while sum(len(m['content']) for m in mensagens) > 8000:
        mensagens = mensagens[2:]
    conversas = request.session['sigo_ia']
    conversas[chave]['mensagens'] = mensagens
    conversas[chave]['em'] = time.time()
    request.session['sigo_ia'] = conversas
