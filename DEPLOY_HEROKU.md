# Deploy do Painel PCD no Heroku

## Arquivos novos (já inclusos neste pacote)

| Arquivo            | Função                                                        |
|---------------------|----------------------------------------------------------------|
| `Procfile`          | Diz ao Heroku como iniciar o app: `web: gunicorn app:server`  |
| `runtime.txt`        | Fixa a versão do Python (3.12.7)                              |
| `requirements.txt`   | Dependências, agora com `gunicorn`                            |
| `.gitignore`         | Impede que o `Pcd2026.csv` (366MB) vá pro repositório          |
| `app.json`           | Metadados p/ deploy via "Deploy to Heroku" e Config Vars       |

## ⚠️ Problema real: o CSV de 366MB não cabe no slug do Heroku

O Heroku tem um limite de **500MB comprimidos** por slug (o pacote
final que ele roda). Só o `Pcd2026.csv` já usa boa parte disso, e
somado a pandas + plotly + dash + numpy + statsmodels, **não cabe**.

**Solução aplicada no `app.py`:** o CSV não vai para o Git. No boot
do dyno, se `Pcd2026.csv` não existir localmente, o app baixa
automaticamente de uma URL definida na variável de ambiente
`CSV_URL`:

```python
CSV_URL = os.environ.get("CSV_URL")
if not os.path.exists(CSV_FILE) and CSV_URL:
    urllib.request.urlretrieve(CSV_URL, CSV_FILE)
```

Você precisa hospedar o `Pcd2026.csv` em algum lugar com link direto
de download público (ou com token na própria URL):

- **Amazon S3** (bucket público ou URL pré-assinada de longa duração)
- **Dropbox**: pegue o link de compartilhamento e troque `dl=0` por `dl=1`
- **Google Drive**: `https://drive.google.com/uc?export=download&id=SEU_ID`
- **Supabase Storage / Backblaze B2 / qualquer storage com URL direta**

## ⚠️ Problema real: memória (RAM)

O dataframe original consumia **~1,5GB de RAM** só para carregar,
e o `filtrar_df()` fazia uma cópia completa do dataframe a cada
callback — inviável nos dynos mais baratos do Heroku (Eco/Basic/
Standard-1X = 512MB).

**Já corrigido no `app.py` desta entrega:**
- Carrega só as 15 colunas realmente usadas pelo painel (de 43 no CSV original)
- Colunas de texto repetitivas (UF, cidade, cargo, sexo, cor, etc.) viraram `category`
- Colunas numéricas foram reduzidas para os menores tipos possíveis (`int16`, `float32`)
- `horascontratuais` é convertido para numérico uma única vez no carregamento (antes era refeito em cada callback)
- `filtrar_df()` não copia mais o dataframe inteiro antes de filtrar

**Resultado testado contra o CSV real: 1.499MB → 116MB (redução de ~92%).**

Mesmo assim, recomendo o dyno **Standard-2X (1GB de RAM)** como
mínimo confortável — o `app.json` já vem configurado com esse
tamanho. Standard-1X (512MB) pode funcionar, mas com pouca margem
para os workers do gunicorn e os múltiplos filtros ativos ao mesmo
tempo.

## Passo a passo

### 1. Pré-requisitos
```bash
# Instale o Heroku CLI: https://devcenter.heroku.com/articles/heroku-cli
heroku login
```

### 2. Hospede o CSV externamente
Suba o `Pcd2026.csv` para S3/Dropbox/Drive e anote a URL de download direto.

### 3. Organize a pasta local
```
painel-pcd/
├── app.py
├── requirements.txt
├── Procfile
├── runtime.txt
├── .gitignore
├── app.json
├── BR_UF_IBGE.json
└── assets/
    ├── logo_pcd.jpg
    ├── pix.png
    └── yneo.mp4
```
(Não coloque o `Pcd2026.csv` aqui — ele é baixado no boot via `CSV_URL`.)

### 4. Git + Heroku
```bash
cd painel-pcd
git init
git add .
git commit -m "Deploy inicial do Painel PCD"

heroku create painel-pcd        # ou o nome que preferir
heroku config:set CSV_URL="https://sua-url-direta/Pcd2026.csv"

# Dyno com memória suficiente (ver seção acima)
heroku ps:resize web=standard-2x

git push heroku main            # ou master, dependendo do seu branch
```

### 5. Abrir o app
```bash
heroku open
```

### 6. Acompanhar logs (importante no primeiro boot, por causa do download do CSV)
```bash
heroku logs --tail
```

## Checklist de produção

- [ ] `debug=True` no `app.run()` final do `app.py` é só para uso
      local — o Procfile usa gunicorn e ignora esse bloco, então não
      precisa mexer, mas se quiser deixar explícito, pode trocar por
      `app.run(debug=os.environ.get("DASH_DEBUG") == "1")`.
- [ ] Confirme que `CSV_URL` está configurada: `heroku config`
- [ ] Se o app cair com erro de memória (`R14` nos logs), suba o
      tamanho do dyno: `heroku ps:resize web=performance-m`
- [ ] O vídeo (`yneo.mp4`, ~9,8MB) e as imagens do rodapé vão no
      slug normalmente — são pequenos, sem necessidade de storage
      externo.
