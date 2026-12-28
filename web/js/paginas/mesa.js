// Mesa: os números do dia, o que mudou, a situação por subsistema e os gráficos.
import { h, s as svg, dados, num, sinal, dia, MESES_LONGOS, NOMES, SUBS, segmentos, cabeca, carimbo, carimboCurto, doDeck, colar, tabela, nivel, trocar, gravar } from '../nucleo.js';
import { ear, enaMensal, geracao, porSubsistema, avisoPLD } from '../partes.js';
import { opcional } from '../clima/comum.js';

// Onde está o detalhe de cada frase, e de que dados ela saiu.
const TEMAS = {
  PLD: ['preco', 'pld.diario'], 'PLD estimado': ['pld-estimado', 'pld.horario', 'vento.gefs', 'vento.ecmwf'], CMO: ['preco', 'cmo.semanal', 'cmo.diario'], 'Preço por hora': ['forma', 'pld.horario'], 'Projeção do PMO': ['pmo', 'ons.pmo'], 'Limites do PLD': ['regulatorio?aba=bandeiras', 'limites'], Bandeira: ['regulatorio?aba=bandeiras', 'bandeira.mensal'],
  ENA: ['ena?sub=sin', 'ena.subsistema'], 'Reservatórios': ['hidrologia', 'ear.subsistema'], GSF: ['gsf', 'balanco.diario'],
  'Programa do dia': ['programa', 'programa.diario'], Carga: ['carga', 'carga.diaria'], 'Carga líquida': ['carga-liquida', 'programa.diario', 'vento.gefs', 'vento.ecmwf'], 'Carga em 15 dias': ['carga-prevista', 'temperatura.gefs', 'temperatura.ecmwf'], 'Sobra de energia': ['sobra', 'sobra.vertida'],
  'Chuva em 15 dias': ['chuva', 'chuva.gefs', 'chuva.ecmwf'], Temperatura: ['temperatura', 'temperatura.gefs', 'temperatura.ecmwf'], 'Chuva em 3 meses': ['chuva-meses', 'nmme', 'europeus'], Clima: ['clima', 'clima.roni', 'clima.nino_semanal'],
};
const RARO = { 'Afluência': ['radar', 'ena.bacia'], Armazenamento: ['radar', 'ear.bacia'], Chuva: ['radar', 'chuva.bacia'], 'Recordes do SIN em 30 dias': ['radar', 'balanco.diario'] };

/** As frases do dia em um quadro por assunto; embaixo, o que foge do comum. Em tela larga, a folha de estilo desfaz as duas pilhas e monta três colunas. */
function assuntos(destaques, radar) {
  const quadro = (nome, lista, onde, classe) => h('section', { class: `quadro assunto ${classe || ''}` }, h('h2', {}, nome), h('ul', {}, lista.map((d) => {
    const [pagina, ...chaves] = onde[d.tema] || ['mesa'];
    return h('li', {}, h('div', { class: 'titulo' }, h('a', { class: 'tema', href: `#${pagina}` }, d.tema), h('span', { class: 'datas' }, carimboCurto([...chaves, doDeck(d.deck)]))), h('span', {}, colar(d.texto)));
  })));
  const grupos = [...new Set(destaques.map((d) => d.grupo))].map((g) => quadro(g, destaques.filter((d) => d.grupo === g), TEMAS)), meio = Math.ceil(grupos.length / 2);
  return h('div', { class: 'grade assuntos' }, h('div', { class: 'pilha' }, grupos.slice(0, meio)), h('div', { class: 'pilha' }, grupos.slice(meio)), radar?.fatos.length ? quadro('Fora do comum', radar.fatos, RARO, 'largo lado-a-lado') : null);
}

/** Linha miúda da evolução recente, sem eixo: mostra só o jeito da curva. */
function evolucao(v) {
  const n = v.filter((x) => x != null);
  if (n.length < 5) return null;
  const a = Math.min(...n), b = Math.max(...n), y = (x) => 26 - ((x - a) / (b - a || 1)) * 22, x = (i) => 1 + (i / (v.length - 1)) * 154;
  let d = '', pena = false;
  v.forEach((q, i) => { if (q == null) { pena = false; return; } d += `${pena ? 'L' : 'M'}${x(i).toFixed(1)} ${y(q).toFixed(1)}`; pena = true; });
  return h('div', { class: 'desenho' }, svg('svg', { viewBox: '0 0 160 30', height: 30, 'aria-hidden': 'true', preserveAspectRatio: 'none' }, svg('path', { d, fill: 'none', stroke: 'var(--contexto)', 'stroke-width': 1.5, 'vector-effect': 'non-scaling-stroke', 'stroke-linejoin': 'round' }),
    svg('path', { d: `M${x(v.length - 1)} ${y(n.at(-1))}h0`, stroke: 'var(--destaque)', 'stroke-width': 5.5, 'stroke-linecap': 'round', 'vector-effect': 'non-scaling-stroke' }))); // um traço sem comprimento continua redondo quando a linha estica
}

/** Os números que a mesa procura primeiro, cada um com a comparação e a data. */
function placas(r) {
  const sin = r.linhas[0], se = r.linhas.find((l) => l.dim === 'SE'), t = r.temperatura, itens = [], mesDe = (x) => MESES_LONGOS[+x.slice(5, 7) - 1];
  const placa = (href, nome, valor, unidade, contra, tendencia, ref) => itens.push(h('a', { class: 'placa', href }, h('span', { class: 'nome' }, nome), h('span', { class: 'valor' }, valor, ' ', h('small', {}, unidade)), h('span', { class: 'contra' }, contra), evolucao(tendencia || []), carimbo(ref)));
  if (se.pld) placa('#preco', 'PLD em SE/CO', num(se.pld.dia, 2), 'R$/MWh', `Média do mês: ${num(se.pld.mes, 2)}. Mês anterior: ${num(se.pld.mes_anterior, 2)}`, se.pld.tendencia, { nome: 'CCEE', ate: se.pld.data });
  placa('#preco', 'CMO em SE/CO', num(se.cmo.dia, 2), 'R$/MWh', `De ${num(se.cmo.minimo, 2)} a ${num(se.cmo.maximo, 2)} no dia. Média de 7 dias: ${num(se.cmo.media7, 2)}`, se.cmo.tendencia, { nome: 'DESSEM', ate: se.cmo.data });
  placa('#hidrologia', 'Reservatórios do SIN', num(sin.ear.pct, 1), '% da EAR', `${sinal(sin.ear.delta7, 1)} p.p. em 7 dias, ${sinal(sin.ear.delta_ano, 1)} contra o ano anterior`, sin.ear.tendencia, { nome: 'ONS', ate: sin.ear.data });
  placa('#ena?sub=sin', `ENA do SIN em ${mesDe(sin.ena.data)}`, num(sin.ena.pct_mes), '% da MLT', `${num(sin.ena.pct_7d)}% nos últimos 7 dias. ${sin.ena.posicao}ª maior em ${sin.ena.anos} anos`, sin.ena.tendencia, { nome: 'ONS', ate: sin.ena.data });
  placa('#carga', 'Carga do SIN', num(sin.carga.mwmed), 'MWmed', `${sinal(sin.carga.var_semana, 1)}% em 7 dias. Mês: ${sinal(sin.carga.var_ano, 1)}% contra o ano anterior`, sin.carga.tendencia, { nome: 'ONS', ate: sin.carga.data });
  if (t) placa('#temperatura', 'Temperatura em SE/CO', num(t.media, 1), '°C', `${sinal(t.media - t.normal, 1)} °C contra a média da época${t.semana ? `. De ${t.semana.periodo}: ${Object.entries(t.semana.desvio).map(([m, v]) => `${m} ${sinal(v, 1)}`).join(', ')}` : ''}`, t.tendencia, { nome: 'METAR', ate: t.data });
  return h('div', { class: 'placas' }, itens);
}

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
  return tabela({ colunas: cols, linhas: r.linhas, semOrdem: true, densa: true, nome: `Situação por subsistema ${s.ear.data}`, ref: ['ear.subsistema', 'carga.diaria', 'cmo.diario', 'cmo.semanal', 'pld.diario'],
    nota: `Fonte: ONS${r.linhas.some((l) => l.pld) ? '; PLD, CCEE' : ''}. ENA do mês pela razão das somas (MWmed sobre MLT). CMO da semana: DECOMP; do dia: DESSEM, média das 48 meias horas.${r.carga_fora.length ? ` Carga de ${r.carga_fora.map(dia).join(', ')} fora da conta: o ONS publicou sem a geração distribuída.` : ''}` });
}

export default async function mesa(params) {
  const [r, radar] = await Promise.all([dados('resumo'), opcional('radar')]);
  let dim = NOMES[params.sub] ? params.sub : 'SIN';
  const graficos = h('div', { class: 'grade' });
  const desenhar = () => trocar(graficos, () => Promise.all([
    ear('ear.subsistema', dim, dim === 'SIN' ? 'do SIN' : NOMES[dim]), enaMensal('ena.subsistema', dim, dim === 'SIN' ? 'do SIN' : NOMES[dim]), geracao(dim, NOMES[dim], 30),
  ]).then((g) => { g[2].classList.add('largo'); return g; }));
  const [semPLD, cmo] = await Promise.all([avisoPLD(), porSubsistema({
    id: 'cmo.semihorario', campo: 'cmo', medida: 'CMO', periodo: '14d', titulo: 'CMO a cada meia hora, últimos 14 dias', sub: 'R$/MWh, modelo DESSEM, mesma escala nos quatro subsistemas', fonte: 'ONS, CMO semi-horário',
  }), desenhar()]);
  return [
    cabeca('Mesa', 'O dia em uma página: preço, água, carga e tempo, sempre contra uma referência.'), semPLD, placas(r),
    assuntos(r.destaques, radar),
    situacao(r),
    h('div', { class: 'filtros' }, segmentos({ rotulo: 'Subsistema dos três gráficos abaixo', valor: dim, opcoes: ['SIN', ...SUBS].map((q) => [q, q === 'SE' ? 'SE/CO' : q]), aoMudar: (v) => { dim = v; gravar({ sub: v }); desenhar(); } })),
    graficos, h('div', { style: { 'margin-top': '16px' } }, cmo),
  ];
}
