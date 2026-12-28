# Dados próprios: meteorologia, índices e planilhas internas

Ponha aqui um CSV e ele vira uma série da central: aparece em **Séries**, no Python e, se você marcar, entra na conta de **Anos de similaridade**.

## Passo a passo

1. Copie `_modelo.csv` com outro nome, por exemplo `chuva_bacias.csv`. Arquivos que começam com `_` são ignorados.
2. Preencha uma linha por data e local:

   ```
   data;local;valor
   2026-12-01;Grande;12,4
   2026-12-01;Paranaíba;8,1
   ```

3. Copie `_modelo.json` com o mesmo nome do CSV (`chuva_bacias.json`) e descreva a série.
4. Rode `central.bat montar`, ou clique em **Atualizar** na central. Erros aparecem na página **Fontes**, com a linha que causou o problema.

## O CSV

| Coluna | O que aceita |
|---|---|
| `data` | `2026-12-01`, `01/12/2026`, `2026-12` ou, com hora, `2026-12-01 13:00` |
| `local` | Bacia, subsistema, estação. Pode faltar: a série fica com um local só |
| `valor` | `12,4`, `1.234,5` ou `12.4`. Pode haver mais de uma coluna, com o nome que quiser |

Um ponto sem vírgula é decimal: `1.234` é lido como 1,234, não como mil duzentos e trinta e quatro. O separador pode ser `;`, `,` ou tabulação. Linhas repetidas para a mesma data e local viram média.

## O JSON

| Campo | Para que serve |
|---|---|
| `nome`, `grupo`, `fonte`, `unidade`, `nota` | O que a tela mostra |
| `frequencia` | `diaria`, `semanal`, `mensal` ou `horaria` |
| `dimensao` | O que é o `local`: Bacia, Subsistema, Região |
| `agregacao` | Como resumir em um mês: `media`, `soma` (chuva) ou `ultimo` (estoque) |
| `fator` | `true` põe a série na conta de Anos de similaridade. Com várias colunas, escreva o nome da coluna |
| `campos` | Opcional, para várias colunas: `{"chuva": {"nome": "Chuva", "unidade": "mm", "casas": 1, "agregacao": "soma"}}` |

## Para a série servir de fator

- Traga o histórico inteiro que tiver. A comparação vai até 1970, e um ano só entra se tiver pelo menos 60% dos dados da janela.
- Use valores comparáveis entre anos. Chuva em mm serve; previsão que muda de modelo a cada ano, não.
- O fator entra na receita **Hidrologia e clima** com peso 1, o mesmo da ENA, dividido entre os locais do arquivo. Em **Pesos próprios** você muda o peso.
- A tabela “Qual receita acertou mais no histórico” mostra se o fator ajudou.

## O que ainda não vem pronto

Chuva diária, previsão de chuva para os próximos dias e temperatura. O ONS descontinuou o conjunto “Precipitação Diária Observada”, que só cobre 2020 e 2021, e esta pasta é a porta de entrada.

A central já baixa sozinha os índices climáticos, a chuva mensal por bacia desde 1950 e a previsão sazonal do NMME e dos modelos europeus: estão em Séries, no grupo Clima.

Nada desta pasta sai na cópia de leitura (`central.bat exportar`).
