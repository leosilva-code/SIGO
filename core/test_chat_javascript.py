"""Testes do chat em navegador headless, sem chamadas externas."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from django.conf import settings
from django.test import SimpleTestCase


def navegador_disponivel():
    # Procura um navegador instalado antes de executar os testes headless.
    for nome in ('msedge', 'chromium', 'chromium-browser', 'google-chrome'):
        encontrado = shutil.which(nome)
        if encontrado:
            return encontrado
    for caminho in (
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
    ):
        if Path(caminho).is_file():
            return caminho
    return None


BROWSER = navegador_disponivel()

# O código real de app.js é executado em cada iframe, com DOM real e fetch simulado.
SETUP = r"""
const failures = [];
window.addEventListener('error', (event) => failures.push(event.message));
window.addEventListener('unhandledrejection', (event) => failures.push(String(event.reason)));
const assert = (condition, text) => { if (!condition) throw new Error(text); };
let secureCounter = 0;
let uuidCalls = 0;
let randomCalls = 0;
const randomValues = function(bytes) {
    assert(this === window.crypto, 'getRandomValues perdeu seu contexto');
    randomCalls++;
    bytes.fill(++secureCounter);
    return bytes;
};
let cryptoMock;
if (scenario === 'uuid') {
    cryptoMock = {
        randomUUID() { uuidCalls++; return 'native-' + (++secureCounter); },
        getRandomValues: randomValues,
    };
} else if (scenario === 'random-values' || scenario === 'no-animations' || scenario === 'storage-blocked') {
    cryptoMock = {getRandomValues: randomValues};
} else if (scenario === 'uuid-not-function') {
    cryptoMock = {randomUUID: true, getRandomValues: randomValues};
} else if (scenario === 'uuid-throws') {
    cryptoMock = {randomUUID() { throw new Error('blocked'); }, getRandomValues: randomValues};
} else if (scenario === 'crypto-throws') {
    cryptoMock = {
        randomUUID() { throw new Error('blocked'); },
        getRandomValues() { throw new Error('blocked'); },
    };
}
Object.defineProperty(window, 'crypto', {configurable: true, value: cryptoMock});
if (scenario === 'no-crypto' || scenario === 'crypto-throws') {
    Date.now = () => 0;
    Math.random = () => 0;
}
Object.defineProperty(window, 'matchMedia', {
    configurable: true, value: scenario === 'no-animations' ? undefined : () => ({matches: true}),
});
if (scenario === 'no-animations') {
    Element.prototype.animate = undefined;
    Element.prototype.getAnimations = undefined;
}
if (scenario === 'storage-blocked') {
    Object.defineProperty(window, 'localStorage', {configurable: true, value: {
        getItem() { throw new Error('blocked'); },
        setItem() { throw new Error('blocked'); },
    }});
}
const calls = [];
let fetchMode = 'ok';
let releaseFetch;
window.fetch = async (url, options) => {
    calls.push({url, options, body: JSON.parse(options.body)});
    if (fetchMode === 'network') throw new Error('offline');
    if (fetchMode === 'pending') {
        await new Promise(resolve => { releaseFetch = resolve; });
    }
    return {
        ok: fetchMode !== 'http-error',
        json: async () => {
            if (fetchMode === 'bad-json') throw new SyntaxError('invalid JSON');
            return fetchMode === 'http-error' ? {erro: 'Falha simulada.'} : {resposta: 'Resposta simulada.'};
        },
    };
};
"""

RUN = r"""
window.addEventListener('DOMContentLoaded', async () => {
    try {
        if (scenario === 'no-chat') {
            assert(failures.length === 0, 'Falha sem DOM do chat');
            parent.postMessage({scenario, ok: true}, '*');
            return;
        }
        const panel = document.getElementById('chat-painel');
        const open = document.querySelector('.chat-abrir');
        const close = document.querySelector('.chat-fechar');
        const form = document.getElementById('chat-formulario');
        const input = document.getElementById('chat-entrada');
        const sendButton = form.querySelector('button[type="submit"]');
        const messages = document.getElementById('chat-mensagens');
        assert(!document.getElementById('chat-nova-conversa'), 'Botão Nova conversa ainda existe');
        const tick = () => new Promise(resolve => setTimeout(resolve, 0));
        const submit = async text => {
            input.value = text;
            const event = new Event('submit', {bubbles: true, cancelable: true});
            form.dispatchEvent(event);
            assert(event.defaultPrevented, 'Envio padrão não foi bloqueado: risco de recarregar a página');
            await tick();
        };
        open.click();
        assert(!panel.hidden, 'Painel não abriu');
        await submit('quero saber sobre os gastos');
        assert(calls.length === 1, 'Chat não inicializou o envio');
        const initial = calls[0].body.conversa;
        assert(/^[a-zA-Z0-9_-]{1,64}$/.test(initial), 'Identificador incompatível com backend');
        assert(calls[0].body.pergunta === 'quero saber sobre os gastos', 'Pergunta alterada');
        assert(calls[0].options.headers['X-CSRFToken'] === 'test-csrf', 'CSRF não preservado');
        assert(calls[0].options.credentials === 'same-origin', 'Sessão não preservada');
        assert(!panel.hidden && !sendButton.disabled && !input.disabled, 'Painel fechou ou ficou bloqueado');
        await submit('E o valor?');
        assert(calls[1].body.conversa === initial, 'Continuidade da conversa perdida');
        await submit('Como estão as coisas?');
        assert(calls[2].body.conversa === initial, 'O histórico não continuou sem o botão Nova conversa');
        for (const mode of ['network', 'http-error', 'bad-json']) {
            fetchMode = mode;
            await submit('Teste de falha');
            assert(!panel.hidden && !sendButton.disabled && !input.disabled, 'Falha de fetch fechou/bloqueou o chat');
        }
        fetchMode = 'pending';
        input.value = 'Consulta pendente';
        const event = new Event('submit', {bubbles: true, cancelable: true});
        form.dispatchEvent(event);
        assert(event.defaultPrevented && sendButton.disabled, 'Envio pendente não bloqueou o botão');
        releaseFetch();
        await tick();
        fetchMode = 'ok';
        await submit('Após consulta pendente');
        assert(calls[calls.length - 1].body.conversa === initial, 'Identificador mudou durante envio pendente');
        close.click();
        assert(panel.hidden, 'Fechar não funcionou');
        open.click();
        assert(!panel.hidden, 'Reabrir não funcionou');
        if (scenario === 'uuid') assert(uuidCalls > 0 && randomCalls === 0, 'randomUUID não teve preferência');
        if (['random-values', 'uuid-not-function', 'uuid-throws'].includes(scenario)) {
            assert(randomCalls > 0, 'getRandomValues não foi utilizado');
        }
        assert(failures.length === 0, 'Erros JavaScript: ' + failures.join('; '));
        parent.postMessage({scenario, ok: true}, '*');
    } catch (error) {
        parent.postMessage({scenario, ok: false, error: String(error)}, '*');
    }
});
"""

DOM = """
<button class="chat-abrir" type="button">Abrir</button>
<button class="chat-fechar" type="button">Fechar</button>
<div id="chat-painel" hidden>
<div id="chat-mensagens"></div>
<form id="chat-formulario" data-endpoint="/assistente/perguntar/">
<input name="csrfmiddlewaretoken" value="test-csrf">
<input id="chat-entrada"><button type="submit">Enviar</button>
</form></div>
"""


@unittest.skipUnless(BROWSER, 'Requer Edge/Chromium/Chrome para executar JavaScript real.')
class ChatJavaScriptTests(SimpleTestCase):
    # Valida o comportamento real de app.js em cenários de navegador.
    def test_chat_initializes_and_handles_all_identifier_fallbacks(self):
        source = (settings.BASE_DIR / 'core/static/js/app.js').read_text(encoding='utf-8')
        scenarios = ['uuid', 'random-values', 'no-crypto', 'uuid-not-function',
                     'uuid-throws', 'crypto-throws', 'no-animations', 'storage-blocked', 'no-chat']
        pages = []
        for scenario in scenarios:
            body = '' if scenario == 'no-chat' else DOM
            scripts = 'const scenario = ' + json.dumps(scenario) + ';\n' + SETUP + '\n' + source + '\n' + RUN
            pages.append('<!doctype html><meta charset="utf-8">' + body + '<script>' + scripts + '</script>')
        # O pai só conclui depois de receber os resultados de todos os iframes.
        document = """<!doctype html><meta charset="utf-8"><pre id="result">RUNNING</pre>
<script>
const pages = PAGES;
const results = [];
window.addEventListener('message', event => {
    if (!event.data || !event.data.scenario) return;
    results.push(event.data);
    if (results.length === pages.length) {
        document.getElementById('result').textContent =
            results.every(item => item.ok) ? 'PASS:9' : 'FAIL:' + JSON.stringify(results);
    }
});
pages.forEach(page => {
    const frame = document.createElement('iframe');
    frame.srcdoc = page;
    document.body.append(frame);
});
</script>""".replace('PAGES', json.dumps(pages).replace('</', '<\\/'))
        with tempfile.TemporaryDirectory(prefix='sigo-chat-test-') as directory:
            page = Path(directory) / 'chat.html'
            page.write_text(document, encoding='utf-8')
            result = subprocess.run([
                BROWSER, '--headless', '--disable-gpu', '--no-first-run',
                '--no-sandbox',
                '--no-default-browser-check', '--disable-background-networking',
                '--disable-component-update', '--disable-extensions',
                '--user-data-dir=' + str(Path(directory) / 'profile'),
                '--dump-dom', '--virtual-time-budget=10000', page.as_uri(),
            ], capture_output=True, encoding='utf-8', errors='replace', timeout=45,
               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertIn('>PASS:9</pre>', result.stdout, result.stdout[-6000:])
