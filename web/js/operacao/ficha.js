// O que uma usina está fazendo com a água: a frase, os números e a linha da tabela, iguais no diagrama e no mapa.
import { h, num, sinal, dia, nivel, CURTOS } from '../nucleo.js';
import { parteVertida, vazao, VERTE } from './cascata.js';

export const DIA = 'usinas.dia', HORA = 'usinas.hora', GERACAO = 'usinas.geracao', FONTE = 'ONS, dados hidrológicos das usinas';
export const TIPO = { reservatorio: 'reservatório', fio: "fio d'água", represa: 'represa sem usina' };
export const horaDe = (t) => `${dia(t)} às ${+t.slice(11, 13)}h`;
/** Para o ONS, Anta, Jordão, Ernestina e Rio Bonito são represas sem usina, mas cada uma tem uma pequena, que gera com parte da água. */
const tipoDe = (n, v) => (n.tipo === 'represa' && v.turbinada > 0 ? 'represa com usina pequena' : TIPO[n.tipo]);
/** O rio, o submercado e o tipo. Dois diagramas juntam rios que não se encontram: neles o nome do diagrama não é o de um rio. */
export const lugar = (n, v, diagrama) => [n.rio || !/ e /.test(diagrama) ? `rio ${n.rio || diagrama}` : diagrama, CURTOS[n.sub], tipoDe(n, v)].filter(Boolean).join(' · ');

/** Por onde sai a água: turbina, vertedouro, canal ou outra saída. `fechou`: o ONS já publicou a energia deste dia, e a usina sem ela não vai ter. */
function caminho(n, v, { agora, fechou }) {
  const gira = v.turbinada > 0, canal = v.transferida > 0, outras = v.outras || 0;
  if (n.tipo === 'represa' && !gira) return canal ? (v.defluente > 0 ? `Não tem turbina: ${vazao(v.transferida)} m³/s seguem pelo canal, e o resto desce o rio.` : 'Não tem turbina: a água segue toda pelo canal.') : v.defluente > 0 ? 'Não tem turbina: a água que sai segue para as usinas de baixo.' : 'Não tem turbina, e não sai água dela.';
  if (v.vertida == null) return gira && v.turbinada >= v.defluente ? 'Toda a água que sai passa pelas turbinas.' : null;
  if (v.vertida >= VERTE) {
    const cabe = v.cabia == null || !v.perdida ? null : v.cabia / v.perdida, nada = 'Nenhuma água passou pelas turbinas: a que saiu verteu.';
    if (cabe >= 0.2) return cabe >= 0.8 ? 'Verte com turbinas paradas: quase toda essa água cabia nelas.' : 'Verte, e parte dessa água cabia em turbinas paradas.';
    if (cabe != null) return gira ? 'Verte: sai mais água do que as turbinas disponíveis conseguem usar.' : `${nada} O ONS não contou máquina disponível para gerar com ela.`;
    return [v.turbinada === 0 ? nada : `Verte${gira && n.turbinas ? ` com as turbinas a ${num(Math.min(100, (100 * v.turbinada) / n.turbinas))}% do máximo delas` : ''}.`, agora ? null : `O ONS ${fechou ? 'não informa' : 'ainda não informou'} se essa água cabia nelas.`].filter(Boolean).join(' ');
  }
  if (!gira) return v.defluente > 0 ? 'Não verte nem gera: a água passa por outras saídas.' : canal ? 'Não verte nem gera: a água segue toda pelo canal.' : n.desvio ? 'Não verte nem gera.' : 'Está parada: não sai água dela.';
  return outras < VERTE ? 'Não verte: toda a água que sai passa pelas turbinas.' : outras < 0.05 * v.defluente ? 'Não verte: quase toda a água que sai passa pelas turbinas.' : 'Não verte, mas parte da água sai sem gerar, por outras saídas.';
}

/** Em uma ou duas frases, o que a usina está fazendo com a água. */
export function leitura(n, v, quando = {}) {
  if (v.defluente == null && v.nivel == null) return 'O ONS não publicou a leitura desta usina neste momento.';
  const frases = [], sai = v.defluente == null ? null : v.defluente + (v.transferida || 0), sobra = v.afluente == null || sai == null ? null : v.afluente - sai;
  if (n.tipo === 'reservatorio' && sobra != null) frases.push(Math.abs(sobra) < Math.max(3, 0.03 * v.afluente) ? 'Chega e sai quase a mesma água: o reservatório fica como está.' : sobra > 0 ? `Está enchendo: chegam ${vazao(sobra)} m³/s a mais do que saem.` : `Está esvaziando: saem ${vazao(-sobra)} m³/s a mais do que chegam.`);
  if (n.tipo === 'reservatorio' && (v.volume < 0 || v.volume > 100)) frases.push(v.volume < 0 ? 'O nível está abaixo do mínimo normal de operação: por isso o volume útil é negativo.' : 'O nível está acima do máximo normal de operação: por isso o volume útil passa de 100%.');
  return [...frases, v.defluente == null ? null : caminho(n, v, quando)].filter(Boolean).join(' ');
}

/** `antes`: o volume útil de sete dias atrás. `agora`: as últimas 24 horas, e não um dia fechado. `fechou`: a energia do dia já é a medida pelo ONS, menos a da usina que ele pulou (`v.conta`). */
export function numeros(n, v, { antes, agora, fechou } = {}) {
  const parte = parteVertida(v), item = (nome, valor, unidade, nota) => h('div', {}, h('dt', {}, nome), h('dd', {}, valor, unidade ? h('small', {}, ` ${unidade}`) : null), nota ? h('dd', {}, nota) : null);
  return [h('p', { class: 'tese' }, leitura(n, v, { agora, fechou })), h('dl', { class: 'numeros' },
    n.tipo !== 'fio' && v.volume != null ? item('Volume útil', nivel(v.volume), null, antes == null ? null : `${sinal(v.volume - antes, 1)} pontos em 7 dias`) : null,
    v.nivel == null ? null : item('Nível', num(v.nivel, 2), 'm', n.maximo && n.minimo && n.maximo > n.minimo ? `opera de ${num(n.minimo, 1)} a ${num(n.maximo, 1)}` : null),
    v.afluente == null ? null : item('Chega', vazao(v.afluente), 'm³/s'), n.tipo === 'represa' && !(v.turbinada > 0) ? null : item('Passa pelas turbinas', vazao(v.turbinada), 'm³/s', n.turbinas && v.turbinada != null ? `${num((100 * v.turbinada) / n.turbinas)}% do máximo delas` : null), item('Verte', vazao(v.vertida), 'm³/s', parte == null ? null : `${num(parte)}% do que sai`),
    v.outras >= VERTE ? item('Outras saídas', vazao(v.outras), 'm³/s', 'escada de peixes, vazão do rio') : null, n.desvio && v.transferida ? item(v.transferida > 0 ? 'Desvia' : 'Recebe pelo canal', vazao(Math.abs(v.transferida)), 'm³/s') : null,
    v.geracao == null ? null : item(agora ? 'Gera' : 'Gerou', num(v.geracao), 'MW médios', fechou && !v.conta ? 'medido pelo ONS' : 'conta pela vazão'),
    v.perdida > 0 ? item('A água vertida daria', num(v.perdida), 'MW médios', v.cabia == null ? 'conta pela vazão' : `${num(v.cabia)} cabiam nas turbinas`) : null),
  agora && v.ate ? h('p', { class: 'fino' }, `A última leitura desta usina é de ${horaDe(v.ate)}.`) : null].filter(Boolean);
}

export const linha = (n, v) => ({ id: n.id, nome: n.nome, tipo: tipoDe(n, v), cheio: n.tipo === 'fio' ? null : v.volume, nivel: v.nivel, chega: v.afluente, turbinada: v.turbinada, vertida: v.vertida, parte: parteVertida(v), sai: v.defluente, gerou: v.geracao });
export const COLUNAS = [{ id: 'nome', nome: 'Usina', tipo: 'texto' }, { id: 'tipo', nome: 'Tipo', tipo: 'texto' }, { id: 'cheio', nome: 'Volume útil, %', tipo: 'numero', casas: 1, ver: (l) => (l.cheio == null ? '–' : nivel(l.cheio)) }, { id: 'nivel', nome: 'Nível, m', tipo: 'numero', casas: 2 }, { id: 'chega', nome: 'Chega, m³/s', tipo: 'numero' },
  { id: 'turbinada', nome: 'Turbinada', tipo: 'numero' }, { id: 'vertida', nome: 'Vertida', tipo: 'numero' }, { id: 'parte', nome: '% vertido', tipo: 'numero' }, { id: 'sai', nome: 'Sai, m³/s', tipo: 'numero' }, { id: 'gerou', nome: 'Geração, MWmed', tipo: 'numero' }];
