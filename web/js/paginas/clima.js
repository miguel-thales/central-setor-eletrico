// El Niño e índices: o episódio atual contra os do passado e com a previsão, regiões Niño, mapa do mar e quadro de índices.
import { h, dados, serie, num, sinal, ms, fatia, MESES, seletor, cabeca, tabela, trocar, secao } from '../nucleo.js';
import { grafico } from '../graficos.js';
import { mapa, abrir, media, textoDe, MAR, OCEANOS, AREA_PARECIDOS, COPERNICUS } from '../mapas.js';
import { CONJUNTOS, NMME, EUROPEUS, episodio, fatos, notas, mesAno, previsao } from '../clima/comum.js';

const REGIOES = ['Niño 1+2', 'Niño 3', 'Niño 3.4', 'Niño 4'];
const MODELOS = ['ecmwf', 'ukmo', 'meteo_france', 'dwd', 'cmcc'];

function curvas(ep, nino) {
  const atual = ep.linhas.find((l) => l.ano === ep.atual), outros = ep.linhas.filter((l) => l !== atual);
  const maiores = [...outros].sort((a, b) => Math.abs(b.pico) - Math.abs(a.pico)).slice(0, 3).sort((a, b) => a.ano - b.ano), resto = outros.filter((l) => !maiores.includes(l));
  const passo = (m) => (+m.slice(0, 4) - ep.atual) * 12 + +m.slice(5, 7) - 1, ultimo = atual.roni.findLastIndex((v) => v != null);
  // A previsão parte do último valor publicado, para a linha não começar no ar.
  const curva = (id) => { const c = nino?.curvas[id]; return c && atual.roni.map((v, i) => (i === ultimo ? v : c.v[Object.keys(c.v).find((m) => passo(m) === i)] ?? null)); };
  const previstas = Object.keys(CONJUNTOS).map((id) => [id, curva(id)]).filter(([, v]) => v), modelos = MODELOS.map(curva).filter(Boolean);
  const borda = (f) => atual.roni.map((_, i) => { const v = modelos.map((m) => m[i]).filter((x) => x != null); return modelos.length > 1 && v.length === modelos.length ? f(...v) : null; });
  const rodada = Object.values(nino?.curvas || {})[0]?.rodada;
  return grafico({
    ref: ['clima.roni', ...previstas.map(([id]) => id)], titulo: `RONI: ${episodio(ep.atual)} contra os episódios de ${ep.tipo} anteriores`, sub: `Anomalia relativa do Niño 3.4 em °C, trimestre móvel no mês central, de janeiro a junho do ano seguinte${previstas.length ? '. Tracejado: previsão' : ''}`,
    unidade: '°C', casas: 2, tipoX: 'cat', nomeX: 'Mês', altura: 330, x: atual.roni.map((_, i) => i), rotulos: atual.roni.map((_, i) => MESES[i % 12]),
    formatoX: (i) => `${MESES[i % 12]} do ${i < 12 ? '1º' : '2º'} ano`, fonte: `NOAA, RONI${previstas.length ? '; NMME e Copernicus, pelo monitor de teleconexões' : ''}`, refs: [{ nome: ep.tipo, valor: ep.tipo === 'El Niño' ? 0.5 : -0.5, casas: 1 }],
    nota: previstas.length ? `Rodadas de ${mesAno(rodada)}. Os modelos preveem o Niño 3.4; a central passa para a escala do RONI, com erro típico de ${num(nino.erro, 2)} °C só nessa conversão.` : null,
    series: [{ nome: episodio(ep.atual), v: atual.roni, cor: 'var(--agua)', largura: 3 }, ...previstas.map(([id, v]) => ({ nome: CONJUNTOS[id].nome, v, cor: CONJUNTOS[id].cor, traco: true, largura: 2.5 })),
      ...maiores.map((l, k) => ({ nome: episodio(l.ano), v: l.roni, cor: `var(--c${k + 2})`, rotulo: true, largura: 1.5 }))],
    faixa: modelos.length > 1 ? { nome: `Do menor ao maior dos ${modelos.length} modelos europeus`, min: borda(Math.min), max: borda(Math.max), cor: EUROPEUS.cor } : null,
    fundo: resto.map((l) => ({ nome: episodio(l.ano), v: l.roni })), nomeFundo: `Outros ${resto.length}, desde ${resto[0]?.ano}`,
  });
}

async function semanas() {
  const ds = await Promise.all(REGIOES.map((r) => serie('clima.nino_semanal', r, '728d')));
  return grafico({
    ref: 'clima.nino_semanal', titulo: 'Regiões Niño, semana a semana', sub: 'Anomalia relativa em °C: o mar da região contra a média dos trópicos. Do leste (1+2) para o oeste (4).', unidade: '°C', casas: 1, altura: 330, zero: true,
    x: ds[0].datas.map(ms), fonte: 'NOAA, semana centrada na quarta-feira', series: REGIOES.map((r, i) => ({ nome: r, v: ds[i].campos.relativa, cor: `var(--c${i + 1})`, rotulo: true })),
  });
}

async function mar() {
  const [t, contornos] = await Promise.all([dados('mapa/meses'), dados('mapa/contornos')]);
  const campos = Object.fromEntries(Object.entries(t.mar).filter(([, c]) => c).map(([k, c]) => [k, abrir(c)]));
  const meses = (k) => (campos[k] ? Array.from({ length: campos[k].meses }, (_, i) => campos[k].inicio + i) : []);
  const obs = meses('observado');
  let qual = `observado:${obs.at(-1)}`;
  const alvo = h('div'), desenhar = () => trocar(alvo, async () => {
    const [k, m] = [qual.split(':')[0], +qual.split(':')[1]];
    return mapa({
      titulo: `Temperatura do mar em ${mesAno(textoDe(m))}${k === 'observado' ? '' : `, previsão ${k === 'nmme' ? 'do NMME' : 'dos modelos europeus'}`}`,
      sub: 'Diferença para a média de 1991 a 2020, em °C. O tracejado é a área que entra em Anos de similaridade.', campo: campos[k], valores: media(campos[k], [m]), cores: MAR, area: OCEANOS, contornos, moldura: AREA_PARECIDOS, unidade: '°C', casas: 1, medida: 'Anomalia',
      ref: k === 'observado' ? 'mar' : k, fonte: k === 'observado' ? 'NOAA, ERSST v5, pelo monitor de teleconexões' : k === 'nmme' ? 'NOAA, NMME, pelo monitor de teleconexões' : 'Copernicus (C3S), pelo monitor de teleconexões', nota: k === 'europeus' ? COPERNICUS : null,
    });
  });
  await desenhar();
  const grupo = (k, nome) => ({ grupo: nome, itens: meses(k).map((m) => [`${k}:${m}`, `${mesAno(textoDe(m))}${k === 'observado' ? '' : `, ${CONJUNTOS[k].nome}`}`]) });
  return [h('div', { class: 'filtros', style: { margin: '0 0 12px' } }, seletor({ rotulo: 'Mês do mapa', valor: qual, opcoes: [{ ...grupo('observado', 'Observado'), itens: grupo('observado').itens.reverse() }, ...Object.keys(CONJUNTOS).filter((k) => campos[k]).map((k) => grupo(k, `Previsto, ${CONJUNTOS[k].nome}`))], aoMudar: (v) => { qual = v; desenhar(); } })), alvo];
}

const quadro = (indices) => tabela({
  nome: 'Índices climáticos', linhas: indices, semOrdem: true, ref: ['clima.roni', 'clima.nino_semanal', 'mar'], nota: 'Fonte: NOAA, monitor de teleconexões e UNIFEI. Posição entre os mesmos meses de todos os anos da série: 1º é o maior valor. RONI e ONI: trimestre móvel, no mês central. Regiões Niño: anomalia relativa.',
  colunas: [
    { id: 'nome', nome: 'Índice', tipo: 'texto', ver: (l) => h('a', { href: `#series?id=${l.serie}&dims=${fatia(l.local)}&campos=${l.campo}&periodo=1827d` }, l.nome) },
    { id: 'grupo', nome: 'Onde', tipo: 'texto' }, { id: 'leitura', nome: 'Leitura', tipo: 'texto', ver: (l) => h('div', { style: { 'min-width': '190px' } }, l.leitura) }, { id: 'mes', nome: 'Mês', tipo: 'texto', valor: (l) => mesAno(l.mes) },
    { id: 'valor', nome: 'Valor', tipo: 'numero', ver: (l) => h('strong', {}, sinal(l.valor, l.casas)) }, { id: 'unidade', nome: 'Unidade', tipo: 'texto' },
    { id: 'anterior', nome: 'Mês anterior', tipo: 'numero', ver: (l) => sinal(l.anterior, l.casas) }, { id: 'ano_antes', nome: 'Um ano antes', tipo: 'numero', ver: (l) => sinal(l.ano_antes, l.casas) },
    { id: 'posicao', nome: 'Posição no mês', tipo: 'numero', ver: (l) => `${l.posicao}º de ${l.anos}` }, { id: 'desde', nome: 'Desde', tipo: 'texto' },
  ],
});

export default async function clima() {
  const [r, p] = await Promise.all([dados('clima'), previsao()]);
  const temas = (lista, quais) => quais.map((q) => lista.find((f) => f.tema === q)).filter(Boolean);
  const [semanal, mapaDoMar] = await Promise.all([semanas(), p ? mar() : null]);
  return [
    cabeca('El Niño e índices do clima', 'Onde está o Pacífico, para onde os modelos o levam e como estão os outros índices.', ['clima.roni', 'clima.nino_semanal', 'nmme', 'europeus']),
    fatos([...temas(r.fatos, ['Pacífico', 'Onde']), ...temas(p?.fatos || [], ['Previsão']), ...temas(r.fatos, ['Atlântico'])]),
    h('div', { class: 'grade' }, curvas(r.episodios, p?.nino), semanal),
    mapaDoMar ? h('div', { style: { 'margin-top': '16px' } }, mapaDoMar) : null,
    secao('Quadro de índices', null, quadro(r.indices)),
    secao('Como ler', null, notas([
      'RONI: índice com que a NOAA classifica El Niño e La Niña desde fevereiro de 2026. É a anomalia do Niño 3.4 menos a média dos trópicos. O ONI, usado antes, não desconta o aquecimento dos trópicos e hoje dá um número maior para o mesmo mar.',
      'Força pelo RONI ou ONI, em módulo: fraco a partir de 0,5; moderado, 1,0; forte, 1,5; muito forte, 2,0.',
      'RONI, Atlântico tropical e o índice do anticiclone saem com cerca de dois meses de atraso; os demais, com um.',
      'SASDI: a UNIFEI publica o nordeste menos o sudoeste do Atlântico Sul. Parte dos estudos usa o sinal contrário.',
      'Os padrões do Hemisfério Norte (AO, NAO, PNA e outros) estão em Séries e entram na conta da relação com a ENA.',
    ])),
  ];
}
