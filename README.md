# 🤖 NexiBot — Assistente Inteligente de Controle de Estoque

> Bot Telegram com NLP (GPT-4o) e banco de grafos Neo4j para controle de estoque via linguagem natural.

---

## 📋 Visão Geral

O **NexiBot** é um chatbot para Telegram que permite gerenciar estoque de forma conversacional. O usuário digita mensagens como _"vendi 3 heineken para João"_ ou _"o que está acabando?"_ e o bot interpreta a intenção usando GPT-4o, executa a ação no banco Neo4j e retorna a resposta formatada.

### Funcionalidades

| Comando (natural) | Ação |
|---|---|
| `"tem heineken?"` | Consulta estoque do produto |
| `"vendi 3 heineken para João"` | Inicia fluxo de venda (4 etapas) |
| `"o que está acabando?"` | Lista alertas de estoque mínimo |
| `"histórico do Pedro"` | Consulta compras do cliente |
| `"quem fornece o arroz?"` | Busca fornecedor do produto |
| `/estoque` | Alertas via comando direto |
| `/ajuda` | Instruções de uso |

---

## 🏗️ Arquitetura

```
Usuário (Telegram)
        │
        ▼
   bot/bot.py          ← Handler principal, gerencia estado de conversa
        │
        ├──► ia/interpretador.py  ← GPT-4o classifica a intenção (Intent)
        │         └──► Fallback heurístico local (sem API)
        │
        ├──► bot/estoque.py       ← Serviço de negócio (validações)
        │
        └──► banco/queries.py     ← Queries Cypher no Neo4j
```

### Stack Tecnológico

- **Python 3.11+** — Linguagem principal
- **python-telegram-bot** — Interface com a API do Telegram
- **OpenAI GPT-4o** — NLP para classificação de intenções
- **Neo4j** — Banco de dados de grafos (produtos, estoque, vendas, clientes, fornecedores)
- **pandas + openpyxl** — Importação de planilha XLSX para o banco
- **python-dotenv** — Gerenciamento de variáveis de ambiente

---

## ⚙️ Configuração do Ambiente

### 1. Pré-requisitos

- Python 3.11+
- Node.js (opcional, para scripts auxiliares)
- Conta no [Neo4j AuraDB](https://neo4j.com/cloud/aura/) (gratuito) ou Neo4j local
- Chave de API da [OpenAI](https://platform.openai.com)
- Token de bot do [Telegram BotFather](https://t.me/BotFather)

### 2. Clonar o repositório

```bash
git clone https://github.com/seu-usuario/chatbot-nexi.git
cd chatbot-nexi
```

### 3. Instalar dependências

```bash
pip install -r requirements.txt
```

**requirements.txt:**
```
openai
python-dotenv
neo4j
pandas
openpyxl
python-telegram-bot
```

### 4. Configurar variáveis de ambiente

Crie um arquivo `.env` na raiz do projeto:

```env
# Telegram
TELEGRAM_TOKEN=seu_token_aqui

# OpenAI
OPENAI_API_KEY=sk-...

# Neo4j
NEO4J_URI=neo4j+s://xxxxxxxx.databases.neo4j.io
NEO4J_USER=neo4j
NEO4J_PASSWORD=sua_senha_aqui

# Modo simulação (true = sem Neo4j; false = Neo4j real)
USE_SIMULATION=false
```

> ⚠️ **Nunca commite o arquivo `.env`** — ele já está no `.gitignore`.

### 5. Configurar o banco Neo4j

```bash
# Criar índices necessários
python banco/setup.py

# Importar produtos da planilha XLSX
python banco/importar_xlsx.py
```

O script `importar_xlsx.py` lê a planilha `banco/pivot (5).xlsx` e cria os nós:
- `Produto` — código, nome, unidade, EAN
- `Estoque` — quantidade atual, estoque mínimo
- `Categoria` — família de produto
- `Fornecedor` — nome, contato

### 6. Executar o bot

```bash
python bot/bot.py
```

---

## 📁 Estrutura de Diretórios

```
chatbot-nexi/
├── bot/
│   ├── bot.py          # Handler principal do Telegram
│   ├── estoque.py      # Serviço de estoque (ponte para queries)
│   ├── config.py       # Configurações e variáveis de ambiente
│   └── ia.py           # Redirecionamento para ia/interpretador.py
├── ia/
│   ├── __init__.py
│   └── interpretador.py  # GPT-4o + fallback heurístico
├── banco/
│   ├── queries.py        # Queries Cypher (Neo4j)
│   ├── setup.py          # Criação de índices
│   └── importar_xlsx.py  # Importação de planilha
├── backend/
│   ├── carregar_estoque.py  # Leitura direta de XLSX (legado)
│   └── funcoes.py           # Funções de teste (legado)
├── teste.py              # Script de teste do interpretador
├── requirements.txt
├── .env                  # NÃO commitar — variáveis secretas
├── .gitignore
└── README.md
```

---

## 🔄 Fluxo de Venda (4 Etapas)

```
1. Usuário: "vendi heineken para João"
        ↓
2. Bot busca o produto no Neo4j
   → Se múltiplos resultados: apresenta lista numerada
   → Se único resultado: avança direto
        ↓
3. Bot pergunta a quantidade
        ↓
4. Bot mostra resumo e pede confirmação (sim/não)
        ↓
5. Bot registra no Neo4j: cria nó Venda, relaciona com Cliente e Produto
   e desconta do estoque automaticamente
```

---

## 🧠 Interpretação de Linguagem Natural

O módulo `ia/interpretador.py` opera em duas camadas:

**Camada 1 — GPT-4o:**
Envia a mensagem com um system prompt especializado. Retorna JSON com `acao`, `produto`, `quantidade`, `cliente` e `confianca`.

**Camada 2 — Fallback Heurístico:**
Regras locais baseadas em palavras-chave. Ativado automaticamente quando a API da OpenAI está indisponível. Garante 100% de disponibilidade.

### Intenções reconhecidas

| Intenção | Exemplo |
|---|---|
| `consultar_estoque` | "tem heineken?" |
| `listar_estoque` | "mostra tudo" |
| `registrar_venda` | "vendi 3 caixas para João" |
| `alerta_estoque` | "o que está acabando?" |
| `historico_cliente` | "o que o Pedro comprou?" |
| `consultar_fornecedor` | "quem fornece o arroz?" |
| `ajuda` | "como usar?" |
| `desconhecido` | mensagem não reconhecida |

---

## 🗄️ Modelo de Dados Neo4j

```cypher
// Estrutura de nós e relacionamentos
(Produto)-[:TEM_ESTOQUE]->(Estoque)
(Produto)-[:PERTENCE_A]->(Categoria)
(Produto)-[:FORNECIDO_POR]->(Fornecedor)
(Cliente)-[:REALIZOU]->(Venda)
(Venda)-[:INCLUI {quantidade}]->(Produto)
```

---

## 🧪 Testando o Interpretador

```bash
python teste.py
```

Saída esperada:
```
Mensagem: Quantos cadernos temos no estoque?
Resposta: Intent(acao='consultar_estoque', produto='caderno', ...)

Mensagem: Registrar venda de 3 canetas para João
Resposta: Intent(acao='registrar_venda', produto='caneta', quantidade=3, cliente='João', ...)
```

---

## 📊 Estimativa de Custos

| Cenário | Custo/mês estimado |
|---|---|
| 1 usuário, 30 mensagens/dia | ~US$ 1,80 |
| 10 usuários | ~US$ 18,00 |
| 100 usuários | ~US$ 180,00 |

> Baseado em ~400 tokens médios por chamada ao GPT-4o.

---

## 🔮 Evoluções Planejadas

- [ ] Registro de entrada de mercadorias
- [ ] Dashboard web com gráficos de vendas
- [ ] Alertas proativos (bot envia sem ser solicitado)
- [ ] Leitura de código de barras via câmera
- [ ] Suporte multi-usuário com perfis de permissão
- [ ] Relatórios PDF exportáveis pelo chat

---

## 👥 Equipe

Projeto desenvolvido no contexto da **Residência em Software & IA — Porto Digital** (2026).

---

## 📄 Licença

Uso educacional — Residência Porto Digital 2026.
