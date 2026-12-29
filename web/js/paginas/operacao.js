// Operação do dia: de onde veio a energia, por onde passou, o que saiu do programa e o que os reservatórios fizeram, no molde do IPDO do ONS.
import { h, dados, num, sinal, data, dia, ms, NOMES, CURTOS, SUBS, segmentos, cabeca, secao, tabela, nivel, trocar, gravar } from '../nucleo.js';
import { moldura, legenda } from '../graficos.js';
import { FONTES_GERACAO, comTitulo, veja } from '../partes.js';
import { fatos, notas } from '../clima/comum.js';
import { esquema, regua, saldo, diaComSemana } from '../operacao/esquema.js';

const PARES = ['N-NE', 'N-SE', 'NE-SE', 'SE-S'], BALANCO = 'balanco.diario', FLUXO = 'intercambio.diario', FONTE = 'ONS, balanço de energia e intercâmbio';

/** Os números de um dia, na média (hora null) ou em uma hora. */
function doDia(r, d, hora) {
  const i = r.dias.indexOf(d), t = i * 24 + (hora ?? 0), pega = (diario, porHora) => (hora == null ? diario[i] : porHora[t]);
  return {
    i, v: Object.fromEntries(['SIN', ...SUBS].map((s) => [s, Object.fromEntries(Object.keys(r.diario[s]).map((k) => [k, pega(r.diario[s][k], r.hora[s][k])]))])),
    fluxo: Object.fromEntries(PARES.map((p) => [p, { v: pega(r.fluxo_diario[p].verificado, r.fluxo[p].verificado), prog: pega(r.fluxo_diario[p].programado, r.fluxo[p].programado) }])),
  };
}
const gerou = (v) => (FONTES_GERACAO.some(([k]) => v[k] == null) ? null : FONTES_GERACAO.reduce((a, [k]) => a + v[k], 0));
/** A fronteira do Sul: o que ele mandou no total menos o que foi para o Sudeste é o que saiu para outros países. */
const paraFora = (q) => (q.v.S.intercambio == null || q.fluxo['SE-S'].v == null ? null : q.v.S.intercambio + q.fluxo['SE-S'].v);
const quando = (d, hora) => `${dia(d)}, ${hora == null ? 'média do dia' : `das ${hora}h às ${hora + 1}h`}`;

function desenho(r, d, hora, dim, escolher) {
  const q0 = doDia(r, d, hora), { i, v, fluxo } = q0, fora = paraFora(q0), sem = v.SIN.carga == null;
  const caixas = Object.fromEntries(SUBS.map((s) => {
    const q = v[s], g = gerou(q), ear = r.ear[s]?.[i];
    return [s, { canto: ear == null ? '' : `EAR ${num(ear, 1)}%`, linhas: [['consumo', num(q.carga ?? (hora == null ? r.carga_medida[s]?.[i] : null))], ['geração', num(g)]], partes: FONTES_GERACAO.map(([k, , cor]) => [q[k], cor]),
      dica: [...FONTES_GERACAO.map(([k, nome, cor]) => [num(q[k]), nome.toLowerCase(), cor, 'cheia']), [num(q.carga), 'consumo']] }];
  }));
  const pegar = () => [[['Caminho', 'texto'], ['Medido (MW)', 'numero'], ['Programado (MW)', 'numero']], [...PARES.map((p) => [p.split('-').map((x) => CURTOS[x]).join(' para '), fluxo[p].v, fluxo[p].prog]), ['S para outros países', fora, null]]];
  return moldura({
    titulo: `Quem gerou, quem consumiu e por onde passou, ${quando(d, hora)}`, sub: 'MW. Cada barra é a geração do submercado, por fonte. A seta aponta para quem recebe, e engrossa com o fluxo.', nome: `Operação ${d}${hora == null ? '' : ` ${hora}h`}`,
    antes: legenda(FONTES_GERACAO.map(([, nome, cor]) => ({ nome, cor, tipo: 'coluna' }))), desenho: esquema({ caixas, setas: fluxo, fora, escolhida: dim, escolher, titulo: `Geração, consumo e intercâmbio em ${quando(d, hora)}`, quando: quando(d, hora) }), pegar, recentePrimeiro: false,
    nota: sem ? 'O ONS ainda não publicou a geração por fonte deste dia. O consumo é o da programação, que chega antes.' : null, ref: [BALANCO, FLUXO], fonte: FONTE,
  });
}

function balanco(r, d, hora, dim) {
  const agora = doDia(r, d, hora), media = doDia(r, d, null), { i } = agora, p = r.programado[dim] || {}, sul = dim === 'S', trocas = (q, qual) => (PARES.some((x) => q.fluxo[x][qual] == null) ? {} : saldo(Object.fromEntries(PARES.map((x) => [x, q.fluxo[x][qual]]))));
  const prog = { ...Object.fromEntries([...FONTES_GERACAO.map(([k]) => k), 'carga'].map((k) => [k, p[k]?.[i]])) }, pais = Object.fromEntries(Object.entries(r.programado.SIN || {}).map(([k, v]) => [k, v[i]])), saiu = gerou(pais) == null || pais.carga == null ? null : gerou(pais) - pais.carga;
  prog.total = gerou(prog); prog.intercambio = dim === 'SIN' ? saiu : trocas(media, 'prog')[dim]; prog.fora = saiu;
  // O Sul é a porta das trocas com outros países: nele, a conta vai em duas linhas, porque o programa de cada uma é outro.
  const medido = (q) => (dim === 'SIN' ? q.v.SIN : { ...q.v[dim], intercambio: trocas(q, 'v')[dim], fora: paraFora(q) }), certo = medido(agora), doDiaTodo = medido(media);
  const valor = (o, k) => (k === 'total' ? gerou(o) : o[k]), daMedia = { ...doDiaTodo, carga: doDiaTodo.carga ?? r.carga_medida[dim]?.[i] };
  const linhas = [...FONTES_GERACAO.map(([k, n]) => ({ k, nome: n })), { k: 'total', nome: 'Geração' }, { k: 'carga', nome: 'Consumo' }, { k: 'intercambio', nome: dim === 'SIN' ? 'Exportou para outros países' : sul ? 'Mandou ao Sudeste' : 'Mandou aos vizinhos' }, ...(sul ? [{ k: 'fora', nome: 'Exportou para outros países' }] : [])];
  const forte = (l, x) => (['total', 'carga'].includes(l.k) ? h('strong', {}, x) : x);
  const colunas = [{ id: 'nome', nome: `MW médios, ${CURTOS[dim]}`, tipo: 'texto', ver: (l) => forte(l, l.nome) },
    ...(hora == null ? [{ id: 'p', nome: 'Programado', tipo: 'numero', valor: (l) => prog[l.k] ?? null }, { id: 'v', nome: 'Verificado', tipo: 'numero', valor: (l) => valor(daMedia, l.k) ?? null, ver: (l) => forte(l, num(valor(daMedia, l.k))) },
      { id: 'd', nome: 'Diferença', tipo: 'numero', sinal: true, valor: (l) => { const a = valor(daMedia, l.k), b = prog[l.k]; return a == null || b == null ? null : a - b; } }]
      : [{ id: 'h', nome: `Das ${hora}h às ${hora + 1}h`, tipo: 'numero', valor: (l) => valor(certo, l.k) ?? null, ver: (l) => forte(l, num(valor(certo, l.k))) }, { id: 'v', nome: 'Média do dia', tipo: 'numero', valor: (l) => valor(daMedia, l.k) ?? null }])];
  return tabela({ linhas, colunas, semOrdem: true, nome: `Balanço ${CURTOS[dim]} ${d}`, ref: [BALANCO, 'programa.diario', 'carga.programada'], nota: 'Fonte: ONS, balanço de energia e programação diária.' });
}

function reservatorios(r, d) {
  const i = r.dias.indexOf(d), muda = (v, n) => (i >= n && v[i] != null && v[i - n] != null ? v[i] - v[i - n] : null);
  return tabela({
    linhas: ['SIN', ...SUBS].map((s) => ({ nome: CURTOS[s], ear: r.ear[s]?.[i], um: muda(r.ear[s], 1), sete: muda(r.ear[s], 7), ena: r.ena[s]?.mwmed[i], mlt: r.ena[s]?.pct[i] })), semOrdem: true, nome: `Reservatórios ${d}`, ref: ['ear.subsistema', 'ena.subsistema'],
    nota: 'Fonte: ONS, EAR e ENA diárias. EAR é a energia guardada nos reservatórios, e as mudanças dela estão em pontos; ENA é a que chegou pelos rios.',
    colunas: [{ id: 'nome', nome: `Em ${data(d)}`, tipo: 'texto' }, { id: 'ear', nome: 'EAR', tipo: 'numero', casas: 1, ver: (l) => (l.ear == null ? '–' : nivel(l.ear)) }, { id: 'um', nome: 'No dia', tipo: 'numero', casas: 2, sinal: true }, { id: 'sete', nome: 'Em 7 dias', tipo: 'numero', casas: 1, sinal: true },
      { id: 'ena', nome: 'ENA, MWmed', tipo: 'numero' }, { id: 'mlt', nome: '% da MLT', tipo: 'numero' }],
  });
}

function vertida(r, d) {
  const v = r.vertendo[r.dias.indexOf(d)];
  if (!v) return h('p', { class: 'fino' }, 'O ONS ainda não publicou as vazões deste dia.');
  const mede = v.cabia != null;
  return h('div', {}, h('p', { class: 'tese' }, `${num(v.usinas)} usinas verteram em ${data(d)}. A água que passou pelos vertedouros daria ${num(v.perdida)} MW médios`, mede ? `; pelo menos ${num(v.cabia)} MW cabiam em turbinas que estavam paradas.` : '.'),
    tabela({
      linhas: v.maiores, ordem: { id: 'vertida', desc: true }, altura: '460px', nome: `Água vertida ${d}`, ref: ['usinas.dia', 'usinas.geracao'], nota: `Fonte: ONS, dados hidrológicos e energia vertida turbinável. As ${v.maiores.length} maiores do dia. ${mede ? 'Sem número na última coluna: o ONS não informa a energia vertida da usina, e a da coluna anterior é a conta da central pela vazão.' : 'A energia deste dia é a conta da central, até o ONS publicar a dele.'}`,
      colunas: [{ id: 'nome', nome: 'Usina', tipo: 'texto' }, { id: 'rio', nome: 'Diagrama', tipo: 'texto', ver: (l) => h('a', { href: `#cascatas?rio=${l.diagrama}&usina=${l.id}` }, l.rio) }, { id: 'vertida', nome: 'Vertida, m³/s', tipo: 'numero' }, { id: 'parte', nome: '% do que saiu dela', tipo: 'numero' },
        { id: 'geracao', nome: 'Gerou, MWmed', tipo: 'numero' }, { id: 'perdida', nome: 'A água vertida daria, MWmed', tipo: 'numero' }, { id: 'cabia', nome: 'Cabia nas turbinas, MWmed', tipo: 'numero' }],
    }));
}

export default async (params) => {
  const r = await dados('operacao'), quadro = h('div'), tab = h('div'), agua = h('div'), res = h('div');
  let d = r.dias.includes(params.dia) ? params.dia : r.ate.balanco, hora = null, dim = NOMES[params.sub] ? params.sub : 'SIN';
  const escolha = h('div'), pintar = () => {
    gravar({ dia: d === r.ate.balanco ? null : d, sub: dim === 'SIN' ? null : dim });
    escolha.replaceChildren(h('div', { class: 'filtros', style: { margin: 0 } }, segmentos({ rotulo: 'Na tabela', opcoes: ['SIN', ...SUBS].map((x) => [x, CURTOS[x]]), valor: dim, aoMudar: (x) => { dim = x; pintar(); } })));
    trocar(quadro, () => desenho(r, d, hora, dim, (x) => { dim = x === dim ? 'SIN' : x; pintar(); }));
    trocar(tab, () => balanco(r, d, hora, dim));
  };
  const doDiaInteiro = () => { trocar(res, () => reservatorios(r, d)); trocar(agua, () => vertida(r, d)); };
  const controle = regua({ dias: r.dias, dia: d, mudar: (novo, h2) => { const outro = novo !== d; d = novo; hora = h2; pintar(); if (outro) doDiaInteiro(); } });
  pintar(); doDiaInteiro();
  return [
    cabeca('Operação do dia', 'O dia do sistema como o ONS o fechou: de onde veio a energia, quem mandou para quem, o que ficou longe do programa e o que os reservatórios fizeram.', [BALANCO, FLUXO, 'usinas.dia', 'ear.subsistema']),
    fatos(r.fatos), controle, h('div', { class: 'grade' }, quadro, h('div', { class: 'pilha' }, escolha, tab, comTitulo('Reservatórios e chuva que chegou aos rios', res))),
    secao('Água vertida no dia', 'Verter é deixar a água passar sem gerar. Acontece quando chega mais do que as turbinas conseguem usar, ou quando sobra energia no sistema e não há para quem mandar.', agua),
    secao('Como ler', null, notas([
      'Em cada submercado, geração menos consumo é o que ele mandou. No Sul, uma parte pode ter ido para outros países, porque é por ele que passam as trocas com a Argentina e o Uruguai.',
      'No verificado, a conta fecha com diferença de até 1 MW. No programado sobra uma diferença de dezenas a centenas de MW, porque geração, consumo e intercâmbio vêm de arquivos separados do ONS.',
      'O programado é o que o ONS decidiu na véspera. Quando eólica e solar vêm acima do programa, a hidrelétrica costuma recuar e guardar água; quando vêm abaixo, ela cobre a falta.',
      ['O ONS publica por partes: o intercâmbio e as vazões chegam no dia seguinte, e a geração por fonte, um dia depois. É a mesma informação do IPDO, o informativo diário dele, em dados abertos. Entre um e outro, ', h('strong', {}, 'pode haver revisão'), '.'],
    ])),
    veja(['intercambio', 'Intercâmbio e limites'], ['cascatas', 'Diagramas das usinas'], ['programa', 'Programa do dia'], ['sobra', 'Sobra de energia'], ['entenda', 'Entenda a operação']),
  ];
};
