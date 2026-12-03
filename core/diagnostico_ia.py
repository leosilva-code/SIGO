"""Registra metadados operacionais da IA sem conteúdo nem credenciais."""
import json
import logging
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from openai import APIConnectionError, APIResponseValidationError, APIStatusError, APITimeoutError

logger = logging.getLogger('core.ia.diagnostico')
_trace = ContextVar('sigo_ia_trace', default=None)


class FalhaIA(RuntimeError):
    # Exceção operacional da IA com categoria e status HTTP opcionais.
    def __init__(self, categoria, mensagem, status=None):
        super().__init__(mensagem)
        self.categoria = categoria
        self.status_code = status


def categoria_http(status):
    # Traduz o status HTTP do provedor em uma categoria de diagnóstico.
    if status == 401:
        return 'openrouter_authentication'
    if status == 402:
        return 'openrouter_payment_or_budget'
    if status == 429:
        return 'openrouter_rate_limit'
    if status == 408:
        return 'openrouter_timeout'
    if status in {400, 404, 422}:
        return 'openrouter_request_or_model'
    if status == 403:
        return 'openrouter_forbidden'
    if 500 <= status <= 599:
        return 'openrouter_server_error'
    return 'openrouter_http_error'


def classificar(exc):
    # Identifica a origem da falha sem expor mensagens ou dados sensíveis.
    if isinstance(exc, FalhaIA):
        return exc.categoria
    if isinstance(exc, (APITimeoutError, TimeoutError)):
        return 'openrouter_timeout'
    if isinstance(exc, APIResponseValidationError):
        return 'openrouter_response_incompatible'
    if isinstance(exc, APIStatusError):
        return categoria_http(exc.status_code)
    if isinstance(exc, (APIConnectionError, ConnectionError)):
        return 'openrouter_connection'
    if isinstance(exc, DatabaseError):
        return 'database_error'
    if isinstance(exc, (PermissionError, PermissionDenied)):
        return 'local_permission'
    if isinstance(exc, json.JSONDecodeError):
        return 'invalid_json'
    if isinstance(exc, (ValueError, TypeError)):
        return 'invalid_arguments'
    return 'unexpected_error'


def registrar(evento, *, nivel=logging.INFO, **metadados):
    # Campos sensíveis não são aceitos nos metadados.
    permitidos = {'etapa', 'categoria', 'excecao', 'http_status', 'duracao_ms',
                  'rodada', 'recurso', 'caracteres', 'finish_reason', 'configurada',
                  'retry_after_s', 'arquivo', 'linha', 'formato', 'itens',
                  'consultas', 'fallback', 'model', 'timeout_s', 'max_retries'}
    payload = {'evento': evento, 'trace': _trace.get()}
    payload.update({k: v for k, v in metadados.items()
                    if k in permitidos and (v is None or type(v) in {str, int, bool})})
    logger.log(nivel, json.dumps(payload, ensure_ascii=True))


@contextmanager
def etapa(nome):
    # Mantém o mesmo identificador de rastreamento durante uma operação.
    token = _trace.set(uuid.uuid4().hex) if _trace.get() is None else None
    inicio = time.monotonic()
    registrar('inicio', etapa=nome)
    try:
        yield
    except Exception as exc:
        dados = {'etapa': nome, 'categoria': classificar(exc),
                 'excecao': type(exc).__name__,
                 'duracao_ms': int((time.monotonic() - inicio) * 1000)}
        status = getattr(exc, 'status_code', None)
        if type(status) is int and 100 <= status <= 599:
            dados['http_status'] = status
        if isinstance(exc, APIStatusError):
            retry = exc.response.headers.get('retry-after', '')
            if isinstance(retry, str) and retry.isascii() and retry.isdigit() and len(retry) <= 6:
                dados['retry_after_s'] = min(int(retry), 86400)
        tb = exc.__traceback__
        while tb:
            arquivo = Path(tb.tb_frame.f_code.co_filename).name
            if arquivo in {'ia.py', 'assistente.py', 'memoria_ia.py', 'views.py'}:
                dados.update(arquivo=arquivo, linha=tb.tb_lineno)
            tb = tb.tb_next
        # Não registrar detalhes da exceção, requisição ou resposta.
        registrar('falha', nivel=logging.ERROR, **dados)
        raise
    else:
        registrar('sucesso', etapa=nome, duracao_ms=int((time.monotonic() - inicio) * 1000))
    finally:
        if token is not None:
            _trace.reset(token)
