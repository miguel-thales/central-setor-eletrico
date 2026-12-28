// O que as páginas de previsão e de clima usam em comum.
import { h, dados, MESES, NOMES, CURTOS, ErroDados, colar } from '../nucleo.js';

export const NMME = { nome: 'NMME', cor: 'var(--c7)' }, EUROPEUS = { nome: 'Média dos europeus', cor: 'var(--c5)' };
export const CONJUNTOS = { nmme: NMME, europeus: EUROPEUS };
export const FONTE_PREVISAO = 'NOAA (NMME) e Copernicus (C3S), pelo monitor de teleconexões';
export const FONTE_CHUVA = 'CHIRPS v3 (até 1980, PREC/L da NOAA)';
export const CC_BY = 'https://creativecommons.org/licenses/by/4.0/', fora = (href, texto) => h('a', { href, target: '_blank', rel: 'noopener' }, texto);
/** O crédito que a licença do CHIRPS pede. */
export const creditoChirps = () => [fora('https://doi.org/10.15780/G2JQ0P', 'CHIRPS v3'), ', do Climate Hazards Center da Universidade da Califórnia em Santa Bárbara, licença ', fora(CC_BY, 'CC BY 4.0'), '. '];
export const episodio = (ano) => `${ano}–${String(ano + 1).slice(2)}`;
export const de = (dim) => (dim === 'SIN' ? 'do SIN' : `do ${NOMES[dim]}`);
export const mesAno = (t) => `${MESES[+t.slice(5, 7) - 1]}/${t.slice(0, 4)}`;
export const fatos = (lista) => h('ul', { class: 'fatos' }, lista.map((f) => h('li', {}, h('span', { class: 'tema' }, f.tema), h('span', {}, colar(f.texto)))));
export const notas = (lista) => h('ul', { class: 'notas' }, lista.filter(Boolean).map((t) => h('li', {}, t)));
export const comSubsistema = (b) => `${b.nome} (${CURTOS[b.subsistema]})`;
/** Uma rota, ou null se a fonte dela ainda não foi baixada: quem chama segue com o que tem. */
export const opcional = (rota) => dados(rota).catch((e) => { if (e instanceof ErroDados && e.status === 404) return null; throw e; });
export const previsao = () => opcional('previsao');
