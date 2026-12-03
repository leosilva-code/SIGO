document.addEventListener('DOMContentLoaded', () => {
	const formatarTelefone = (valor) => {
		const digitos = String(valor ?? '').replace(/\D/g, '').slice(0, 11);
		if (!digitos) {
			return '';
		}
		if (digitos.length <= 2) {
			return digitos.length === 2 ? `(${digitos})` : `(${digitos}`;
		}

		const ddd = digitos.slice(0, 2);
		const tamanhoPrefixo = digitos[2] === '9' ? 5 : 4;
		const prefixo = digitos.slice(2, 2 + tamanhoPrefixo);
		const sufixo = digitos.slice(2 + tamanhoPrefixo);
		return `(${ddd}) ${prefixo}${sufixo ? `-${sufixo}` : ''}`;
	};

	document.querySelectorAll('[data-mask="telefone-br"]').forEach((input) => {
		if (input.value) {
			input.value = formatarTelefone(input.value);
		}

		input.addEventListener('input', function () {
			const cursor = this.selectionStart ?? this.value.length;
			const digitosAntesDoCursor = this.value.slice(0, cursor).replace(/\D/g, '').length;
			const formatado = formatarTelefone(this.value);
			const totalDigitos = formatado.replace(/\D/g, '').length;
			this.value = formatado;

			let novaPosicao = 0;
			let digitosEncontrados = 0;
			while (novaPosicao < formatado.length && digitosEncontrados < digitosAntesDoCursor) {
				if (/\d/.test(formatado[novaPosicao])) {
					digitosEncontrados += 1;
				}
				novaPosicao += 1;
			}
			if (digitosAntesDoCursor >= totalDigitos) {
				novaPosicao = formatado.length;
			}
			this.setSelectionRange(novaPosicao, novaPosicao);
		});
	});

	const buscaForm = document.querySelector('.busca-global');
	const buscaInput = document.querySelector('#busca-global-input');
	const buscaSugestoes = document.querySelector('#busca-global-sugestoes');

	if (buscaForm && buscaInput && buscaSugestoes) {
		let temporizadorBusca;
		let requisicaoBusca;
		let indiceSugestaoAtiva = -1;

		const fecharSugestoes = () => {
			buscaSugestoes.hidden = true;
			buscaInput.setAttribute('aria-expanded', 'false');
			buscaInput.removeAttribute('aria-activedescendant');
			indiceSugestaoAtiva = -1;
		};

		const renderizarSugestoes = (resultados) => {
			buscaSugestoes.replaceChildren();
			indiceSugestaoAtiva = -1;

			if (!resultados.length) {
				const vazio = document.createElement('div');
				vazio.className = 'busca-sugestoes-vazio';
				vazio.textContent = 'Nenhum resultado encontrado.';
				buscaSugestoes.append(vazio);
			} else {
				resultados.forEach((resultado, indice) => {
					const opcao = document.createElement('a');
					opcao.className = 'busca-sugestao';
					opcao.href = resultado.url;
					opcao.id = `busca-sugestao-${indice}`;
					opcao.setAttribute('role', 'option');
					opcao.setAttribute('aria-selected', 'false');
					opcao.tabIndex = -1;

					const tipo = document.createElement('span');
					tipo.className = 'busca-sugestao-tipo';
					tipo.textContent = resultado.tipo;

					const textos = document.createElement('span');
					textos.className = 'busca-sugestao-textos';
					const nome = document.createElement('strong');
					nome.textContent = resultado.nome;
					const detalhe = document.createElement('small');
					detalhe.textContent = resultado.detalhe;
					textos.append(nome, detalhe);
					opcao.append(tipo, textos);
					buscaSugestoes.append(opcao);
				});
			}

			buscaSugestoes.hidden = false;
			buscaInput.setAttribute('aria-expanded', 'true');
		};

		const buscarSugestoes = async (termo) => {
			requisicaoBusca?.abort();
			requisicaoBusca = new AbortController();
			buscaInput.setAttribute('aria-busy', 'true');

			const url = new URL(buscaForm.action, window.location.origin);
			url.searchParams.set('q', termo);
			url.searchParams.set('sugestoes', '1');

			try {
				const resposta = await fetch(url, {
					headers: { Accept: 'application/json' },
					signal: requisicaoBusca.signal,
				});
				if (!resposta.ok) {
					throw new Error('Não foi possível carregar sugestões.');
				}

				const dados = await resposta.json();
				if (buscaInput.value.trim() === termo) {
					renderizarSugestoes(dados.resultados || []);
				}
			} catch (erro) {
				if (erro.name !== 'AbortError') {
					fecharSugestoes();
				}
			} finally {
				buscaInput.removeAttribute('aria-busy');
			}
		};

		const atualizarSugestaoAtiva = (opcoes, novoIndice) => {
			indiceSugestaoAtiva = (novoIndice + opcoes.length) % opcoes.length;
			opcoes.forEach((opcao, indice) => {
				opcao.setAttribute('aria-selected', String(indice === indiceSugestaoAtiva));
			});
			buscaInput.setAttribute('aria-activedescendant', opcoes[indiceSugestaoAtiva].id);
		};

		buscaInput.addEventListener('input', () => {
			window.clearTimeout(temporizadorBusca);
			requisicaoBusca?.abort();
			const termo = buscaInput.value.trim();
			if (termo.length < 2) {
				fecharSugestoes();
				return;
			}

			temporizadorBusca = window.setTimeout(() => buscarSugestoes(termo), 180);
		});

		buscaInput.addEventListener('keydown', (evento) => {
			const opcoes = [...buscaSugestoes.querySelectorAll('[role="option"]')];
			if (evento.key === 'ArrowDown' && opcoes.length) {
				evento.preventDefault();
				atualizarSugestaoAtiva(opcoes, indiceSugestaoAtiva + 1);
			} else if (evento.key === 'ArrowUp' && opcoes.length) {
				evento.preventDefault();
				atualizarSugestaoAtiva(opcoes, indiceSugestaoAtiva - 1);
			} else if (evento.key === 'Enter' && indiceSugestaoAtiva >= 0) {
				evento.preventDefault();
				window.location.assign(opcoes[indiceSugestaoAtiva].href);
			} else if (evento.key === 'Escape') {
				fecharSugestoes();
			}
		});

		document.addEventListener('pointerdown', (evento) => {
			if (!buscaForm.contains(evento.target)) {
				fecharSugestoes();
			}
		});
		buscaForm.addEventListener('submit', fecharSugestoes);
	}

	const painel = document.querySelector('#chat-painel');
	const botaoAbrir = document.querySelector('.chat-abrir');
	const botaoFechar = document.querySelector('.chat-fechar');
	const notificacao = document.querySelector('#chat-notificacao');
	const contadorNotificacao = document.querySelector('#chat-contador');
	const formulario = document.querySelector('#chat-formulario');
	const entrada = document.querySelector('#chat-entrada');
	const mensagens = document.querySelector('#chat-mensagens');
	const botaoEnviar = formulario?.querySelector('button[type="submit"]');

	if (!painel || !botaoAbrir || !botaoFechar || !formulario || !entrada || !mensagens || !botaoEnviar) {
		return;
	}

	const chaveNotificacaoLida = 'sigo-assistente-notificacao-lida';
	try {
		const notificacaoLida = localStorage.getItem(chaveNotificacaoLida) === 'true';
		if (notificacaoLida) {
			notificacao?.setAttribute('hidden', '');
			contadorNotificacao?.setAttribute('hidden', '');
		}
	} catch {
		// Mantém as notificações disponíveis sem armazenamento local.
	}

	const alternarPainel = (aberto) => {
		if (typeof painel.getAnimations === 'function') {
			painel.getAnimations().forEach((animacao) => animacao.cancel());
		}
		botaoAbrir.setAttribute('aria-expanded', String(aberto));
		const movimentoReduzido = typeof window.matchMedia === 'function'
			&& window.matchMedia('(prefers-reduced-motion: reduce)').matches;
		const podeAnimar = typeof painel.animate === 'function' && !movimentoReduzido;
		if (aberto) {
			painel.hidden = false;
			if (podeAnimar) {
				painel.animate(
					[
						{ opacity: 0, transform: 'translateY(8px) scale(.98)' },
						{ opacity: 1, transform: 'translateY(0) scale(1)' },
					],
					{ duration: 180, easing: 'ease-out' },
				);
			}
			notificacao?.setAttribute('hidden', '');
			contadorNotificacao?.setAttribute('hidden', '');
			try {
				localStorage.setItem(chaveNotificacaoLida, 'true');
			} catch {
				// A conversa funciona sem persistência local.
			}
			entrada.focus();
		} else {
			if (!podeAnimar) {
				painel.hidden = true;
			} else {
				const fechamento = painel.animate(
					[
						{ opacity: 1, transform: 'translateY(0) scale(1)' },
						{ opacity: 0, transform: 'translateY(8px) scale(.98)' },
					],
					{ duration: 140, easing: 'ease-in' },
				);
				fechamento.onfinish = () => {
					painel.hidden = true;
				};
			}
			botaoAbrir.focus();
		}
	};

	const adicionarMensagem = (texto, classe) => {
		const mensagem = document.createElement('p');
		mensagem.className = `chat-balao ${classe}`;
		mensagem.textContent = texto;
		mensagens.append(mensagem);
		mensagens.scrollTop = mensagens.scrollHeight;
		return mensagem;
	};

	botaoAbrir.addEventListener('click', () => alternarPainel(painel.hidden));
	notificacao?.addEventListener('click', () => alternarPainel(true));
	botaoFechar.addEventListener('click', () => alternarPainel(false));

	document.addEventListener('keydown', (evento) => {
		if (evento.key === 'Escape' && !painel.hidden) {
			alternarPainel(false);
		}
	});

	let sequenciaConversa = 0;
	const gerarIdentificadorConversa = () => {
		const criptografia = window.crypto;
		try {
			if (typeof criptografia?.randomUUID === 'function') {
				return criptografia.randomUUID();
			}
		} catch {
			// A API pode estar indisponível neste contexto.
		}
		try {
			if (typeof criptografia?.getRandomValues === 'function') {
				const bytes = new Uint8Array(16);
				criptografia.getRandomValues(bytes);
				return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
			}
		} catch {
			// Usa a alternativa local quando a API criptográfica não está disponível.
		}
		sequenciaConversa += 1;
		// O identificador da conversa não substitui autenticação nem permissões.
		return 'conversa-' + Date.now().toString(36) + '-' + sequenciaConversa.toString(36)
			+ '-' + Math.random().toString(36).slice(2, 12);
	};
	let conversaIA = gerarIdentificadorConversa();
	formulario.addEventListener('submit', async (evento) => {
		evento.preventDefault();
		const texto = entrada.value.trim();
		if (!texto || botaoEnviar.disabled) {
			return;
		}

		adicionarMensagem(texto, 'chat-balao-usuario');
		entrada.value = '';
		entrada.disabled = true;
		botaoEnviar.disabled = true;
		mensagens.setAttribute('aria-busy', 'true');
		const carregando = adicionarMensagem('Consultando o SIGO...', 'chat-balao-assistente chat-balao-processando');
		const csrfToken = formulario.querySelector('[name="csrfmiddlewaretoken"]')?.value;
		const mensagemErro = 'Não consegui consultar o assistente agora. Tente novamente em alguns instantes.';

		try {
			const respostaHttp = await fetch(formulario.dataset.endpoint, {
				method: 'POST',
				credentials: 'same-origin',
				headers: {
					'Content-Type': 'application/json',
					'X-CSRFToken': csrfToken,
				},
				body: JSON.stringify({ pergunta: texto, conversa: conversaIA }),
			});
			const dados = await respostaHttp.json();
			if (!respostaHttp.ok) {
				carregando.textContent = dados.erro || mensagemErro;
			} else if (typeof dados.resposta === 'string' && dados.resposta.trim()) {
				carregando.textContent = dados.resposta;
			} else {
				carregando.textContent = mensagemErro;
			}
		} catch {
			carregando.textContent = mensagemErro;
		} finally {
			carregando.classList.remove('chat-balao-processando');
			entrada.disabled = false;
			botaoEnviar.disabled = false;
			mensagens.removeAttribute('aria-busy');
			if (!painel.hidden) {
				entrada.focus();
			}
		}
	});
});
