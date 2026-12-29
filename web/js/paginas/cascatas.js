// Diagramas das usinas: a água descendo cada rio, usina por usina, no dia escolhido ou nas últimas 24 horas.
import { h, dados, data, dia, ms, seletor, cabeca, secao, tabela, trocar, gravar, pe, soNaPagina } from '../nucleo.js';
import { area, moldura, grafico } from '../graficos.js';
import { veja } from '../partes.js';
import { fatos, notas } from '../clima/comum.js';
import { desenharCascata, legendaDaCascata, VERTE } from '../operacao/cascata.js';
import { COLUNAS, DIA, FONTE, GERACAO, HORA, horaDe, linha, lugar, numeros } from '../operacao/ficha.js';

/** O que o diagrama mostra em cada posição da régua: um dia fechado ou, na última, as 24 horas até agora. */
function momento(r, k) {
  const n = r.dias.length, agora = k >= n;
  return {
    agora, indice: Math.min(k, n - 1), quando: agora ? `24 horas até ${horaDe(r.agora.ate)}` : `${data(r.dias[k])}, média do dia`,
    valor: (id) => (agora ? r.agora.usinas[id] || {} : Object.fromEntries(Object.entries(r.valores[id] || {}).map(([c, v]) => [c, v[k]]))),
    chegam: Object.values(r.chegam.reduce((t, c) => {
      const q = (t[`${c.para}${c.diagrama}${c.desvio}`] ||= { rio: c.rio, diagrama: c.diagrama, para: c.para, desvio: c.desvio, v: null, verte: 0, nomes: [] }), v = agora ? c.agora?.vazao : c.vazao[k];
      q.nomes.push(c.nome); if (v != null) { q.v = (q.v || 0) + v; q.verte += (agora ? c.agora.vertida : c.vertida?.[k]) || 0; }
      return t;
    }, {})),
  };
}
/** A vazão que vale a grossura cheia: a do dia movimentado, e não a da maior cheia, que afinaria todos os outros. */
function grossura(r) {
  const picos = r.dias.map((_, i) => Math.max(0, ...r.nos.map((n) => r.valores[n.id].defluente?.[i] || 0), ...r.chegam.map((c) => Math.abs(c.vazao[i] || 0)))).sort((a, b) => a - b);
  return Math.max(10, picos[Math.floor(picos.length * 0.8)]);
}

/** Os números da usina na posição `k` da régua, com o volume de sete dias antes para comparar. */
const doMomento = (r, n, k) => { const m = momento(r, k); return numeros(n, m.valor(n.id), { antes: r.valores[n.id]?.volume?.[m.indice - (m.agora ? 6 : 7)], agora: m.agora, fechou: !m.agora && r.dias[k] <= r.energia_ate }); };

function curvas(r, n) {
  const v = r.valores[n.id] || {}, x = r.dias.map(ms), hora = r.agora?.por_hora[n.id], cheio = n.tipo !== 'fio' && v.volume, comum = { mini: true, altura: 140, fonte: FONTE };
  const sai = (q) => [{ nome: 'Turbinada', v: q.turbinada || [], cor: 'var(--agua)', tipo: 'coluna' }, ...(q.vertida?.some((y) => y >= VERTE) ? [{ nome: 'Vertida', v: q.vertida, cor: 'var(--vertida)', tipo: 'coluna' }] : [])];
  return [
    v.turbinada || v.vertida ? grafico({ ...comum, titulo: `Vazão por dia, m³/s`, nome: `${n.nome} vazões`, unidade: 'm³/s', x, empilhar: true, series: [...sai(v), ...(v.afluente ? [{ nome: 'Chegou', v: v.afluente, cor: 'var(--tinta)', largura: 1.25 }] : [])] }) : null,
    cheio ? grafico({ ...comum, titulo: 'Volume útil por dia, %', nome: `${n.nome} volume útil`, unidade: '%', casas: 1, x, series: [{ nome: 'Volume útil', v: v.volume, cor: 'var(--agua)' }] }) : v.nivel ? grafico({ ...comum, titulo: 'Nível por dia, m', nome: `${n.nome} nível`, unidade: 'm', casas: 2, x, series: [{ nome: 'Nível', v: v.nivel, cor: 'var(--agua)' }] }) : null,
    hora?.turbinada || hora?.vertida ? grafico({ ...comum, titulo: 'Últimas 72 horas, m³/s', nome: `${n.nome} por hora`, unidade: 'm³/s', x: r.agora.horas.map(ms), empilhar: true, series: sai(hora) }) : null,
  ];
}

const listaDoMomento = (r, k) => { const m = momento(r, k); return r.nos.map((n) => linha(n, m.valor(n.id))); };

function montar(r, inicial, aoEscolher, busca) {
  const n = r.dias.length, fim = r.agora ? n : n - 1, maior = grossura(r), por = Object.fromEntries(r.nos.map((q) => [q.id, q])), largas = 1 + Math.max(...r.nos.map((q) => q.coluna));
  // Sem pedido, abre na usina que mais verte. Se o que verte é pouco perto do que o rio leva, abre no maior reservatório.
  const noFim = momento(r, fim), verte = (q) => { const v = noFim.valor(q.id).vertida || 0; return v > 0.1 * maior ? v : 0; }, destaque = [...r.nos].sort((a, b) => verte(b) - verte(a) || (b.util || 0) - (a.util || 0))[0];
  let k = inicial.dia && r.dias.includes(inicial.dia) ? r.dias.indexOf(inicial.dia) : fim, id = por[inicial.usina] ? inicial.usina : destaque.id, relogio = 0;
  const texto = h('span', { class: 'fino', 'aria-live': 'polite', style: { 'min-width': '14em' } }), faixa = h('input', { type: 'range', min: 0, max: fim, value: k, 'aria-label': 'Dia do diagrama', oninput: () => { parar(); ir(+faixa.value); }, onchange: () => aoEscolher(id, k === fim ? null : r.dias[k]) });
  const parar = () => { clearInterval(relogio); relogio = 0; botao.textContent = 'Percorrer'; };
  const botao = h('button', { type: 'button', class: 'botao', onclick: () => { if (relogio) { parar(); return; } if (k >= fim) ir(0); botao.textContent = 'Parar'; relogio = setInterval(() => { if (!faixa.isConnected || k >= fim) { parar(); return; } ir(k + 1); }, 260); } }, 'Percorrer');
  const ultimo = h('button', { type: 'button', class: 'botao', onclick: () => { parar(); ir(fim); aoEscolher(id, null); } }, r.agora ? 'Últimas 24 horas' : 'Último dia');
  const desenho = area((larg) => desenharCascata(larg, { r, ...momento(r, k), maior, escolhida: id, escolher })), pintar = () => {
    const l = Math.round(desenho.clientWidth); if (!l) return;
    const foco = desenho.contains(document.activeElement) && document.activeElement.dataset.id, rolado = desenho.scrollLeft;
    desenho.replaceChildren(desenho.desenhar(l)); desenho.scrollLeft = rolado;
    if (foco) desenho.querySelector(`[data-id="${foco}"]`)?.focus({ preventScroll: true });
  };
  desenho.classList.add('rola');
  const dados1 = h('div'), dados2 = h('div', { class: 'curvas' }), nome = h('h2'), sobre = h('p', { class: 'fino' }), epoca = h('p', { class: 'fino momento' }), lista = h('div'), mapa = h('a');
  const ficha = h('section', { class: 'quadro ficha' }, h('div', { class: 'cab' }, nome, sobre, epoca), dados1, dados2, h('p', { class: 'fino so-na-pagina', style: { 'margin-top': '10px' } }, mapa), pe([DIA, HORA, GERACAO], `Fonte: ${FONTE}`));
  const mostrarNumeros = () => { const q = momento(r, k).quando; epoca.textContent = `${q[0].toUpperCase()}${q.slice(1)}`; dados1.replaceChildren(...doMomento(r, por[id], k)); }, listar = () => lista.replaceChildren(tabela({ linhas: listaDoMomento(r, k), colunas: COLUNAS, semOrdem: false, nome: `${r.nome} ${r.agora && k === fim ? 'últimas 24 horas' : r.dias[k]}`, aoClicar: (l) => escolher(l.id), ref: [DIA, HORA, GERACAO], nota: `${momento(r, k).quando}. Vazões em m³/s. Fonte: ${FONTE}.` }));
  function escolher(novo) {
    id = novo; const q = por[id];
    nome.textContent = q.nome; sobre.textContent = lugar(q, momento(r, k).valor(q.id), r.nome);
    mapa.href = `#mapa-usinas?usina=${id}`; mapa.textContent = `Ver ${q.nome} no mapa`;
    mostrarNumeros(); dados2.replaceChildren(...curvas(r, q).filter(Boolean)); pintar(); aoEscolher(id, r.agora && k === fim ? null : r.dias[k]);
    if (ficha.isConnected && getComputedStyle(corpo).gridTemplateColumns.split(' ').length < 2) ficha.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
  function ir(novo) { k = novo; faixa.value = k; texto.textContent = momento(r, k).quando; faixa.setAttribute('aria-valuetext', texto.textContent); pintar(); mostrarNumeros(); listar(); }
  const corpo = h('div', { class: `cascata${largas >= 5 ? ' larga' : ''}`, style: { '--partes': { 1: '1fr', 2: '1.35fr', 3: '1.9fr', 4: '2.1fr' }[largas] || '2.6fr' } },
    moldura({ titulo: `Cascata: ${r.nome}`, sub: ['A água desce de uma usina para a outra. A grossura da linha segue a vazão, em m³/s, e a parte laranja é a que verteu.', soNaPagina(' Clique em uma usina para ver os detalhes.')], nome: `Cascata ${r.nome}`, antes: legendaDaCascata(r), desenho, semTabela: true, recentePrimeiro: false, ref: [DIA, HORA], fonte: FONTE,
      pegar: () => [COLUNAS.map((c) => [c.nome, c.tipo, c.casas]), listaDoMomento(r, k).map((l) => COLUNAS.map((c) => l[c.id] ?? null))] }), ficha);
  ir(k); escolher(id);
  return [h('div', { class: 'filtros' }, h('div', { class: 'campo' }, 'Dia', h('span', { class: 'linha-do-tempo' }, faixa, texto, botao, ultimo)), busca), corpo, h('div', { class: 'secao' }, lista)];
}

export default async (params) => {
  const c = await dados('cascatas'), alvo = h('div'), dono = Object.fromEntries(c.diagramas.flatMap((d) => d.usinas.map(([id]) => [id, d.id])));
  let rio = c.diagramas.some((d) => d.id === params.rio) ? params.rio : dono[params.usina] || 'grande', pedido = { usina: params.usina, dia: params.dia };
  const abrir = () => trocar(alvo, async () => montar(await dados(`cascata/${rio}`), pedido, (usina, quando) => { pedido = { usina, dia: quando }; gravar({ rio, usina, dia: quando }); }, busca));
  const botoes = h('div', { class: 'rios', role: 'group', 'aria-label': 'Diagrama' }, c.diagramas.map((d) => h('button', { type: 'button', 'aria-pressed': String(d.id === rio), 'data-rio': d.id, title: d.vertendo ? `${d.vertendo} ${d.vertendo > 1 ? 'usinas vertiam' : 'usina vertia'} em ${dia(c.dia)}` : null, onclick: () => trocarRio(d.id, {}) }, d.nome, d.vertendo ? h('small', {}, d.vertendo) : null)));
  function trocarRio(novo, outro) { rio = novo; pedido = { dia: pedido.dia, ...outro }; for (const b of botoes.children) b.setAttribute('aria-pressed', String(b.dataset.rio === rio)); abrir(); }
  const busca = seletor({ rotulo: 'Ir para uma usina', valor: '', opcoes: [['', 'Escolha'], ...c.diagramas.map((d) => ({ grupo: d.nome, itens: d.usinas }))], aoMudar: (id) => { if (id) trocarRio(dono[id], { usina: id }); } });
  abrir();
  return [
    cabeca('Diagramas das usinas', 'Cada rio como a água o percorre: quanto chega em cada usina, quanto passa pelas turbinas, quanto verte e como está o reservatório.', [DIA, HORA, GERACAO]),
    fatos(c.fatos), h('div', { class: 'campo' }, `Rio. O quadrado laranja conta as usinas que vertiam em ${dia(c.dia)}.`, botoes), alvo,
    secao('Como ler', null, notas([
      'Chega (afluente) é a água que entra no reservatório: a que as usinas de cima soltaram mais a que caiu na bacia no caminho. Sai (defluente) soma o que passou pelas turbinas, o que verteu e, em algumas usinas, o que vai por outras saídas, como a escada de peixes.',
      'Se chega mais do que sai, o reservatório enche. Volume útil é a parte da represa que a usina pode usar: 0% é o nível mínimo de operação, e não represa vazia. Abaixo de 0% ou acima de 100%, o nível saiu da faixa normal.',
      'O máximo das turbinas é o maior dia dos últimos dez anos. Turbina com folga e água vertendo, ao mesmo tempo, quer dizer que sobrava energia ou faltava linha para levá-la.',
      'Quanto da água vertida cabia nas turbinas, quem diz é o ONS, no dia fechado. Em parte das usinas ele não informa; nelas, a energia dessa água é a conta da central, pela vazão.',
      "Usina a fio d'água quase não guarda: o que chega tem de sair, gerando ou vertendo. Por isso ela depende do que as de cima decidem soltar.",
      ['A mesma água gera em todas as usinas do caminho. Quando uma do alto verte, essa água ainda pode gerar nas de baixo, se houver turbina livre. ', h('a', { href: '#entenda' }, 'Veja o efeito em um exemplo'), '.'],
      'O dia fechado é o arquivo diário do ONS, já conferido por ele. As últimas 24 horas são a média das leituras de cada agente, ainda sem conferência; nelas, a água que chega vem do balanço: o que saiu mais o que o reservatório guardou.',
      c.fora.length ? `Fora dos diagramas: ${c.fora.join(', ')}. O ONS informa a vazão, e o cadastro dele ainda não diz em que ponto do rio ${c.fora.length > 1 ? 'elas ficam' : 'ela fica'}.` : null,
    ].filter(Boolean))),
    veja(['mapa-usinas', 'Mapa 3D das usinas'], ['operacao', 'Operação do dia'], ['hidrologia', 'Reservatórios'], ['entenda', 'Entenda a operação']),
  ];
};
