// Mesa: o que mudou, situação por subsistema e os quatro gráficos do dia.
import { h, dados, num, sinal, data, dia, MESES_LONGOS, NOMES, SUBS, segmentos, cabeca, tabela, nivel, trocar, gravar } from '../nucleo.js';
import { ear, enaMensal, geracao, porSubsistema, avisoPLD } from '../partes.js';

const posicao = (p) => h('span', { title: `Posição entre ${p.anos} anos, desde ${p.desde}. 1º é o maior.` }, `${p.posicao}º de ${p.anos}`);

function situacao(r) {
  const s = r.linhas[0], c = r.linhas[1].cmo, ano = +s.ear.data.slice(0, 4) - 1;
  const mesNome = MESES_LONGOS[+s.ena.data.slice(5, 7) - 1], mesCarga = MESES_LONGOS[+s.carga.data.slice(5, 7) - 1];
  const E = 'Reservatórios (EAR)', A = 'Afluência (ENA)', G = 'Carga', P = 'CMO, R$/MWh', L = 'PLD, R$/MWh';
  const n = (grupo, id, nome, valor, extra = {}) => ({ id, nome, tipo: 'numero', grupo, valor, ...extra });
  const cols = [
    { id: 'nome', nome: 'Subsistema', tipo: 'texto', valor: (l) => l.curto, ver: (l) => h('span', { title: l.nome }, l.curto) },
    n(P, 'ps', `semana até ${dia(c.semana)}`, (l) => l.cmo?.semanal, { casas: 2, ver: (l) => (!l.cmo ? '–' : [num(l.cmo.semanal, 2), l.cmo.semanas_iguais >= 4 && l.cmo.semanal ? h('div', { class: 'fino' }, `igual há ${l.cmo.semanas_iguais} semanas`) : null]) }),
    n(P, 'pd', `média de ${dia(c.data)}`, (l) => l.cmo?.dia, { casas: 2 }),
    n(P, 'pf', 'faixa do dia', (l) => l.cmo?.maximo, { ver: (l) => (l.cmo ? `${num(l.cmo.minimo, 2)} a ${num(l.cmo.maximo, 2)}` : '–') }),
  ];
  if (r.linhas.some((l) => l.pld)) {
    const d = r.linhas.find((l) => l.pld).pld.data;
    cols.push(n(L, 'ld', `média de ${dia(d)}`, (l) => l.pld?.dia, { casas: 2 }), n(L, 'lm', 'média do mês', (l) => l.pld?.mes, { casas: 2 }));
  }
  cols.push(
    n(A, 'em', `${mesNome}, % MLT`, (l) => l.ena.pct_mes, { casas: 0 }),
    n(A, 'ed', `${dia(s.ena.data)}, % MLT`, (l) => l.ena.pct_dia, { casas: 0 }),
    n(A, 'pa', 'posição no mês', (l) => l.ena.posicao, { ver: (l) => posicao(l.ena) }),
    n(E, 'ear', `% em ${dia(s.ear.data)}`, (l) => l.ear.pct, { casas: 1, ver: (l) => nivel(l.ear.pct) }),
    n(E, 'd7', '7 dias, p.p.', (l) => l.ear.delta7, { casas: 1, sinal: true }),
    n(E, 'da', `contra ${ano}, p.p.`, (l) => l.ear.delta_ano, { casas: 1, sinal: true }),
    n(E, 'pe', 'posição na data', (l) => l.ear.posicao, { ver: (l) => posicao(l.ear) }),
    n(G, 'cd', `${dia(s.carga.data)}, MWmed`, (l) => l.carga.mwmed),
    n(G, 'cs', 'contra 7 dias antes, %', (l) => l.carga.var_semana, { casas: 1, sinal: true }),
    n(G, 'ca', `${mesCarga} contra ${ano}, %`, (l) => l.carga.var_ano, { casas: 1, sinal: true }),
  );
  return tabela({ colunas: cols, linhas: r.linhas, semOrdem: true, densa: true, nome: `Situação por subsistema ${s.ear.data}`,
    nota: `Fonte: ONS${r.linhas.some((l) => l.pld) ? '; PLD, CCEE' : ''}. ENA do mês pela razão das somas (MWmed sobre MLT). CMO da semana: DECOMP; do dia: DESSEM, média das 48 meias horas.${r.carga_fora.length ? ` Carga de ${r.carga_fora.map(dia).join(', ')} fora da conta: o ONS publicou sem a geração distribuída.` : ''}` });
}

export default async function mesa(params) {
  const r = await dados('resumo'), s = r.linhas[0];
  let dim = NOMES[params.sub] ? params.sub : 'SIN';
  const graficos = h('div', { class: 'grade' });
  const desenhar = () => trocar(graficos, () => Promise.all([
    ear('ear.subsistema', dim, dim === 'SIN' ? 'do SIN' : NOMES[dim]), enaMensal('ena.subsistema', dim, dim === 'SIN' ? 'do SIN' : NOMES[dim]), geracao(dim, NOMES[dim], 30),
  ]).then((g) => { g[2].classList.add('largo'); return g; }));
  const [semPLD, cmo] = await Promise.all([avisoPLD(), porSubsistema({
    id: 'cmo.semihorario', campo: 'cmo', medida: 'CMO', periodo: '14d', titulo: 'CMO a cada meia hora, últimos 14 dias', sub: 'R$/MWh, modelo DESSEM, mesma escala nos quatro subsistemas', fonte: 'ONS, CMO semi-horário',
  }), desenhar()]);
  return [
    cabeca('Mesa', `ONS até ${data(s.ear.data)}; carga até ${dia(s.carga.data)}`), semPLD,
    h('ul', { class: 'fatos' }, r.destaques.map((d) => h('li', {}, h('span', { class: 'tema' }, d.tema), h('span', {}, d.texto)))),
    situacao(r),
    h('div', { class: 'filtros' }, segmentos({ rotulo: 'Subsistema dos três gráficos abaixo', valor: dim, opcoes: ['SIN', ...SUBS].map((q) => [q, q === 'SE' ? 'SE/CO' : q]), aoMudar: (v) => { dim = v; gravar({ sub: v }); desenhar(); } })),
    graficos, h('div', { style: { 'margin-top': '16px' } }, cmo),
  ];
}
