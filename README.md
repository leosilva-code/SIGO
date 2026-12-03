# SIGO — Sistema de Gestão

Solução tecnológica desenvolvida para otimizar e aprimorar os processos de gestão de obras, centralizando informações e facilitando o controle operacional.

O SIGO oferece recursos para gerenciamento de materiais, estoques, compras, fornecedores, despesas e obras, além de funcionalidades com inteligência artificial para auxiliar na consulta de informações do sistema.

## Funcionalidades

- **Dashboard:** visualização de informações e indicadores gerais.
- **Gestão de obras:** cadastro, acompanhamento e controle de obras.
- **Gestão de materiais:** cadastro e gerenciamento de materiais.
- **Controle de estoque:** acompanhamento de entradas, saídas e saldos.
- **Compras:** registro e gerenciamento de compras.
- **Fornecedores:** cadastro e organização de fornecedores.
- **Financeiro:** controle de despesas e informações financeiras.
- **Usuários e permissões:** gerenciamento de acessos conforme os perfis de usuário.
- **Inteligência artificial:** assistente para consultas relacionadas às informações do sistema.

## Tecnologias utilizadas

- Python
- Django
- MySQL
- HTML5
- CSS3
- JavaScript
- OpenRouter AI

## Estrutura do projeto

```text
SIGO/
├── core/
│   ├── migrations/
│   ├── static/
│   ├── templates/
│   ├── models.py
│   ├── views.py
│   ├── forms.py
│   ├── permissions.py
│   └── urls.py
├── sigo/
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
├── .env.example
├── .gitignore
├── manage.py
└── requirements.txt
```

## Instalação e execução

**1. Clone o repositório**

```bash
git clone https://github.com/leosilva-code/SIGO.git
cd SIGO
```

**2. Crie um ambiente virtual**

```bash
python -m venv .venv
```

**3. Ative o ambiente virtual**

Windows:

```bash
.venv\Scripts\activate
```

Linux / macOS:

```bash
source .venv/bin/activate
```

**4. Instale as dependências**

```bash
pip install -r requirements.txt
```

**5. Configure as variáveis de ambiente**

Crie um arquivo `.env` com base no `.env.example` e configure as credenciais do banco de dados, a chave do Django e a chave de API da inteligência artificial.

**6. Execute as migrações**

```bash
python manage.py migrate
```

**7. Inicie o servidor**

```bash
python manage.py runserver
```

Acesse: `http://127.0.0.1:8000/`

## Observações

- É necessário configurar um banco de dados MySQL.
- As credenciais e chaves de API devem ser configuradas localmente no arquivo `.env`.
- O arquivo `.env` não deve ser publicado no repositório.

---

## Demonstração do sistema

### Tela de login
![Tela de login](screenshots/Login-Sigo.png)

### Home
![Home](screenshots/Home-Sigo.png)

### Dashboard
![Dashboard](screenshots/Dashboard-Sigo.png)

### Gerenciamento de obras
![Gerenciamento de obras](screenshots/Obras1-Sigo.png)

### Edição de obras
![Edição de obras](screenshots/Obras2-Sigo.png)

### Movimentação
![Movimentação](screenshots/estoque.png)

### Movimentação de Materiais
![Movimentação de Materiais](screenshots/Materiais-Movimentação-Sigo.png)

### Assistente de inteligência artificial
![Assistente de IA](screenshots/IA-Sigo.png)

**Desenvolvimento:** Leonardo Silva

**GitHub:** [@leosilva-code](https://github.com/leosilva-code)
