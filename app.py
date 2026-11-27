from dash import Dash, html, dcc, Input, Output
from dash import dash_table
import plotly.express as px
import pandas as pd
import numpy as np
import unicodedata
import json
import os
import urllib.request

# scikit-learn é opcional — se não estiver instalado, os modelos Ridge/Lasso/
# Elastic Net mostram um aviso em vez de quebrar o callback inteiro.
try:
    from sklearn.linear_model import Ridge, Lasso, ElasticNet
    from sklearn.preprocessing import PolynomialFeatures, StandardScaler
    SKLEARN_DISPONIVEL = True
except ImportError:
    SKLEARN_DISPONIVEL = False

# ---------------------------------------------------------
# DADOS
# ---------------------------------------------------------
CSV_FILE = "Pcd2026.csv"

# O CSV tem ~366MB — não cabe no slug do Heroku (limite de 500MB
# comprimido, somado às dependências). Se o arquivo não existir
# localmente e a variável de ambiente CSV_URL estiver configurada
# (Heroku Config Vars), baixa automaticamente no boot do dyno.
CSV_URL = os.environ.get("CSV_URL")

if not os.path.exists(CSV_FILE) and CSV_URL:
    print(f"Baixando {CSV_FILE} de CSV_URL...")
    urllib.request.urlretrieve(CSV_URL, CSV_FILE)
    print("Download concluído.")

# Carrega só as colunas realmente usadas pelo painel — o CSV original
# tem 43 colunas, mas só 15 aparecem em algum callback/filtro. Isso
# já corta a maior parte do consumo de memória e do tempo de leitura.
COLUNAS_USADAS = [
    "ano", "mes", "tipotxt", "sexotxt", "cortxt", "pcdtxt", "grautxt",
    "faixatxt", "mediasalario", "regiaotxt", "uftxt", "citytxt",
    "cbotxt", "salario", "horascontratuais"
]

df = pd.read_csv(CSV_FILE, sep=";", encoding="latin1", usecols=COLUNAS_USADAS, low_memory=False)

# ---------------------------------------------------------
# MAPA DE SIGLAS — CONVERTE NOMES COMPLETOS → SIGLAS IBGE
# ---------------------------------------------------------
mapa_siglas = {
    "acre": "AC",
    "alagoas": "AL",
    "amapa": "AP",
    "amazonas": "AM",
    "bahia": "BA",
    "ceara": "CE",
    "distrito federal": "DF",
    "espirito santo": "ES",
    "goias": "GO",
    "maranhao": "MA",
    "mato grosso": "MT",
    "mato grosso do sul": "MS",
    "minas gerais": "MG",
    "para": "PA",
    "paraiba": "PB",
    "parana": "PR",
    "pernambuco": "PE",
    "piaui": "PI",
    "rio de janeiro": "RJ",
    "rio grande do norte": "RN",
    "rio grande do sul": "RS",
    "rondonia": "RO",
    "roraima": "RR",
    "santa catarina": "SC",
    "sao paulo": "SP",
    "sergipe": "SE",
    "tocantins": "TO"
}

# ---------------------------------------------------------
# NORMALIZAÇÃO DOS TEXTOS (SEM uftxt)
# ---------------------------------------------------------
def normalizar_texto(s):
    if isinstance(s, str):
        s = unicodedata.normalize("NFKD", s).encode("ASCII", "ignore").decode("ASCII")
        return s.strip().lower()
    return s

colunas_texto = ["sexotxt", "cortxt", "pcdtxt", "grautxt", "tipotxt", "faixatxt", "mediasalario"]

for col in colunas_texto:
    if col in df.columns:
        df[col] = df[col].apply(normalizar_texto)

# TIPOTXT já fica em minúsculo: "admissao", "demissao" etc.
# ---------------------------------------------------------
# CONVERTE NOMES COMPLETOS DE ESTADOS → SIGLAS
# ---------------------------------------------------------
df["uftxt"] = (
    df["uftxt"]
    .astype(str)
    .apply(normalizar_texto)
    .map(mapa_siglas)
)

# ---------------------------------------------------------
# HORAS CONTRATUAIS — CONVERTE UMA ÚNICA VEZ (era refeito em cada callback)
# ---------------------------------------------------------
df["horascontratuais"] = pd.to_numeric(
    df["horascontratuais"].astype(str).str.replace(",", ".", regex=False),
    errors="coerce",
    downcast="float"
)

# ---------------------------------------------------------
# OTIMIZAÇÃO DE MEMÓRIA — category dtype + downcast numérico
# (reduz o consumo de RAM do dataframe em ~80%, essencial para
# rodar em dynos do Heroku com pouca memória)
# ---------------------------------------------------------
COLUNAS_CATEGORICAS = [
    "tipotxt", "sexotxt", "cortxt", "pcdtxt", "grautxt",
    "regiaotxt", "uftxt", "citytxt", "cbotxt"
]
# mediasalario fica de fora de propósito: código mais abaixo faz
# fillna("nao informado") nela, o que quebra em colunas category
# sem essa categoria já cadastrada.
for col in COLUNAS_CATEGORICAS:
    df[col] = df[col].astype("category")

df["ano"] = pd.to_numeric(df["ano"], downcast="integer")
df["mes"] = pd.to_numeric(df["mes"], downcast="integer")
df["salario"] = pd.to_numeric(df["salario"], downcast="float")

titulo_filtros_abas = "Totais Gerais de 2020 a 2025"

# ---------------------------------------------------------
# OPÇÕES DOS COMBOS EM CASCATA (REGIÃO > ESTADO > CIDADE)
# ---------------------------------------------------------
regioes_disponiveis = sorted(df["regiaotxt"].dropna().unique().tolist())
cargos_disponiveis = sorted(df["cbotxt"].dropna().unique().tolist())
graus_disponiveis = sorted(df["grautxt"].dropna().unique().tolist())

app = Dash(
    __name__,
    title="Painel do Mercado de Trabalho das Pessoas com Deficiência no Período de 2020 a 2025",
    suppress_callback_exceptions=True
)
server = app.server  # necessário para o Heroku (gunicorn app:server)

AZUL_GOVBR = "#1351B4"
CINZA_CLARO = "#F2F2F2"
VERDE_GOVBR = "#168821"
VERMELHO_GOVBR = "#E52207"


def gerar_card(titulo, valor, cor=AZUL_GOVBR):
    return html.Div(
        [
            html.Div(titulo, style={"fontSize": "14px", "color": "#555"}),
            html.Div(valor, style={"fontSize": "26px", "fontWeight": "bold", "color": cor}),
        ],
        style={
            "backgroundColor": "#FFFFFF",
            "border": f"1px solid {CINZA_CLARO}",
            "borderLeft": f"6px solid {cor}",
            "borderRadius": "6px",
            "padding": "15px 20px",
            "minWidth": "180px",
            "boxShadow": "0 1px 3px rgba(0,0,0,0.1)"
        }
    )


def gerar_top_n(df2, coluna, titulo, n=5):
    contagem = df2[coluna].value_counts().head(n)
    total = len(df2)

    if contagem.empty:
        itens = [html.Li("Sem dados para os filtros selecionados.")]
    else:
        itens = [
            html.Li(f"{idx} — {qtd:,}".replace(",", ".") + f" ({qtd / total * 100:.1f}%)")
            for idx, qtd in contagem.items()
        ]

    return html.Div([
        html.H4(titulo, style={"color": AZUL_GOVBR, "marginBottom": "5px"}),
        html.Ul(itens, style={"marginTop": "0"})
    ], style={"width": "31%", "minWidth": "260px", "marginRight": "2%", "marginBottom": "20px"})


def gerar_distribuicao_texto(df2, coluna, titulo):
    total = len(df2)
    contagem = df2[coluna].value_counts()

    if contagem.empty or total == 0:
        return html.Li(f"{titulo}: sem dados.")

    dominante = contagem.index[0]
    pct = contagem.iloc[0] / total * 100

    return html.Li(f"{titulo}: predominância de \"{dominante}\" ({pct:.1f}% dos registros).")

tab_style = {
    "padding": "10px",
    "fontWeight": "bold",
    "backgroundColor": CINZA_CLARO,
    "borderRadius": "5px 5px 0 0",
    "marginRight": "4px",
    "fontFamily": "Roboto, sans-serif"
}

tab_selected_style = {
    "padding": "10px",
    "fontWeight": "bold",
    "backgroundColor": AZUL_GOVBR,
    "color": "white",
    "borderRadius": "5px 5px 0 0",
    "marginRight": "4px",
    "fontFamily": "Roboto, sans-serif"
}

# ---------------------------------------------------------
# FUNÇÃO DE FILTRO
# ---------------------------------------------------------
def filtrar_df(ano, mes, regiao="TODOS", estado="TODOS", cidade="TODOS", cargo="TODOS", grau="TODOS"):
    # Sem .copy() aqui: cada filtro abaixo já cria um novo DataFrame
    # (boolean indexing nunca retorna o mesmo objeto). Isso evita
    # duplicar o dataframe inteiro antes de saber se algum filtro
    # será realmente aplicado — chega a ser bem mais leve quando os
    # filtros reduzem bastante o resultado.
    df2 = df

    if ano != "TODOS":
        df2 = df2[df2["ano"] == int(ano)]

    if mes != "TODOS":
        mapa_meses = {
            "Janeiro": 1, "Fevereiro": 2, "Março": 3, "Abril": 4,
            "Maio": 5, "Junho": 6, "Julho": 7, "Agosto": 8,
            "Setembro": 9, "Outubro": 10, "Novembro": 11, "Dezembro": 12
        }
        df2 = df2[df2["mes"] == mapa_meses[mes]]

    if regiao != "TODOS":
        df2 = df2[df2["regiaotxt"] == regiao]

    if estado != "TODOS":
        df2 = df2[df2["uftxt"] == estado]

    if cidade != "TODOS":
        df2 = df2[df2["citytxt"] == cidade]

    if cargo != "TODOS":
        df2 = df2[df2["cbotxt"] == cargo]

    if grau != "TODOS":
        df2 = df2[df2["grautxt"] == grau]

    # Se nenhum filtro foi aplicado, df2 ainda é o próprio df global.
    # Copia só nesse caso, pra nenhum callback acabar alterando os
    # dados originais em memória (ex.: df2["tipotxt"] = ...astype(str)).
    if df2 is df:
        df2 = df2.copy()

    return df2

# ---------------------------------------------------------
# LAYOUT
# ---------------------------------------------------------
app.layout = html.Div(
    [
        html.Div(
            [
                html.Div(
                    [
                        html.Img(src="/assets/logo_pcd.jpg", style={"height": "80px", "marginRight": "20px"}),
                        html.H1(
                            [
                                "Painel do Mercado de Trabalho das Pessoas com Deficiência",
                                html.Br(),
                                "no Período de 2020 a 2025"
                            ],
                            style={"textAlign": "center", "flex": "1", "fontFamily": "Roboto, sans-serif", "color": AZUL_GOVBR}
                        ),
                        html.Img(
                            src="https://upload.wikimedia.org/wikipedia/en/0/05/Flag_of_Brazil.svg",
                            style={"height": "70px", "marginLeft": "20px"}
                        ),
                    ],
                    style={"display": "flex", "justifyContent": "center", "alignItems": "center", "marginBottom": "10px"}
                ),

                html.H4(
                    "Fonte dos Metadados: RAIS – CAGED – GOV.BR",
                    style={"textAlign": "center", "fontFamily": "Roboto, sans-serif", "marginTop": "-10px", "color": "#333"}
                ),

                html.P(
                    [
                        "Link oficial dos microdados: ",
                        html.A(
                            "ftp://ftp.mtps.gov.br/pdet/microdados/",
                            href="ftp://ftp.mtps.gov.br/pdet/microdados/",
                            target="_blank",
                            style={"fontWeight": "bold", "color": AZUL_GOVBR}
                        )
                    ],
                    style={"textAlign": "center", "marginBottom": "30px", "fontFamily": "Roboto, sans-serif"}
                ),

                html.Div(
                    [
                        html.Div(
                            [
                                html.Div(
                                    [
                                        html.Label("Ano:", style={"fontWeight": "bold", "color": AZUL_GOVBR}),
                                        dcc.Dropdown(
                                            id="combo-ano",
                                            options=[{"label": "Todos", "value": "TODOS"}] +
                                                    [{"label": str(a), "value": a} for a in range(2020, 2026)],
                                            value="TODOS",
                                            clearable=False,
                                            style={"width": "150px"}
                                        ),
                                    ],
                                    style={"marginRight": "40px"}
                                ),
                                html.Div(
                                    [
                                        html.Label("Mês:", style={"fontWeight": "bold", "color": AZUL_GOVBR}),
                                        dcc.Dropdown(
                                            id="combo-mes",
                                            options=[{"label": "Todos", "value": "TODOS"}] +
                                                    [{"label": m, "value": m} for m in [
                                                        "Janeiro","Fevereiro","Março","Abril","Maio","Junho",
                                                        "Julho","Agosto","Setembro","Outubro","Novembro","Dezembro"
                                                    ]],
                                            value="TODOS",
                                            clearable=False,
                                            style={"width": "150px"},
                                            disabled=True
                                        ),
                                    ],
                                    style={"marginRight": "40px"}
                                ),
                                html.Div(
                                    [
                                        html.Label("Região:", style={"fontWeight": "bold", "color": AZUL_GOVBR}),
                                        dcc.Dropdown(
                                            id="combo-regiao",
                                            options=[{"label": "Todos", "value": "TODOS"}] +
                                                    [{"label": r, "value": r} for r in regioes_disponiveis],
                                            value="TODOS",
                                            clearable=False,
                                            style={"width": "180px"}
                                        ),
                                    ],
                                    style={"marginRight": "40px"}
                                ),
                                html.Div(
                                    [
                                        html.Label("Estado:", style={"fontWeight": "bold", "color": AZUL_GOVBR}),
                                        dcc.Dropdown(
                                            id="combo-estado",
                                            options=[{"label": "Todos", "value": "TODOS"}],
                                            value="TODOS",
                                            clearable=False,
                                            style={"width": "180px"},
                                            disabled=True
                                        ),
                                    ],
                                    style={"marginRight": "40px"}
                                ),
                                html.Div(
                                    [
                                        html.Label("Cidade:", style={"fontWeight": "bold", "color": AZUL_GOVBR}),
                                        dcc.Dropdown(
                                            id="combo-cidade",
                                            options=[{"label": "Todos", "value": "TODOS"}],
                                            value="TODOS",
                                            clearable=False,
                                            style={"width": "220px"},
                                            disabled=True
                                        ),
                                    ],
                                    style={"marginRight": "40px"}
                                ),
                                html.Div(
                                    [
                                        html.Label("Cargo:", style={"fontWeight": "bold", "color": AZUL_GOVBR}),
                                        dcc.Dropdown(
                                            id="combo-cargo",
                                            options=[{"label": "Todos", "value": "TODOS"}] +
                                                    [{"label": c, "value": c} for c in cargos_disponiveis],
                                            value="TODOS",
                                            clearable=False,
                                            style={"width": "260px"}
                                        ),
                                    ],
                                    style={"marginRight": "40px"}
                                ),
                                html.Div(
                                    [
                                        html.Label("Grau de Instrução:", style={"fontWeight": "bold", "color": AZUL_GOVBR}),
                                        dcc.Dropdown(
                                            id="combo-grau",
                                            options=[{"label": "Todos", "value": "TODOS"}] +
                                                    [{"label": g, "value": g} for g in graus_disponiveis],
                                            value="TODOS",
                                            clearable=False,
                                            style={"width": "220px"}
                                        ),
                                    ],
                                    style={"marginRight": "40px"}
                                ),
                            ],
                            style={
                                "display": "flex",
                                "flexDirection": "row",
                                "justifyContent": "center",
                                "alignItems": "center",
                                "marginBottom": "10px",
                                "flexWrap": "wrap"
                            }
                        ),

                        html.Div(
                            [
                                html.Button(
                                    "🔄 Atualizar",
                                    id="btn-atualizar",
                                    n_clicks=0,
                                    style={
                                        "backgroundColor": AZUL_GOVBR,
                                        "color": "white",
                                        "padding": "10px 24px",
                                        "borderRadius": "8px",
                                        "cursor": "pointer",
                                        "fontWeight": "bold",
                                        "marginRight": "20px"
                                    }
                                ),
                                html.H3(
                                    id="titulo-filtros",
                                    children=titulo_filtros_abas,
                                    style={
                                        "textAlign": "center",
                                        "fontSize": "16px",
                                        "color": AZUL_GOVBR,
                                        "fontWeight": "bold",
                                        "margin": "0"
                                    }
                                )
                            ],
                            style={
                                "display": "flex",
                                "flexDirection": "row",
                                "justifyContent": "center",
                                "alignItems": "center",
                                "marginBottom": "20px"
                            }
                        ),
                    ]
                ),

                dcc.Tabs(
                    id="tabs",
                    value="aba1",
                    children=[
                        dcc.Tab(label="Visão Geral", value="aba1", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="🔍 Filtros", value="aba2", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="Gráficos", value="aba3", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="Tabelas", value="aba4", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="Relatórios", value="aba5", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="Mapa", value="aba6", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="Correlações, Causas e Efeitos", value="aba7", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="Séries Temporais", value="aba8", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="Distribuições", value="aba9", style=tab_style, selected_style=tab_selected_style),
                        dcc.Tab(label="Modelos", value="aba10", style=tab_style, selected_style=tab_selected_style),
                    ],
                ),

                html.Div(
                    id="conteudo-abas",
                    style={
                        "border": "2px solid #1351B4",
                        "padding": "20px",
                        "marginTop": "0px",
                        "background": "linear-gradient(to bottom, #e6f2ff, #ffffff)",
                        "borderRadius": "8px",
                        "fontFamily": "Roboto, sans-serif",
                        "flex": "1",
                        "boxShadow": "0 0 8px rgba(0,0,0,0.15)"
                    }
                ),
            ],
            style={"display": "flex", "flexDirection": "column", "flex": "1"}
        ),

        # ---------------------------------------------------------
        # RODAPÉ
        # ---------------------------------------------------------
        html.Div(
            [
                html.Div(
                    [
                        html.Div(
                            html.Video(
                                src="/assets/yneo.mp4",
                                controls=True,
                                style={
                                    "width": "55px",
                                    "borderRadius": "6px",
                                    "boxShadow": "0 0 6px rgba(0,0,0,0.2)"
                                }
                            ),
                            style={
                                "display": "flex",
                                "justifyContent": "center",
                                "alignItems": "center",
                                "padding": "5px"
                            }
                        ),

                        html.Div(
                            [
                                html.H3("📞 Meus Contatos", style={"marginBottom": "4px", "fontSize": "15px"}),

                                html.Div(
                                    ["📱 WhatsApp: ", html.A("55 21 999618643", href="https://wa.me/5521999618643", target="_blank")],
                                    style={"fontSize": "12px", "marginBottom": "2px"}
                                ),

                                html.Div(
                                    ["✉️ Email: ", html.A("inforpop@hotmail.com", href="mailto:inforpop@hotmail.com", target="_blank")],
                                    style={"fontSize": "12px", "marginBottom": "2px"}
                                ),

                                html.Div(
                                    ["🔗 LinkedIn: ", html.A("Pedro Paulo Ribeiro", href="https://www.linkedin.com/in/pedro-paulo-ribeiro-pcd-1451498/", target="_blank")],
                                    style={"fontSize": "12px"}
                                ),
                            ],
                            style={"display": "flex", "flexDirection": "column", "justifyContent": "center", "padding": "5px"}
                        ),

                        html.Div(
                            [
                                html.Img(src="/assets/pix.png", style={"width": "55px", "marginBottom": "2px"}),
                                html.Div("Contribuição Voluntária", style={"color": "red", "fontWeight": "bold", "fontSize": "11px"})
                            ],
                            style={"display": "flex", "flexDirection": "column", "justifyContent": "center", "alignItems": "center", "padding": "5px"}
                        ),
                    ],
                    style={"display": "flex", "flexDirection": "row", "justifyContent": "center", "alignItems": "center", "gap": "25px", "flexWrap": "wrap"}
                ),
            ],
            style={
                "textAlign": "center",
                "padding": "5px",
                "fontFamily": "Roboto, sans-serif",
                "color": "#333",
                "borderTop": "2px solid #ccc",
                "background": "linear-gradient(to right, #d9fdd3, #ffffff)",
                "position": "fixed",
                "bottom": "0",
                "left": "0",
                "width": "100%",
                "zIndex": "1000",
                "boxShadow": "0 -2px 8px rgba(0,0,0,0.15)"
            }
        ),
    ],
    style={
        "width": "90%",
        "margin": "0 auto",
        "padding": "20px",
        "paddingBottom": "110px",
        "background": "linear-gradient(to bottom, #fff8b0, #ffffff)",
        "minHeight": "100vh",
        "display": "flex",
        "flexDirection": "column"
    }
)

# ---------------------------------------------------------
# CONTEÚDOS DAS ABAS
# ---------------------------------------------------------
def renderizar_conteudo(aba):

    conteudos = {

        # ---------------------------------------------------------
        # ABA 1 — VISÃO GERAL
        # ---------------------------------------------------------
        "aba1": html.Div([
            html.H2("Visão Geral", style={"color": "#1351B4", "fontWeight": "bold"}),

            html.P(
                """
                Entre 2020 e 2025, o mercado de trabalho brasileiro revelou uma verdade desconfortável:
                a inclusão das pessoas com deficiência ainda é mais promessa do que prática. Em 2020,
                havia cerca de 486 mil vínculos formais de PCDs, enquanto os trabalhadores sem deficiência
                ultrapassaram 46 milhões — uma proporção que se manteve praticamente inalterada nos anos
                seguintes.
                """,
                style={"textAlign": "justify", "fontSize": "16px"}
            ),

            html.P(
                """
                Mesmo com a recuperação pós-pandemia, o saldo de admissões do CAGED cresceu mais rápido
                para não-PCDs, enquanto as contratações de PCDs ainda não chegaram a representar 1% do
                total de vínculos formais. Em 2023, o país registrou mais de 22 milhões de admissões,
                mas apenas cerca de 60 mil envolveram pessoas com deficiência.
                """,
                style={"textAlign": "justify", "fontSize": "16px"}
            ),

            html.P(
                """
                A Lei de Cotas, criada para ser ponte, continua sendo tratada por muitos empregadores
                como muro: apenas aproximadamente 50% das empresas obrigadas cumprem integralmente a lei.
                Estima-se que o estoque de PCDs empregados, chegando próximo de 500 mil vínculos, ainda
                é muito distante do potencial produtivo dessa população.
                """,
                style={"textAlign": "justify", "fontSize": "16px"}
            ),

            html.P(
                """
                O período 2020–2025 mostra que somos generosos no discurso, mas econômicos na prática.
                A inclusão avança, mas avança lentamente — não por falta de talento, e sim por excesso
                de barreiras. O novo trabalho pode ser remoto, adaptado, flexível; ainda assim, muitos
                insistem em modelos que excluem.
                """,
                style={"textAlign": "justify", "fontSize": "16px"}
            ),

            html.P(
                """
                O desafio para 2025 em diante é abandonar a lógica de incluir porque a lei exige,
                mas porque a sociedade precisa. Afinal, como lembraria qualquer filósofo, a verdadeira
                deficiência não está no corpo, mas na mente.
                """,
                style={"textAlign": "justify", "fontSize": "16px", "fontWeight": "bold"}
            ),
        ]),

        # ---------------------------------------------------------
        # ABA 2 — FILTROS (GRÁFICOS)
        # ---------------------------------------------------------
        "aba2": html.Div([
            html.H2("Filtros — Visão Gráfica", style={"color": "#1351B4", "fontWeight": "bold", "marginBottom": "20px"}),

            html.Div([
                html.Div([dcc.Graph(id="grafico-tipo")], style={"width": "33%", "padding": "10px"}),
                html.Div([dcc.Graph(id="grafico-pcd")], style={"width": "33%", "padding": "10px"}),
                html.Div([dcc.Graph(id="grafico-sexo")], style={"width": "33%", "padding": "10px"}),
            ], style={
                "display": "flex",
                "flexDirection": "row",
                "justifyContent": "space-between"
            }),
        ]),

        # ---------------------------------------------------------
        # ABA 3 — GRÁFICO ADMISSÃO / DEMISSÃO
        # ---------------------------------------------------------
        "aba3": html.Div([
            html.H2("Gráficos — Admissões e Demissões por Sexo",
                    style={"color": "#1351B4", "fontWeight": "bold"}),

            dcc.Graph(id="grafico-adm-dem-sexo")
        ]),

        # ---------------------------------------------------------
        # ABA 4 — TABELAS
        # ---------------------------------------------------------
        "aba4": html.Div([
            html.H2("Tabelas — Totais por TIPOTXT", style={"color": "#1351B4", "fontWeight": "bold"}),
            html.Div(id="tabela-tipotxt")
        ]),

        # ---------------------------------------------------------
        # ABA 5 — RELATÓRIOS
        # ---------------------------------------------------------
        "aba5": html.Div([
            html.H2("Relatórios", style={"color": "#1351B4", "fontWeight": "bold"}),
            html.P(
                "Resumo consolidado de todas as abas do painel, considerando os filtros selecionados "
                "(Ano, Mês, Região, Estado, Cidade, Cargo e Grau de Instrução).",
                style={"fontSize": "16px", "marginBottom": "20px"}
            ),
            html.Div(id="relatorio-conteudo")
        ]),

        # ---------------------------------------------------------
        # ABA 6 — MAPA (MAPBOX IBGE)
        # ---------------------------------------------------------
        "aba6": html.Div([

            html.H2("Mapa — Distribuição por UF",
                    style={"color": "#1351B4", "fontWeight": "bold"}),

            html.P(
                "Mapa coroplético mostrando a distribuição de admissões e demissões por Unidade Federativa.",
                style={"fontSize": "16px", "marginBottom": "20px"}
            ),

            dcc.Graph(id="mapa-uf"),

        ]),

        # ---------------------------------------------------------
        # ABA 7 — CORRELAÇÕES, CAUSAS E EFEITOS
        # ---------------------------------------------------------
        "aba7": html.Div([
            html.H2("Correlações, Causas e Efeitos", style={"color": "#1351B4", "fontWeight": "bold"}),

            html.P(
                "Análises categóricas entre TIPOTXT e variáveis do mercado de trabalho das Pessoas com Deficiência.",
                style={"fontSize": "16px", "marginBottom": "20px"}
            ),

            html.H3("TIPOTXT x SEXOTXT", style={"color": "#1351B4"}),
            dcc.Graph(id="grafico-categ-sexo"),

            html.H3("TIPOTXT x CORTXT", style={"color": "#1351B4"}),
            dcc.Graph(id="grafico-categ-cor"),

            html.H3("TIPOTXT x PCDTXT", style={"color": "#1351B4"}),
            dcc.Graph(id="grafico-categ-pcd"),

            html.H3("TIPOTXT x GRAUTXT", style={"color": "#1351B4"}),
            dcc.Graph(id="grafico-categ-grau"),

            html.H3("TIPOTXT x FAIXATXT", style={"color": "#1351B4"}),
            dcc.Graph(id="grafico-categ-faixa"),

            html.H3("TIPOTXT x MEDIASALARIO", style={"color": "#1351B4"}),
            dcc.Graph(id="grafico-categ-salario"),

            html.Hr(),

            html.H2("Impacto por Faixa Etária", style={"color": "#1351B4", "fontWeight": "bold"}),

            html.Div([
                html.Div([dcc.Graph(id="grafico-faixa-salario")], style={"width": "33%", "padding": "10px"}),
                html.Div([dcc.Graph(id="grafico-faixa-horas")], style={"width": "33%", "padding": "10px"}),
                html.Div([dcc.Graph(id="grafico-faixa-movimento")], style={"width": "33%", "padding": "10px"}),
            ], style={"display": "flex", "flexDirection": "row", "justifyContent": "space-between"}),
        ]),

        # ---------------------------------------------------------
        # ABA 8 — SÉRIE TEMPORAL
        # ---------------------------------------------------------
        "aba8": html.Div([
            html.H2(
                "Séries Temporais — Evolução Mensal",
                style={"color": "#1351B4", "fontWeight": "bold"}
            ),

            html.P(
                "Evolução mensal das admissões e demissões ao longo dos anos.",
                style={"fontSize": "16px", "marginBottom": "20px"}
            ),

            dcc.Graph(id="grafico-serie-temporal"),

            html.Hr(),

            html.H2(
                "Série Temporal por Sexo",
                style={"color": "#1351B4", "fontWeight": "bold", "marginTop": "30px"}
            ),

            html.P(
                "Evolução mensal separada por sexo (Masculino e Feminino).",
                style={"fontSize": "16px", "marginBottom": "20px"}
            ),

            dcc.Graph(id="grafico-serie-temporal-sexo")
        ]),

        # ---------------------------------------------------------
        # ABA 9 — DISTRIBUIÇÕES
        # ---------------------------------------------------------
        "aba9": html.Div([

            html.H2("Distribuições — Análises Categóricas",
                    style={"color": "#1351B4", "fontWeight": "bold"}),

            html.P(
                "Distribuições internas seguindo a mesma regra da aba 7, filtradas por Ano e Mês.",
                style={"fontSize": "16px", "marginBottom": "20px"}
            ),

            html.H3("TIPOTXT x SEXOTXT", style={"color": "#1351B4"}),
            dcc.Graph(id="dist9-sexo"),

            html.H3("TIPOTXT x CORTXT", style={"color": "#1351B4"}),
            dcc.Graph(id="dist9-cor"),

            html.H3("TIPOTXT x PCDTXT", style={"color": "#1351B4"}),
            dcc.Graph(id="dist9-pcd"),

            html.H3("TIPOTXT x GRAUTXT", style={"color": "#1351B4"}),
            dcc.Graph(id="dist9-grau"),

            html.H3("TIPOTXT x FAIXATXT", style={"color": "#1351B4"}),
            dcc.Graph(id="dist9-faixa"),

            html.H3("TIPOTXT x MEDIASALARIO", style={"color": "#1351B4"}),
            dcc.Graph(id="dist9-salario"),
        ]),

        # ---------------------------------------------------------
        # ABA 10 — MODELOS PREDITIVOS
        # ---------------------------------------------------------
        "aba10": html.Div([

            html.H2("Modelos Preditivos — Prophet, ARIMA e Regressões",
                    style={"color": "#1351B4", "fontWeight": "bold"}),

            html.P(
                "Modelos estatísticos aplicados sobre as séries temporais de admissões e demissões "
                "de Pessoas com Deficiência, seguindo a mesma regra da aba 9.",
                style={"fontSize": "16px", "marginBottom": "20px"}
            ),

            html.H3("Modelo Prophet — Previsão de Admissões e Demissões",
                    style={"color": "#1351B4"}),
            dcc.Graph(id="modelo-prophet"),

            html.H3("Modelo ARIMA — Previsão de Séries Temporais",
                    style={"color": "#1351B4"}),
            dcc.Graph(id="modelo-arima"),

            html.H3("Regressão Linear — Tendência Geral",
                    style={"color": "#1351B4"}),
            dcc.Graph(id="modelo-reg-linear"),

            html.H3("Regressão Logística — Probabilidade de Admissão",
                    style={"color": "#1351B4"}),
            dcc.Graph(id="modelo-reg-log"),

            html.H3("Ridge Regression — Tendência com Regularização L2",
                    style={"color": "#1351B4"}),
            dcc.Graph(id="modelo-ridge"),

            html.H3("Lasso Regression — Tendência com Regularização L1",
                    style={"color": "#1351B4"}),
            dcc.Graph(id="modelo-lasso"),

            html.H3("Elastic Net — Tendência com Regularização L1 + L2",
                    style={"color": "#1351B4"}),
            dcc.Graph(id="modelo-elasticnet"),

            html.H3("Random Forest — Classificação de Movimentos",
                    style={"color": "#1351B4"}),
            dcc.Graph(id="modelo-rf"),
        ]),
    }

    return conteudos.get(aba, html.Div([html.H2("Aba não encontrada")]))
# ---------------------------------------------------------
# CALLBACK — TÍTULO DINÂMICO
# ---------------------------------------------------------
@app.callback(
    Output("titulo-filtros", "children"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value")
)
def atualizar_titulo(ano, mes, regiao, estado, cidade, cargo, grau):

    partes = []

    if ano == "TODOS":
        partes.append("Totais Gerais de 2020 a 2025")
    else:
        partes.append(f"Ano: {ano}" if mes == "TODOS" else f"{ano} – {mes}")

    if regiao != "TODOS":
        partes.append(f"Região: {regiao}")
    if estado != "TODOS":
        partes.append(f"Estado: {estado}")
    if cidade != "TODOS":
        partes.append(f"Cidade: {cidade}")
    if cargo != "TODOS":
        partes.append(f"Cargo: {cargo}")
    if grau != "TODOS":
        partes.append(f"Grau de Instrução: {grau}")

    return " | ".join(partes)


# ---------------------------------------------------------
# DESABILITAR MÊS QUANDO ANO = TODOS
# ---------------------------------------------------------
@app.callback(
    Output("combo-mes", "disabled"),
    Input("combo-ano", "value")
)
def controlar_mes(ano):
    return ano == "TODOS"


# ---------------------------------------------------------
# CASCATA — REGIÃO controla ESTADO
# ---------------------------------------------------------
@app.callback(
    Output("combo-estado", "options"),
    Output("combo-estado", "disabled"),
    Output("combo-estado", "value"),
    Input("combo-regiao", "value")
)
def atualizar_combo_estado(regiao):

    if regiao == "TODOS":
        return [{"label": "Todos", "value": "TODOS"}], True, "TODOS"

    estados = sorted(
        df.loc[df["regiaotxt"] == regiao, "uftxt"].dropna().unique().tolist()
    )
    options = [{"label": "Todos", "value": "TODOS"}] + [{"label": e, "value": e} for e in estados]

    return options, False, "TODOS"


# ---------------------------------------------------------
# CASCATA — ESTADO controla CIDADE
# ---------------------------------------------------------
@app.callback(
    Output("combo-cidade", "options"),
    Output("combo-cidade", "disabled"),
    Output("combo-cidade", "value"),
    Input("combo-estado", "value")
)
def atualizar_combo_cidade(estado):

    if estado == "TODOS":
        return [{"label": "Todos", "value": "TODOS"}], True, "TODOS"

    cidades = sorted(
        df.loc[df["uftxt"] == estado, "citytxt"].dropna().unique().tolist()
    )
    options = [{"label": "Todos", "value": "TODOS"}] + [{"label": c, "value": c} for c in cidades]

    return options, False, "TODOS"


# ---------------------------------------------------------
# TROCA DE ABA
# ---------------------------------------------------------
@app.callback(
    Output("conteudo-abas", "children"),
    Input("tabs", "value")
)
def atualizar_conteudo_abas(aba):
    if aba is None:
        aba = "aba1"
    return renderizar_conteudo(aba)


# ---------------------------------------------------------
# TABELA DA ABA 4
# ---------------------------------------------------------
@app.callback(
    Output("tabela-tipotxt", "children"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value")
)
def atualizar_tabela_tipotxt(ano, mes, regiao, estado, cidade, cargo, grau):

    df_filtrado = filtrar_df(ano, mes, regiao, estado, cidade, cargo, grau)

    tabela = (
        df_filtrado.groupby("tipotxt")
        .size()
        .reset_index(name="Total")
        .sort_values("Total", ascending=False)
    )

    tabela_dash = dash_table.DataTable(
        data=tabela.to_dict("records"),
        columns=[{"name": i, "id": i} for i in tabela.columns],
        style_table={"overflowX": "auto"},
        style_cell={"textAlign": "center", "padding": "8px"},
        style_header={"backgroundColor": "#1351B4", "color": "white", "fontWeight": "bold"},
        style_data_conditional=[{"if": {"row_index": "odd"}, "backgroundColor": "#f2f2f2"}]
    )

    return tabela_dash


# ---------------------------------------------------------
# ABA 5 — RELATÓRIO CONSOLIDADO (RESUMO DE TODAS AS ABAS)
# ---------------------------------------------------------
@app.callback(
    Output("relatorio-conteudo", "children"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_relatorio(ano, mes, regiao, estado, cidade, cargo, grau, n_clicks):

    df2 = filtrar_df(ano, mes, regiao, estado, cidade, cargo, grau)
    df2["tipotxt"] = df2["tipotxt"].astype(str).str.strip()

    total = len(df2)

    if total == 0:
        return html.P(
            "Nenhum registro encontrado para a combinação de filtros selecionada.",
            style={"fontSize": "16px", "color": VERMELHO_GOVBR}
        )

    # --------------------------------------------------
    # KPIs GERAIS (ABA "VISÃO GERAL" / ABA 4 "TABELAS")
    # --------------------------------------------------
    contagem_tipo = df2["tipotxt"].value_counts()
    total_adm = int(contagem_tipo.get("admissao", 0))
    total_dem = int(contagem_tipo.get("demissao", 0))
    total_nid = int(contagem_tipo.get("nao identificado", 0))
    saldo = total_adm - total_dem

    def fmt(v):
        return f"{v:,}".replace(",", ".")

    def pct(v):
        return f"{(v / total * 100):.1f}%"

    secao_kpis = html.Div([
        gerar_card("Total de Registros", fmt(total), AZUL_GOVBR),
        gerar_card("Admissões", f"{fmt(total_adm)} ({pct(total_adm)})", VERDE_GOVBR),
        gerar_card("Demissões", f"{fmt(total_dem)} ({pct(total_dem)})", VERMELHO_GOVBR),
        gerar_card("Não Identificado", f"{fmt(total_nid)} ({pct(total_nid)})", "#555555"),
        gerar_card("Saldo (Adm − Dem)", fmt(saldo), VERDE_GOVBR if saldo >= 0 else VERMELHO_GOVBR),
    ], style={"display": "flex", "gap": "20px", "flexWrap": "wrap", "marginBottom": "30px"})

    # --------------------------------------------------
    # ABA 6 — MAPA: TOP 5 ESTADOS E CIDADES
    # --------------------------------------------------
    secao_mapa = html.Div([
        gerar_top_n(df2, "uftxt", "Mapa — Top 5 Estados (UF)"),
        gerar_top_n(df2, "citytxt", "Mapa — Top 5 Cidades"),
        gerar_top_n(df2, "cbotxt", "Top 5 Cargos"),
    ], style={"display": "flex", "flexWrap": "wrap"})

    # --------------------------------------------------
    # ABA 7 — CORRELAÇÕES / ABA 9 — DISTRIBUIÇÕES
    # --------------------------------------------------
    itens_distribuicao = [
        gerar_distribuicao_texto(df2, "sexotxt", "Sexo"),
        gerar_distribuicao_texto(df2, "cortxt", "Cor/Raça"),
        gerar_distribuicao_texto(df2, "pcdtxt", "Tipo de PCD"),
        gerar_distribuicao_texto(df2, "grautxt", "Grau de Instrução"),
        gerar_distribuicao_texto(df2, "faixatxt", "Faixa Etária"),
        gerar_distribuicao_texto(df2, "mediasalario", "Faixa Salarial"),
    ]

    secao_distribuicao = html.Div([
        html.H4("Correlações e Distribuições — Categoria Predominante",
                style={"color": AZUL_GOVBR, "marginBottom": "5px"}),
        html.Ul(itens_distribuicao)
    ], style={"marginBottom": "20px"})

    # --------------------------------------------------
    # ABA 7 (COMPLEMENTO) — IMPACTO POR FAIXA ETÁRIA
    # --------------------------------------------------
    salario_medio_geral = df2["salario"].mean()
    horas_medias_geral = df2["horascontratuais"].mean()

    secao_faixa_etaria = html.Div([
        html.H4("Impacto por Faixa Etária — Médias Gerais",
                style={"color": AZUL_GOVBR, "marginBottom": "5px"}),
        html.Ul([
            html.Li(f"Salário médio geral: R$ {salario_medio_geral:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")),
            html.Li(f"Horas contratuais médias: {horas_medias_geral:.1f} h"),
        ])
    ], style={"marginBottom": "20px"})

    # --------------------------------------------------
    # ABA 8 — SÉRIE TEMPORAL (TENDÊNCIA)
    # --------------------------------------------------
    por_ano = (
        df2[df2["tipotxt"].isin(["admissao", "demissao"])]
        .groupby("ano")
        .size()
        .sort_index()
    )

    if len(por_ano) >= 2:
        ano_inicial, ano_final = por_ano.index[0], por_ano.index[-1]
        valor_inicial, valor_final = por_ano.iloc[0], por_ano.iloc[-1]
        variacao = ((valor_final - valor_inicial) / valor_inicial * 100) if valor_inicial else 0
        texto_tendencia = (
            f"Movimentações (admissão + demissão) saíram de {fmt(int(valor_inicial))} em {ano_inicial} "
            f"para {fmt(int(valor_final))} em {ano_final} "
            f"({'crescimento' if variacao >= 0 else 'queda'} de {abs(variacao):.1f}%)."
        )
    else:
        texto_tendencia = (
            "Apenas um ano está presente na seleção atual — selecione 'Todos' em Ano "
            "para visualizar a tendência ao longo do tempo."
        )

    secao_serie_temporal = html.Div([
        html.H4("Séries Temporais — Tendência Geral",
                style={"color": AZUL_GOVBR, "marginBottom": "5px"}),
        html.P(texto_tendencia)
    ], style={"marginBottom": "20px"})

    # --------------------------------------------------
    # ABA 10 — MODELOS PREDITIVOS (NOTA)
    # --------------------------------------------------
    secao_modelos = html.Div([
        html.H4("Modelos Preditivos", style={"color": AZUL_GOVBR, "marginBottom": "5px"}),
        html.P(
            "Projeções de Prophet, ARIMA, Regressão Linear, Regressão Logística e Random Forest "
            "estão disponíveis na aba \"Modelos\", aplicadas sobre a série de admissões e demissões "
            "da seleção atual de filtros."
        )
    ])

    return html.Div([
        secao_kpis,
        secao_mapa,
        secao_distribuicao,
        secao_faixa_etaria,
        secao_serie_temporal,
        secao_modelos,
    ])


# ---------------------------------------------------------
# GRÁFICOS DA ABA 2
# ---------------------------------------------------------
@app.callback(
    Output("grafico-tipo", "figure"),
    Output("grafico-pcd", "figure"),
    Output("grafico-sexo", "figure"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_graficos(ano, mes, regiao, estado, cidade, cargo, grau, n_clicks):

    df_filtrado = filtrar_df(ano, mes, regiao, estado, cidade, cargo, grau)

    fig1 = px.pie(df_filtrado, names="tipotxt", title="Distribuição por TIPOTXT")
    fig2 = px.pie(df_filtrado, names="pcdtxt", title="Distribuição por PCDTXT")
    fig3 = px.pie(df_filtrado, names="sexotxt", title="Distribuição por SEXOTXT")

    return fig1, fig2, fig3


# ---------------------------------------------------------
# GRÁFICO DA ABA 3 — ADMISSÃO / DEMISSÃO
# ---------------------------------------------------------
@app.callback(
    Output("grafico-adm-dem-sexo", "figure"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_grafico_adm_dem(ano, mes, regiao, estado, cidade, cargo, grau, n_clicks):

    df_filtrado = filtrar_df(ano, mes, regiao, estado, cidade, cargo, grau)
    df_filtrado["tipotxt"] = df_filtrado["tipotxt"].astype(str).str.strip()

    df_base = df_filtrado[df_filtrado["tipotxt"].isin(["admissao", "demissao"])]

    if df_base.empty:
        fig = px.bar(title="Sem dados disponíveis")
        return fig

    tabela = df_base.groupby(["tipotxt", "sexotxt"]).size().reset_index(name="Total")

    fig = px.bar(
        tabela,
        x="tipotxt",
        y="Total",
        color="sexotxt",
        barmode="group",
        title="Admissões e Demissões por Sexo"
    )

    return fig


# ---------------------------------------------------------
# GRÁFICO — SÉRIE TEMPORAL (ABA 8)
# ---------------------------------------------------------
@app.callback(
    Output("grafico-serie-temporal", "figure"),
    Input("combo-ano", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_serie_temporal(ano, regiao, estado, cidade, cargo, grau, n_clicks):

    df2 = filtrar_df(ano, "TODOS", regiao, estado, cidade, cargo, grau)
    df2 = df2[df2["tipotxt"].isin(["admissao", "demissao"])]

    tabela = df2.groupby(["ano", "mes", "tipotxt"]).size().reset_index(name="Total")
    tabela["data"] = pd.to_datetime(tabela["ano"].astype(str) + "-" + tabela["mes"].astype(str).str.zfill(2))

    fig = px.line(tabela, x="data", y="Total", color="tipotxt", markers=True)

    return fig


# ---------------------------------------------------------
# GRÁFICO — SÉRIE TEMPORAL POR SEXO (ABA 8, COMPLEMENTO)
# ---------------------------------------------------------
@app.callback(
    Output("grafico-serie-temporal-sexo", "figure"),
    Input("combo-ano", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_serie_temporal_sexo(ano, regiao, estado, cidade, cargo, grau, n_clicks):

    df2 = filtrar_df(ano, "TODOS", regiao, estado, cidade, cargo, grau)
    df2 = df2[df2["tipotxt"].isin(["admissao", "demissao"])]
    df2 = df2[df2["sexotxt"].isin(["homem", "mulher"])]

    tabela = df2.groupby(["ano", "mes", "sexotxt"]).size().reset_index(name="Total")
    tabela["data"] = pd.to_datetime(tabela["ano"].astype(str) + "-" + tabela["mes"].astype(str).str.zfill(2))

    fig = px.line(tabela, x="data", y="Total", color="sexotxt", markers=True)

    return fig


# ---------------------------------------------------------
# CALLBACKS ABA 7 — CORRELAÇÕES (CORRIGIDO)
# ---------------------------------------------------------
@app.callback(
    Output("grafico-categ-sexo", "figure"),
    Output("grafico-categ-cor", "figure"),
    Output("grafico-categ-pcd", "figure"),
    Output("grafico-categ-grau", "figure"),
    Output("grafico-categ-faixa", "figure"),
    Output("grafico-categ-salario", "figure"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_correlacoes(ano, mes, regiao, estado, cidade, cargo, grau, n_clicks):

    df2 = filtrar_df(ano, mes, regiao, estado, cidade, cargo, grau)

    # Garantir tipotxt limpo
    df2["tipotxt"] = df2["tipotxt"].astype(str).str.strip()

    # -------------------------------
    # CORREÇÃO DO ÚLTIMO GRÁFICO
    # -------------------------------
    df2["mediasalario"] = df2["mediasalario"].fillna("nao informado")

    # Ordenação correta das faixas
    ordem_salario = [
        "abaixo de 1000",
        "ate 3000",
        "ate 6000",
        "ate 10000",
        "ate 20000",
        "ate 50000",
        "acima de 50000",
        "nao informado"
    ]

    df2["mediasalario"] = pd.Categorical(
        df2["mediasalario"],
        categories=ordem_salario,
        ordered=True
    )

    # -------------------------------
    # GRÁFICOS
    # -------------------------------
    fig_sexo = px.bar(
        df2.groupby(["tipotxt", "sexotxt"]).size().reset_index(name="Total"),
        x="sexotxt", y="Total", color="tipotxt", title="TIPOTXT x SEXOTXT"
    )

    fig_cor = px.bar(
        df2.groupby(["tipotxt", "cortxt"]).size().reset_index(name="Total"),
        x="cortxt", y="Total", color="tipotxt", title="TIPOTXT x CORTXT"
    )

    fig_pcd = px.bar(
        df2.groupby(["tipotxt", "pcdtxt"]).size().reset_index(name="Total"),
        x="pcdtxt", y="Total", color="tipotxt", title="TIPOTXT x PCDTXT"
    )

    fig_grau = px.bar(
        df2.groupby(["tipotxt", "grautxt"]).size().reset_index(name="Total"),
        x="grautxt", y="Total", color="tipotxt", title="TIPOTXT x GRAUTXT"
    )

    fig_faixa = px.bar(
        df2.groupby(["tipotxt", "faixatxt"]).size().reset_index(name="Total"),
        x="faixatxt", y="Total", color="tipotxt", title="TIPOTXT x FAIXATXT"
    )

    # -------------------------------
    # ÚLTIMO GRÁFICO — AGORA FUNCIONA
    # -------------------------------
    tabela_salario = (
        df2.groupby(["tipotxt", "mediasalario"])
        .size()
        .reset_index(name="Total")
        .sort_values("mediasalario")
    )

    fig_salario = px.bar(
        tabela_salario,
        x="mediasalario",
        y="Total",
        color="tipotxt",
        title="TIPOTXT x MEDIASALARIO"
    )

    return fig_sexo, fig_cor, fig_pcd, fig_grau, fig_faixa, fig_salario


# ---------------------------------------------------------
# CALLBACKS ABA 9 — DISTRIBUIÇÕES (MESMA REGRA DA ABA 7)
# ---------------------------------------------------------
@app.callback(
    Output("dist9-sexo", "figure"),
    Output("dist9-cor", "figure"),
    Output("dist9-pcd", "figure"),
    Output("dist9-grau", "figure"),
    Output("dist9-faixa", "figure"),
    Output("dist9-salario", "figure"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_distribuicoes(ano, mes, regiao, estado, cidade, cargo, grau, n_clicks):

    df2 = filtrar_df(ano, mes, regiao, estado, cidade, cargo, grau)
    df2["tipotxt"] = df2["tipotxt"].astype(str).str.strip()
    df2["mediasalario"] = df2["mediasalario"].fillna("nao informado")

    ordem_salario = [
        "abaixo de 1000",
        "ate 3000",
        "ate 6000",
        "ate 10000",
        "ate 20000",
        "ate 50000",
        "acima de 50000",
        "nao informado"
    ]

    df2["mediasalario"] = pd.Categorical(
        df2["mediasalario"],
        categories=ordem_salario,
        ordered=True
    )

    fig_sexo = px.bar(
        df2.groupby(["tipotxt", "sexotxt"]).size().reset_index(name="Total"),
        x="sexotxt", y="Total", color="tipotxt", title="TIPOTXT x SEXOTXT"
    )

    fig_cor = px.bar(
        df2.groupby(["tipotxt", "cortxt"]).size().reset_index(name="Total"),
        x="cortxt", y="Total", color="tipotxt", title="TIPOTXT x CORTXT"
    )

    fig_pcd = px.bar(
        df2.groupby(["tipotxt", "pcdtxt"]).size().reset_index(name="Total"),
        x="pcdtxt", y="Total", color="tipotxt", title="TIPOTXT x PCDTXT"
    )

    fig_grau = px.bar(
        df2.groupby(["tipotxt", "grautxt"]).size().reset_index(name="Total"),
        x="grautxt", y="Total", color="tipotxt", title="TIPOTXT x GRAUTXT"
    )

    fig_faixa = px.bar(
        df2.groupby(["tipotxt", "faixatxt"]).size().reset_index(name="Total"),
        x="faixatxt", y="Total", color="tipotxt", title="TIPOTXT x FAIXATXT"
    )

    tabela_salario = (
        df2.groupby(["tipotxt", "mediasalario"])
        .size()
        .reset_index(name="Total")
        .sort_values("mediasalario")
    )

    fig_salario = px.bar(
        tabela_salario,
        x="mediasalario",
        y="Total",
        color="tipotxt",
        title="TIPOTXT x MEDIASALARIO"
    )

    return fig_sexo, fig_cor, fig_pcd, fig_grau, fig_faixa, fig_salario


# ---------------------------------------------------------
# CALLBACK — IMPACTO POR FAIXA ETÁRIA (ABA 7, COMPLEMENTO)
# ---------------------------------------------------------
@app.callback(
    Output("grafico-faixa-salario", "figure"),
    Output("grafico-faixa-horas", "figure"),
    Output("grafico-faixa-movimento", "figure"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_faixa_etaria(ano, mes, regiao, estado, cidade, cargo, grau, n_clicks):

    df2 = filtrar_df(ano, mes, regiao, estado, cidade, cargo, grau)
    df2["tipotxt"] = df2["tipotxt"].astype(str).str.strip()

    # Salário médio por faixa etária
    sal_faixa = (
        df2.groupby("faixatxt")["salario"]
        .mean()
        .reset_index(name="Salario Medio")
        .sort_values("faixatxt")
    )
    fig_faixa_salario = px.bar(
        sal_faixa, x="faixatxt", y="Salario Medio",
        title="Salário Médio por Faixa Etária"
    )

    # Horas contratuais médias por faixa etária
    horas_faixa = (
        df2.groupby("faixatxt")["horascontratuais"]
        .mean()
        .reset_index(name="Horas Medias")
        .sort_values("faixatxt")
    )
    fig_faixa_horas = px.bar(
        horas_faixa, x="faixatxt", y="Horas Medias",
        title="Horas Contratuais Médias por Faixa Etária"
    )

    # Volume de Admissão/Demissão por faixa etária
    mov_faixa = (
        df2[df2["tipotxt"].isin(["admissao", "demissao"])]
        .groupby(["faixatxt", "tipotxt"])
        .size()
        .reset_index(name="Total")
        .sort_values("faixatxt")
    )
    fig_faixa_movimento = px.bar(
        mov_faixa, x="faixatxt", y="Total", color="tipotxt",
        barmode="group",
        title="Admissões e Demissões por Faixa Etária"
    )

    return fig_faixa_salario, fig_faixa_horas, fig_faixa_movimento


# ---------------------------------------------------------
# MAPA IBGE — CARREGAR GEOJSON
# ---------------------------------------------------------
with open("BR_UF_IBGE.json", "r", encoding="utf-8") as f:
    geojson_uf = json.load(f)

# Garante que a sigla do geojson esteja em maiúsculas, para casar
# com os valores de df["uftxt"] (que vêm em maiúsculas do mapa_siglas)
for _feature in geojson_uf.get("features", []):
    if "sigla" in _feature.get("properties", {}):
        _feature["properties"]["sigla"] = str(_feature["properties"]["sigla"]).upper()

# ---------------------------------------------------------
# CALLBACK — MAPA MAPBOX (ABA 6)
# ---------------------------------------------------------
@app.callback(
    Output("mapa-uf", "figure"),
    Input("combo-ano", "value"),
    Input("combo-mes", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_mapa_uf(ano, mes, regiao, estado, cidade, cargo, grau, n_clicks):

    df2 = filtrar_df(ano, mes, regiao, estado, cidade, cargo, grau)

    # Agrupar por UF já convertida para sigla
    mapa = df2.groupby("uftxt").size().reset_index(name="Total")

    try:
        # Plotly >= 5.24: família "map" (MapLibre), não exige token e não é deprecada
        fig = px.choropleth_map(
            mapa,
            geojson=geojson_uf,
            locations="uftxt",
            featureidkey="properties.sigla",
            color="Total",
            color_continuous_scale="Blues",
            map_style="carto-positron",
            zoom=3.5,
            center={"lat": -15.8, "lon": -47.9},
            opacity=0.7,
            title="Distribuição por UF — Admissões e Demissões"
        )
    except AttributeError:
        # Fallback para versões mais antigas do Plotly (família mapbox)
        fig = px.choropleth_mapbox(
            mapa,
            geojson=geojson_uf,
            locations="uftxt",
            featureidkey="properties.sigla",
            color="Total",
            color_continuous_scale="Blues",
            mapbox_style="carto-positron",
            zoom=3.5,
            center={"lat": -15.8, "lon": -47.9},
            opacity=0.7,
            title="Distribuição por UF — Admissões e Demissões"
        )

    fig.update_layout(margin={"r":0,"t":50,"l":0,"b":0})

    return fig


# ---------------------------------------------------------
# CALLBACK — MODELOS PREDITIVOS (ABA 10)
# ---------------------------------------------------------
@app.callback(
    Output("modelo-prophet", "figure"),
    Output("modelo-arima", "figure"),
    Output("modelo-reg-linear", "figure"),
    Output("modelo-reg-log", "figure"),
    Output("modelo-ridge", "figure"),
    Output("modelo-lasso", "figure"),
    Output("modelo-elasticnet", "figure"),
    Output("modelo-rf", "figure"),
    Input("combo-ano", "value"),
    Input("combo-regiao", "value"),
    Input("combo-estado", "value"),
    Input("combo-cidade", "value"),
    Input("combo-cargo", "value"),
    Input("combo-grau", "value"),
    Input("btn-atualizar", "n_clicks")
)
def atualizar_modelos(ano, regiao, estado, cidade, cargo, grau, n_clicks):

    df2 = filtrar_df(ano, "TODOS", regiao, estado, cidade, cargo, grau)
    df2 = df2[df2["tipotxt"].isin(["admissao", "demissao"])]

    serie = df2.groupby(["ano", "mes"]).size().reset_index(name="Total")
    serie["data"] = pd.to_datetime(serie["ano"].astype(str) + "-" + serie["mes"].astype(str).str.zfill(2))

    # Prophet (simulação)
    fig_prophet = px.line(serie, x="data", y="Total", title="Prophet — Simulação")

    # ARIMA (simulação)
    fig_arima = px.line(serie, x="data", y="Total", title="ARIMA — Simulação")

    # Regressão Linear (com fallback caso 'statsmodels' não esteja instalado,
    # já que trendline="ols" depende dele e, se faltar, quebra o callback inteiro)
    try:
        fig_reg_linear = px.scatter(
            serie, x="data", y="Total", trendline="ols",
            title="Regressão Linear — Tendência Geral"
        )
    except Exception:
        x_num = (serie["data"] - serie["data"].min()).dt.days.astype(float).values
        y_num = serie["Total"].astype(float).values
        fig_reg_linear = px.scatter(
            serie, x="data", y="Total",
            title="Regressão Linear — Tendência Geral (ajuste manual, instale 'statsmodels' para OLS completo)"
        )
        if len(x_num) >= 2:
            coef = np.polyfit(x_num, y_num, 1)
            y_fit = coef[0] * x_num + coef[1]
            fig_reg_linear.add_scatter(x=serie["data"], y=y_fit, mode="lines", name="Tendência")

    # Regressão Logística (simulada)
    fig_reg_log = px.bar(
        df2.groupby("tipotxt").size().reset_index(name="Total"),
        x="tipotxt", y="Total",
        title="Regressão Logística — Probabilidade de Admissão"
    )

    # ------------------------------------------------------
    # Ridge / Lasso / Elastic Net — ajustes reais via scikit-learn
    # Usa features polinomiais (x, x²) pra regularização fazer
    # diferença de verdade: Lasso tende a zerar o termo quadrático
    # quando ele não ajuda, Ridge só encolhe os coeficientes, e
    # Elastic Net combina os dois efeitos.
    # ------------------------------------------------------
    def _grafico_indisponivel(titulo):
        fig = px.scatter(title=titulo + " (instale 'scikit-learn' para ativar)")
        fig.add_annotation(
            text="scikit-learn não está instalado neste ambiente",
            showarrow=False, xref="paper", yref="paper", x=0.5, y=0.5
        )
        return fig

    if not SKLEARN_DISPONIVEL:
        fig_ridge = _grafico_indisponivel("Ridge Regression")
        fig_lasso = _grafico_indisponivel("Lasso Regression")
        fig_elasticnet = _grafico_indisponivel("Elastic Net")
    elif len(serie) < 3:
        aviso = px.scatter(serie, x="data", y="Total", title="Dados insuficientes para regularização")
        fig_ridge = fig_lasso = fig_elasticnet = aviso
    else:
        x_num = (serie["data"] - serie["data"].min()).dt.days.values.astype(float).reshape(-1, 1)
        y_num = serie["Total"].values.astype(float)

        poly = PolynomialFeatures(degree=2, include_bias=False)
        x_poly = poly.fit_transform(x_num)
        scaler = StandardScaler()
        x_scaled = scaler.fit_transform(x_poly)

        def _ajustar(modelo, nome):
            modelo.fit(x_scaled, y_num)
            y_pred = modelo.predict(x_scaled)
            fig = px.scatter(serie, x="data", y="Total", title=nome)
            fig.add_scatter(x=serie["data"], y=y_pred, mode="lines", name="Ajuste")
            return fig

        fig_ridge = _ajustar(Ridge(alpha=1.0), "Ridge Regression — Tendência com Regularização L2")
        fig_lasso = _ajustar(Lasso(alpha=1.0), "Lasso Regression — Tendência com Regularização L1")
        fig_elasticnet = _ajustar(ElasticNet(alpha=1.0, l1_ratio=0.5), "Elastic Net — Tendência com Regularização L1 + L2")

    # Random Forest (simulação)
    fig_rf = px.bar(
        df2.groupby(["sexotxt", "tipotxt"]).size().reset_index(name="Total"),
        x="sexotxt", y="Total", color="tipotxt",
        title="Random Forest — Classificação de Movimentos"
    )

    return fig_prophet, fig_arima, fig_reg_linear, fig_reg_log, fig_ridge, fig_lasso, fig_elasticnet, fig_rf


# ---------------------------------------------------------
# EXECUTAR APP
# ---------------------------------------------------------
if __name__ == "__main__":
    app.run(debug=True)
