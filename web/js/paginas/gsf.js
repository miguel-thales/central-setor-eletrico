// GSF: quanto as hidrelétricas do MRE geraram da garantia física do mês, e quanto a diferença custa para quem vendeu tudo.
import { h, dados, num, sinal, mes, ms, data, dia, MESES_LONGOS, cabeca, secao, tabela } from '../nucleo.js';
import { grafico } from '../graficos.js';
import { largo } from '../partes.js';
import { fatos, notas, mesAno } from '../clima/comum.js';

const REF = 'gsf.mensal', FONTE = 'ONS (geração) e CCEE (garantia física e PLD); cálculo da central', t = (m) => ms(`${m}-01`);

const mensal = (r) => largo(grafico({
  titulo: 'GSF do MRE, mês a mês', sub: `Geração das hidrelétricas em % da garantia física sazonalizada.${r.ate.startsWith(r.meses.at(-1).mes) ? ` ${mesAno(`${r.meses.at(-1).mes}-01`)} vai até ${data(r.ate)}.` : ''}`, ref: REF, fonte: `${FONTE}; GSF contabilizado: CCEE, InfoMercado`, unidade: '% da garantia física', casas: 1, altura: 280,
  x: r.meses.map((m) => t(m.mes)), nomeX: 'Mês', formatoX: mes, refs: [{ nome: 'Garantia física', valor: 100, casas: 0 }],
  series: [{ nome: 'Estimativa da central', v: r.meses.map((m) => m.gsf), cor: 'var(--agua)', tipo: 'coluna' }, { nome: 'Contabilizado pela CCEE', v: r.meses.map((m) => m.oficial), cor: 'var(--tinta)' }],
}));

function corrente(r) {
  const c = r.corrente, m = r.meses.at(-1).mes;
  if (!c.dias?.length) return null;
  return grafico({
    titulo: `${MESES_LONGOS[+m.slice(5) - 1][0].toUpperCase()}${MESES_LONGOS[+m.slice(5) - 1].slice(1)}, dia a dia`, sub: '% da garantia física do mês. O acumulado é o que vira o GSF do mês.', ref: REF, fonte: FONTE, unidade: '% da garantia física', casas: 1, x: c.dias.map(ms),
    series: [{ nome: 'No dia', v: c.gsf, cor: 'var(--agua)', tipo: 'coluna' }, { nome: 'Acumulado no mês', v: c.acumulado, cor: 'var(--tinta)' }], refs: c.ano_anterior == null ? [] : [{ nome: `Mesmos dias de ${+m.slice(0, 4) - 1}`, valor: c.ano_anterior, casas: 1 }],
  });
}

const custo = (r) => grafico({
  titulo: 'Quanto a diferença custa', sub: 'R$ por MWh de garantia física vendida: a parte que o MRE não gerou, ao PLD de SE/CO. Negativo é ganho.', ref: [REF, 'pld.horario'], fonte: FONTE, unidade: 'R$/MWh', casas: 1, x: r.meses.map((m) => t(m.mes)), nomeX: 'Mês', formatoX: mes,
  series: [{ nome: 'Custo', v: r.meses.map((m) => m.custo), cor: 'var(--destaque)', tipo: 'coluna' }], extra: (i) => [[`${num(r.meses[i].gsf, 1)}%`, 'GSF do mês'], [`R$ ${num(r.meses[i].pld)}`, 'PLD ponderado pela geração hidráulica']],
});

export default async function gsf() {
  const r = await dados('gsf'), f = r.conferencia;
  return [
    cabeca('GSF', 'Quanto as hidrelétricas do MRE geraram da garantia física que tinham para o mês, e quanto isso custa para quem vendeu tudo.', [REF, 'pld.horario']),
    fatos(r.fatos),
    h('div', { class: 'grade' }, mensal(r), corrente(r), custo(r)),
    secao('Por ano', null, tabela({ linhas: Object.entries(r.anos).map(([ano, a]) => ({ ano, ...a })).reverse(), semOrdem: true, nome: 'GSF por ano', ref: REF, nota: `Fonte: ${FONTE}.`,
      colunas: [{ id: 'ano', nome: 'Ano', tipo: 'texto' }, { id: 'gsf', nome: 'GSF, %', tipo: 'numero', casas: 1 }, { id: 'meses', nome: 'Meses na conta', tipo: 'numero' }, { id: 'de', nome: 'Desde', tipo: 'texto', ver: (l) => mesAno(`${l.de}-01`) }] })),
    secao('Mês a mês', null, tabela({ linhas: r.meses.slice().reverse(), semOrdem: true, altura: '420px', nome: 'GSF mês a mês', ref: [REF, 'pld.horario'], nota: `Fonte: ${FONTE}; GSF contabilizado: CCEE, InfoMercado.`,
      colunas: [{ id: 'mes', nome: 'Mês', tipo: 'texto', ver: (l) => mesAno(`${l.mes}-01`) }, { id: 'gsf', nome: 'GSF estimado, %', tipo: 'numero', casas: 1 }, { id: 'oficial', nome: 'Contabilizado, %', tipo: 'numero', casas: 1 }, { id: 'dif', nome: 'Diferença, p.p.', tipo: 'numero', casas: 1, sinal: true, valor: (l) => (l.oficial == null ? null : l.gsf - l.oficial) },
        { id: 'geracao', nome: 'Geração hidráulica, MWmed', tipo: 'numero' }, { id: 'garantia', nome: 'Garantia física do mês, MWmed', tipo: 'numero' }, { id: 'pld', nome: 'PLD ponderado, R$/MWh', tipo: 'numero', casas: 2 }, { id: 'custo', nome: 'Custo, R$/MWh', tipo: 'numero', casas: 1 }] })),
    secao('Como ler', null, notas([
      'GSF abaixo de 100%: o conjunto gerou menos do que a garantia física, e cada usina do MRE recebe só essa parte. Quem vendeu tudo compra a diferença ao PLD. Acima de 100% há sobra, chamada energia secundária.',
      `É estimativa da central: a geração hidráulica que o ONS publica todo dia, dividida pela garantia física sazonalizada que a CCEE fixa em fevereiro para o ano. ${f ? `Nos ${f.n} meses já contabilizados, de ${mesAno(`${f.de}-01`)} a ${mesAno(`${f.ate}-01`)}, errou ${num(f.medio, 1)} ponto em média.` : ''}`,
      'A geração do ONS inclui usinas fora do MRE e não desconta perdas; a diferença para o número contabilizado vem daí.',
      'O custo é o de uma usina sem seguro, sem repactuação do risco hidrológico e com a mesma sazonalização do conjunto. Para uma carteira real, troque pela garantia física e pelos contratos dela.',
      'Entre janeiro e fevereiro o mês corrente pode ficar sem estimativa, até a CCEE publicar a sazonalização do ano.',
    ])),
  ];
}
