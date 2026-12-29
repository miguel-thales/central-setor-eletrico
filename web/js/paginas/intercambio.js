// Intercâmbio e limites: quanto cada caminho entre submercados usou do limite, hora a hora, e quando isso separou o preço.
import { h, dados, num, data, dia, ms, NOMES, CURTOS, SUBS, seletor, cabeca, secao, tabela, trocar, gravar, aviso, icone } from '../nucleo.js';
import { grafico, matriz, moldura, legenda, pequenos } from '../graficos.js';
import { acervo, largo, veja } from '../partes.js';
import { fatos, notas } from '../clima/comum.js';
import { esquema, regua, saldo, FAIXAS_DE_USO, PARES } from '../operacao/esquema.js';

const FLUXO = 'intercambio.diario', LIMITE = 'dessem.limites', FONTE = 'ONS, intercâmbio entre subsistemas; limites do deck do DESSEM (CCEE)', DO_PAR = { 'N-NE': ['ne-n', -1], 'N-SE': ['n-se', 1], 'NE-SE': ['ne-se', 1], 'SE-S': ['s-se', -1] };
const horaDe = (t) => `${+t.slice(11, 13)}h${t.slice(14, 16) === '30' ? '30' : ''}`;
const media = (v) => { const n = v.filter((x) => x != null); return n.length >= 23 ? n.reduce((a, b) => a + b, 0) / n.length : null; };

/** Fluxo, programado e limite de cada par em um dia, na média ou em uma hora. O uso só faz sentido hora a hora. */
function setasDe(r, d, hora) {
  const i = r.horas.indexOf(`${d}T00:00:00`), por = Object.fromEntries(r.corredores.map((c) => [c.id, c]));
  return Object.fromEntries(PARES.map(([a, b]) => {
    const k = `${a}-${b}`, [id, sinal] = DO_PAR[k], c = por[id], pega = (v) => (hora == null ? media(v.slice(i, i + 24)) : v[i + hora]), m = pega(c.medido), p = pega(c.programado);
    const limite = m == null || hora == null ? null : (m >= 0 ? c.limite_ida : c.limite_volta)[i + hora];
    return [k, { v: m == null ? null : m * sinal, prog: p == null ? null : p * sinal, limite, uso: hora == null ? undefined : limite ? (100 * Math.abs(m)) / limite : null }];
  }));
}

/** O uso do limite em cada hora do dia que o DESSEM planejou: a meia hora mais apertada. */
function porHora(r) {
  const o = r.deck.corredores, lista = r.corredores.filter((c) => o[c.id]), HORAS = Array.from({ length: 24 }, (_, i) => i), PISO = [0, 50, 70, 90];
  const classes = [['até 50%', 'color-mix(in srgb, var(--uso) 30%, var(--quadro))'], ['de 50% a 70%', 'var(--uso)'], ['de 70% a 90%', 'var(--atencao)'], ['90% ou mais', 'var(--critico)']].map(([nome, cor]) => ({ nome, cor }));
  const meia = (c, i) => { const f = o[c.id].fluxo[i], l = (f >= 0 ? o[c.id].ida : o[c.id].volta)?.[i]; return f == null || !l ? null : { f, l, u: (100 * Math.abs(f)) / l, sentido: f >= 0 ? c.ida : c.volta }; };
  const celula = (i, j) => { const q = [meia(lista[i], 2 * j), meia(lista[i], 2 * j + 1)].filter(Boolean).sort((a, b) => b.u - a.u)[0]; if (!q) return null; const k = PISO.findLastIndex((p) => q.u >= p);
    return { cor: classes[k].cor, valor: Math.round(q.u), texto: num(q.u), tinta: k === 3 ? 'var(--tinta-inv)' : 'var(--tinta)', dica: [[`${num(q.u)}%`, `do limite, ${q.sentido}`, classes[k].cor, 'cheia'], [num(Math.abs(q.f)), 'MW planejados'], [num(q.l), 'MW de limite']] }; };
  return matriz({ titulo: `Onde o plano para ${data(r.deck.dia)} aperta`, sub: 'Quanto cada caminho usa do limite, em %, hora a hora, no DESSEM. Vale a meia hora mais cheia.', fonte: 'deck do DESSEM (CCEE)', ref: LIMITE, nome: `Uso dos limites no DESSEM ${r.deck.dia}`,
    linhas: lista.map((c) => c.curto), colunas: HORAS.map((k) => `${k}h`), curtas: HORAS.map(String), celula, classes, nomeLinhas: 'Caminho', tituloCelula: (i, j) => `${lista[i].nome}, ${j}h`, alt: 40, folga: 1 });
}

function mapa(r, d, hora, antes) {
  const setas = setasDe(r, d, hora), troca = saldo(Object.fromEntries(Object.entries(setas).map(([k, q]) => [k, q.v]))), i = r.horas.indexOf(`${d}T00:00:00`), quando = `${dia(d)}, ${hora == null ? 'média do dia' : `das ${hora}h às ${hora + 1}h`}`;
  const pld = (s) => { const v = r.pld[s]; return v ? (hora == null ? media(v.slice(i, i + 24)) : v[i + hora]) : null; };
  const caixas = Object.fromEntries(SUBS.map((s) => [s, { canto: '', linhas: [[troca[s] >= 0 ? 'manda' : 'recebe', `${num(Math.abs(troca[s]))} MW`], ['PLD', pld(s) == null ? '–' : `R$ ${num(pld(s), 2)}`]], partes: [] }]));
  return moldura({
    titulo: `Intercâmbio em ${quando}`, sub: hora == null ? 'MW médios. Escolha uma hora para ver quanto cada caminho usou do limite.' : 'MW, e quanto cada caminho usou do limite na hora.', nome: `Intercâmbio ${d}${hora == null ? '' : ` ${hora}h`}`, recentePrimeiro: false,
    antes: hora == null ? antes : [antes, legenda([...FAIXAS_DE_USO.map(([, cor, nome]) => ({ nome, cor, tipo: 'coluna' })).reverse(), { nome: 'sem limite conhecido', cor: 'var(--contexto)', tipo: 'coluna' }])],
    desenho: esquema({ caixas, setas, titulo: `Intercâmbio entre os submercados em ${quando}`, quando }), ref: [FLUXO, LIMITE, 'pld.horario'], fonte: FONTE,
    pegar: () => [[['Caminho', 'texto'], ['Medido (MW)', 'numero'], ['Programado (MW)', 'numero'], ['Limite (MW)', 'numero'], ['Uso (%)', 'numero']], Object.entries(setas).map(([k, q]) => [k.split('-').map((x) => CURTOS[x]).join(' para '), q.v, q.prog, q.limite, q.uso ?? null])],
  });
}

/** Dez dias medidos e, quando o deck é de um dia à frente, o plano do modelo para ele. */
function curva(r, id) {
  const c = r.corredores.find((q) => q.id === id), o = r.deck?.corredores[id], fim = ms(r.horas.at(-1)), frente = o ? r.deck.horas.map((t, i) => [ms(t), i]).filter(([t]) => t > fim) : [], n = r.horas.length;
  const meio = frente.length ? Math.max(0, Math.round((frente[0][0] - fim) / 36e5) - 1) : 0, x = [...r.horas.map(ms), ...Array.from({ length: meio }, (_, i) => fim + (i + 1) * 36e5), ...frente.map(([t]) => t)];
  const junta = (v, f) => [...v, ...Array(meio).fill(null), ...frente.map(([, i]) => (f ? f[i] ?? null : null))], negativo = (v) => v?.map((q) => (q == null ? null : -q));
  const falta = c.limite_ida.some((v) => v == null) || (c.siglas[1] && c.limite_volta.some((v) => v == null));
  return largo(grafico({
    titulo: c.para ? `${c.nome}: fluxo e limite` : `${c.nome}: o que manda, o que recebe e o limite`, unidade: 'MW', zero: true, altura: 320, x, nome: `Intercâmbio ${c.nome}`, ref: [FLUXO, LIMITE], fonte: FONTE,
    sub: `MW por hora. Acima do zero: ${c.ida}. Abaixo: ${c.volta}.${frente.length ? ` Depois de ${data(r.dia)}, o plano do DESSEM para ${data(r.deck.dia)}.` : ''}`,
    series: [{ nome: 'Medido', v: junta(c.medido), cor: 'var(--agua)', largura: 2.5 }, { nome: 'Programado na véspera', v: junta(c.programado), cor: 'var(--contexto)', largura: 1.5 }, ...(frente.length ? [{ nome: `DESSEM de ${dia(r.deck.dia)}`, v: junta(Array(n).fill(null), o.fluxo), cor: 'var(--c7)', largura: 2.5 }] : []),
      { nome: `Limite: ${c.ida}`, v: junta(c.limite_ida, o?.ida), cor: 'var(--critico)', traco: true, largura: 1.5, degrau: true }, ...(c.siglas[1] ? [{ nome: `Limite: ${c.volta}`, v: junta(negativo(c.limite_volta), negativo(o?.volta)), cor: 'var(--serio)', traco: true, largura: 1.5, degrau: true }] : [])],
    marcas: frente.length ? [{ x: frente[0][0], nome: `modelo, ${dia(r.deck.dia)}`, lado: 'esq' }] : [], formatoX: (t) => `${data(t)}, ${horaDe(new Date(t).toISOString())}`,
    nota: falta && r.deck ? 'Onde falta a linha do limite: ele muda ao longo do dia, e a central só o conhece nos dias em que leu o deck. A coleta começou em dezembro de 2026, e guarda um dia por dia.' : null,
  }));
}

const uso = (u) => (u == null ? '–' : h('span', { class: 'nivel uso', style: { '--cor': FAIXAS_DE_USO.find(([de]) => u >= de)[1] } }, h('span', { class: 'trilho', 'aria-hidden': 'true' }, h('i', { style: { width: `${Math.min(100, u)}%` } })), `${num(u)}%`));
const aperto = (r, escolher) => tabela({
  linhas: r.uso, semOrdem: true, nome: `Uso dos limites ${r.dia}`, aoClicar: (l) => escolher(l.id), ref: [FLUXO, LIMITE], nota: `Fonte: ${FONTE}. A hora em que cada caminho chegou mais perto do limite.`,
  colunas: [{ id: 'nome', nome: 'Caminho', tipo: 'texto' },
    ...[['modelo', r.deck ? `Plano do DESSEM para ${dia(r.deck.dia)}` : 'Plano do DESSEM'], ['dia', `Medido em ${dia(r.dia)}`]].flatMap(([k, grupo]) => [
      { id: `${k}s`, nome: 'Sentido', tipo: 'texto', grupo, valor: (l) => l[k]?.sentido ?? null }, { id: `${k}h`, nome: 'Hora', tipo: 'texto', grupo, valor: (l) => (l[k] ? horaDe(l[k].quando) : null) }, { id: `${k}f`, nome: 'Fluxo, MW', tipo: 'numero', grupo, valor: (l) => l[k]?.fluxo ?? null },
      { id: `${k}l`, nome: 'Limite, MW', tipo: 'numero', grupo, valor: (l) => l[k]?.limite ?? null }, { id: `${k}u`, nome: 'Uso', tipo: 'numero', grupo, valor: (l) => l[k]?.maior ?? null, ver: (l) => uso(l[k]?.maior) }])],
});

const separado = (r) => {
  const q = r.separacao, x = q.meses.map((m) => ms(`${m}-01`));
  return pequenos({
    titulo: 'Em quantas horas do mês o preço saiu diferente do preço do Sudeste', sub: 'Diferença de R$ 1/MWh ou mais no PLD horário. Preço separado quer dizer que algum limite de intercâmbio prendeu.', fonte: 'CCEE, PLD horário', ref: 'pld.horario',
    itens: Object.entries(q.pares).map(([k, v]) => ({ titulo: NOMES[k.split('-')[0]], unidade: 'horas', x, tipoX: 'tempo', zero: true, formatoX: (t) => new Date(t).toISOString().slice(0, 7).split('-').reverse().join('/'), series: [{ nome: 'Horas com preço diferente', v: v.horas, cor: 'var(--agua)', tipo: 'coluna' }],
      extra: (i) => [[v.media[i] == null ? '–' : `R$ ${num(v.media[i], 0)}`, 'diferença média nessas horas'], [num(v.abaixo[i]), 'horas abaixo do Sudeste']] })),
  });
};

export default async (params) => {
  const r = await dados('intercambio'), quadro = h('div'), linha = h('div'), dias = [...new Set(r.horas.map((t) => t.slice(0, 10)))];
  let id = r.corredores.some((c) => c.id === params.caminho) ? params.caminho : 'ne-se', d = r.dia, hora = 19;
  const mostrar = () => { gravar({ caminho: id === 'ne-se' ? null : id }); trocar(linha, () => curva(r, id)); }, pintar = () => trocar(quadro, () => mapa(r, d, hora, controle));
  const escolha = seletor({ rotulo: 'Caminho', opcoes: r.corredores.map((c) => [c.id, `${c.nome} (${c.siglas.filter(Boolean).join(' / ')})`]), valor: id, aoMudar: (x) => { id = x; mostrar(); } });
  const escolher = (x) => { id = x; escolha.querySelector('select').value = x; mostrar(); linha.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); };
  const controle = regua({ dias, dia: d, hora, mudar: (novo, h2) => { d = novo; hora = h2; pintar(); } });
  mostrar(); pintar();
  return [
    cabeca('Intercâmbio e limites', 'Quanto cada caminho entre submercados levou, quanto podia levar e quando a falta de espaço separou os preços.', [FLUXO, LIMITE, 'pld.horario']),
    fatos(r.fatos), r.deck ? null : aviso('atencao', 'Sem limites por enquanto: eles vêm do deck do DESSEM, que a central lê uma vez por dia no ', acervo(), '. O fluxo medido e o programado continuam abaixo.'),
    r.faltam.length ? aviso('atencao', `Sem limite no deck de ${dia(r.deck.dia)}: ${r.faltam.join('; ')}. O deck guardado não traz a restrição desses caminhos, ou a composição dela mudou.`) : null,
    h('div', { class: 'grade' }, r.deck ? porHora(r) : null, quadro),
    r.deck ? secao('O ponto mais apertado de cada caminho', 'Clique em um caminho para ver a curva dele. Acima de 90%, qualquer mudança de eólica, solar ou carga pode encostar no limite.', aperto(r, escolher)) : null,
    secao('Hora a hora', null, h('div', { class: 'filtros' }, escolha), linha),
    r.separacao.meses ? secao('Quando o limite vira preço', null, separado(r)) : null,
    secao('O que faz o limite mudar', null, notas([
      'O limite não é a capacidade dos fios. É quanto o ONS deixa passar para o sistema aguentar a perda de uma linha sem apagar. Por isso ele muda com o que está gerando e com as linhas em manutenção.',
      'Nordeste para o Sudeste (FNESE): quanto mais sol em Minas Gerais e mais energia de Belo Monte pelas linhas de corrente contínua, menor o limite. Pela regra do deck de 28/12/2026, cada 1.000 MW de solar em Minas tiram 850 MW dele. É por isso que ele aperta ao meio-dia.',
      'Sudeste para o Sul (RSUL): sobe quando Itaipu e as usinas do Paranapanema e do Grande geram mais, porque elas seguram a tensão no caminho.',
      'Norte para o Sudeste: são dois caminhos, o tronco Norte–Sul (FNS) e as duas linhas de corrente contínua que saem de Belo Monte. O ONS mede a soma; o limite mostrado também é a soma, descontada a geração de Lajeado e Peixe Angical, que usa o mesmo tronco.',
      ['Os limites não estão nos dados abertos do ONS. São os do DESSEM, o modelo que forma o PLD, no deck que a CCEE publica no ', acervo(), '. O ONS pode operar com outros quando algo muda durante o dia.'],
    ])),
    veja(['operacao', 'Operação do dia'], ['preco', 'PLD e CMO'], ['pld-estimado', 'PLD estimado'], ['entenda', 'Entenda a operação']),
  ];
};
