// Entenda a operação: o que a água, as linhas e os limites fazem com a geração e com o preço, em exemplos que se mexem e com os números do dia.
import { h, num, data, dia, seletor, segmentos, cabeca, secao, colar, soNaPagina } from '../nucleo.js';
import { area, moldura, grafico } from '../graficos.js';
import { veja } from '../partes.js';
import { notas, opcional } from '../clima/comum.js';
import { vazao, VERTE } from '../operacao/cascata.js';
import { DIA, FONTE, GERACAO } from '../operacao/ficha.js';
import { barragem, descida, doisMercados, puxador } from '../operacao/exemplos.js';

const LIMITE = 'dessem.limites', NA_BARRAGEM = ['Furnas', 'Itumbiara', 'Três Marias', 'Sobradinho', 'Tucuruí', 'Serra da Mesa', 'Itaipu', 'Jupiá', 'Xingó', 'Salto Caxias'], NO_RIO = ['Furnas', 'Nova Ponte', 'Emborcação', 'Barra Bonita', 'Jurumirim', 'Foz do Areia', 'Barra Grande', 'Três Marias', 'Serra da Mesa'];
const redondo = (v) => { const p = 10 ** Math.floor(Math.log10(Math.max(1, v))); return Math.ceil(v / (p / 2)) * (p / 2); }, passoDe = (max) => (max >= 8000 ? 50 : max >= 2000 ? 10 : max >= 400 ? 5 : 1);
const fato = (r, tema) => r?.fatos.find((f) => f.tema.startsWith(tema))?.texto;

/** O desenho de um lado e, do outro, o que ele quer dizer agora. */
const exemplo = (op) => { const q = moldura({ semTabela: true, recentePrimeiro: false, ...op }); q.classList.add('exemplo'); return q; };

/** Uma pergunta, o que o dia respondeu e onde ver. */
function perguntas(operacao, intercambio, cascatas) {
  const plano = fato(intercambio, 'No DESSEM'), q = [
    ['O dia saiu como o ONS programou?', 'Todo dia o ONS programa quanto cada fonte vai gerar. A diferença para o que aconteceu mostra quem errou (carga, vento, sol) e quem cobriu o erro, quase sempre a água.', fato(operacao, 'Contra o programa'), ['operacao', 'Operação do dia']],
    ['Algum caminho entre regiões encheu?', 'Se um caminho chega ao limite, a energia que sobra de um lado não chega ao outro. É aí que os preços podem se separar.', plano ? `No plano de ${dia(intercambio.deck.dia)}, ${plano[0].toLowerCase()}${plano.slice(1)}` : fato(intercambio, 'Quem mandou'), ['intercambio', 'Intercâmbio e limites']],
    ['Quem está vertendo, e com turbina parada?', 'Verter com as turbinas cheias é água demais. Verter com turbina parada é energia demais, ou falta de linha para levá-la, e costuma vir com preço baixo.', fato(operacao, 'Água vertida') || fato(cascatas, 'Vertendo'), ['cascatas', 'Diagramas das usinas']],
    ['Quem enche e quem esvazia?', 'Reservatório que enche guarda energia para depois; o que esvazia está cobrindo o presente.', fato(cascatas, 'Reservatórios em sete dias') || fato(operacao, 'Reservatórios'), ['mapa-usinas?ver=reservatorio', 'Mapa 3D das usinas']],
  ];
  return h('ol', { class: 'perguntas' }, q.map(([titulo, porque, resposta, [rota, nome]]) => h('li', {}, h('h3', {}, titulo), h('p', { class: 'fino' }, porque), resposta ? h('p', {}, colar(resposta)) : null, h('p', {}, h('a', { href: `#${rota}` }, nome)))));
}

// ---------------------------------------------------------------- a usina

function usina(us, quando) {
  const lista = NA_BARRAGEM.map((n) => us.find((u) => u.nome === n)).filter((u) => u && u.produz && u.turbinas && u.turbinada != null && (u.afluente ?? u.defluente) != null);
  if (!lista.length) return null;
  let u, e, mexido = false;
  const frase = h('div', { class: 'conclusao', 'aria-live': 'polite' }), origem = h('span'), fio = () => u.tipo === 'fio';
  const conta = () => {
    let turbina = e.turbina, verte = fio() ? 0 : e.verte, volume = fio() ? 100 : e.volume;
    if (volume <= 0) { turbina = Math.min(turbina, e.chega); verte = Math.min(verte, e.chega - turbina); }
    if (fio()) turbina = Math.min(turbina, e.chega);
    const sobra = e.chega - turbina - verte, forcada = volume >= 100 && sobra > 0 ? sobra : 0;
    return { fio: fio(), chega: e.chega, turbina, verte: verte + forcada, forcada, guarda: sobra - forcada, volume, mw: turbina * u.produz, perdida: (verte + forcada) * u.produz, folga: Math.max(0, u.turbinas - turbina), maior: e.maior };
  };
  const desenho = area((larg) => barragem(larg, conta()));
  const pintar = () => {
    const c = conta(), l = Math.round(desenho.clientWidth), pontos = u.util ? (c.guarda * 86400) / (u.util * 1e4) : null; if (l) desenho.replaceChildren(desenho.desenhar(l));
    const texto = [];
    if (c.verte >= VERTE) {
      const cabe = Math.min(c.verte, c.folga);
      texto.push(cabe > 0.05 * c.verte ? `Vertem ${vazao(c.verte)} m³/s, e as turbinas ainda tinham lugar para ${vazao(cabe)}. É o vertimento turbinável: essa água daria ${num(cabe * u.produz)} MW, mas faltou consumo, linha para levar a energia ou máquina disponível.` : `Vertem ${vazao(c.verte)} m³/s com as turbinas cheias. É água demais: por mais que o sistema precise, ela não tem como gerar.`);
      if (!c.fio && c.volume < 100) texto.push('O reservatório ainda tinha espaço. Na época de chuva a operação verte antes de encher, para receber a próxima cheia sem alagar as cidades de baixo: é o volume de espera.');
    } else texto.push('Nada verte: toda a água que sai gera.');
    if (c.fio) texto.push(`${u.nome} quase não guarda água. O que chega tem de sair no mesmo dia, gerando ou vertendo; quem decide quanto chega são as usinas de cima.`);
    else if (Math.abs(c.guarda) < 1) texto.push('Chega e sai a mesma água: o reservatório fica como está.');
    else texto.push(c.guarda > 0 ? `O reservatório sobe ${num(pontos, 2)} ponto por dia. É energia guardada para quando chover menos ou o preço subir.` : `O reservatório desce ${num(-pontos, 2)} ponto por dia: a usina gera mais do que a água que chega permitiria, gastando o que estava guardado.`);
    frase.replaceChildren(...texto.map((t) => h('p', {}, t)));
    origem.textContent = mexido ? `Exemplo em ${u.nome}, com números escolhidos na página, e não os de ${data(quando)}.` : `${u.nome} em ${data(quando)}, média do dia.`;
  };
  const mudar = (k) => (v) => { e[k] = v; mexido = true; pintar(); }, m3 = (v) => `${vazao(v)} m³/s`;
  const chega = puxador({ rotulo: 'Água que chega', max: 1, valor: 0, ver: m3, aoMudar: mudar('chega') }), turbina = puxador({ rotulo: 'Água nas turbinas', max: 1, valor: 0, ver: m3, aoMudar: mudar('turbina') });
  const volume = puxador({ rotulo: 'Volume útil', max: 100, valor: 0, ver: (v) => `${num(v)}%`, aoMudar: mudar('volume') }), verte = puxador({ rotulo: 'Vertedouro aberto', max: 1, valor: 0, ver: m3, aoMudar: mudar('verte') });
  function abrir(id) {
    u = lista.find((x) => x.id === id); mexido = false;
    const maxChega = redondo(Math.max(1.5 * u.turbinas, 1.3 * (u.afluente ?? u.defluente))), maxTurbina = Math.round(Math.max(u.turbinas, u.turbinada));
    // A usina a fio d'água começa com o que saiu dela no dia, para o vertimento bater com o das outras páginas.
    e = { chega: fio() ? u.defluente : u.afluente ?? u.defluente, turbina: u.turbinada, verte: u.vertida || 0, volume: Math.max(0, Math.min(100, u.volume ?? 100)), maior: maxChega };
    chega.por(e.chega, maxChega, passoDe(maxChega)); turbina.por(e.turbina, maxTurbina, passoDe(maxTurbina)); verte.por(e.verte, maxTurbina, passoDe(maxTurbina)); volume.por(e.volume);
    volume.hidden = verte.hidden = fio(); pintar();
  }
  const escolha = seletor({ rotulo: 'Usina', valor: lista[0].id, opcoes: lista.map((x) => [x.id, x.nome]), aoMudar: abrir }), voltar = h('button', { type: 'button', class: 'botao', onclick: () => abrir(u.id) }, `Voltar a ${dia(quando)}`);
  abrir(lista[0].id);
  return exemplo({ titulo: 'A água que chega tem três destinos', sub: ['Gerar, verter ou ficar guardada. ', origem, soNaPagina(' Mexa nos controles e veja o que muda.')], nome: 'A usina', desenho, ref: [DIA, GERACAO], fonte: FONTE,
    antes: h('div', { class: 'puxadores so-na-pagina' }, escolha, chega, turbina, volume, verte, voltar), embaixo: frase, pegar: () => { const c = conta(); return [[['Grandeza', 'texto'], ['Valor', 'numero', 1], ['Unidade', 'texto']], [['Chega', c.chega, 'm³/s'], ['Passa pelas turbinas', c.turbina, 'm³/s'], ['Verte', c.verte, 'm³/s'], ['Guarda', c.guarda, 'm³/s'], ['Gera', c.mw, 'MW'], ['A água vertida daria', c.perdida, 'MW']]]; } });
}

// ---------------------------------------------------------------- o rio

function rio(us, quando) {
  const por = Object.fromEntries(us.map((u) => [u.id, u])), lista = NO_RIO.map((n) => us.find((u) => u.nome === n)).filter(Boolean);
  if (!lista.length) return null;
  let id = lista[0].id;
  const caminho = () => { const c = []; for (let u = por[id]; u && !c.includes(u); u = por[u.jusante]) c.push(u); return c.filter((u) => u.produz && u.tipo !== 'represa').map((u) => ({ nome: u.nome, mw: 100 * u.produz, cheia: u.vertida >= VERTE, u })); };
  const desenho = area((larg) => descida(larg, caminho())), frase = h('div', { class: 'conclusao', 'aria-live': 'polite' });
  const pintar = () => {
    const c = caminho(), l = Math.round(desenho.clientWidth), soma = (q) => q.reduce((t, i) => t + i.mw, 0), total = soma(c), livres = soma(c.filter((i) => !i.cheia)), cheias = c.filter((i) => i.cheia); if (l) desenho.replaceChildren(desenho.desenhar(l));
    frase.replaceChildren(h('p', {}, `Cada 100 m³/s que passam por ${c[0].nome} geram ${num(c[0].mw)} MW nela e ${num(total)} MW somando as ${c.length} usinas do caminho, até ${c.at(-1).nome}. É por isso que a água guardada no alto do rio vale tanto na conta da EAR.`),
      h('p', {}, cheias.length ? `Em ${dia(quando)}, ${cheias.length} dessas usinas já vertiam. Nelas a água a mais também verteria, e os mesmos 100 m³/s dariam ${num(livres)} MW, ${num((100 * livres) / total)}% do que valem. Segurar água no alto custa pouco num dia assim.` : `Em ${dia(quando)}, nenhuma delas vertia: a água solta em ${c[0].nome} ainda gera no caminho inteiro.`));
  };
  const quadro = exemplo({ titulo: 'A mesma água gera em todas as usinas do caminho', sub: 'Quanto 100 m³/s a mais geram em cada usina, da escolhida até o fim do rio, em MW. A barra vazada é a de uma usina que já vertia.', nome: 'Descida do rio', desenho, embaixo: frase, ref: [DIA, GERACAO], fonte: FONTE,
    antes: h('div', { class: 'filtros justa so-na-pagina' }, seletor({ rotulo: 'A água sai de', valor: id, opcoes: lista.map((u) => [u.id, u.nome]), aoMudar: (v) => { id = v; pintar(); } })),
    pegar: () => [[['Usina', 'texto'], ['MW por 100 m³/s', 'numero', 1], [`Vertia em ${dia(quando)}`, 'texto']], caminho().map((i) => [i.nome, i.mw, i.cheia ? 'sim' : 'não'])] });
  pintar();
  return quadro;
}

// ---------------------------------------------------------------- as linhas

const CASOS = { folga: ['Com folga', { sobra: 6000, limite: 11000, falta: 9000 }], aperta: ['Limite aperta', { sobra: 12000, limite: 7000, falta: 10000 }], sobra: ['Cheio, sem pesar', { sobra: 12000, limite: 7000, falta: 7000 }] };
/** Dois mercados de brinquedo. A sobra do Nordeste custa zero; o que falta no Sudeste sai de usinas cada vez mais caras. Os preços são redondos, só para o exemplo. */
function mercado({ sobra, limite, falta }) {
  const passa = Math.min(sobra, limite, falta), cara = falta - passa, resto = sobra - passa, precoSE = cara <= 0 ? (resto > 0 ? 'no piso' : 'R$ 180') : cara <= 5000 ? 'R$ 180' : 'R$ 450';
  return { sobra, limite, falta, passa, cara, presa: resto, precoSE, precoNE: resto > 0 ? 'no piso' : precoSE };
}
function linhas(intercambio) {
  const e = { ...CASOS.aperta[1] }, frase = h('div', { 'aria-live': 'polite' }), desenho = area((larg) => doisMercados(larg, mercado(e)));
  const pintar = () => {
    const m = mercado(e), l = Math.round(desenho.clientWidth), cheio = m.passa >= m.limite && m.limite > 0; if (l) desenho.replaceChildren(desenho.desenhar(l));
    const texto = m.precoNE !== m.precoSE ? `O caminho encheu em ${num(m.limite)} MW e ainda faltam ${num(m.cara)} MW no Sudeste. Ficam presos no Nordeste ${num(m.presa)} MW, que são cortados: lá o preço vai ao piso, e no Sudeste ele é o da usina mais cara que precisou ligar. A diferença entre os dois é o risco de submercado.`
      : cheio && !m.cara ? 'O caminho está cheio, mas não falta nada no Sudeste. Mais limite não economizaria um real, então ele não pesa no custo e o preço sai igual dos dois lados.'
        : cheio ? 'O caminho leva justamente tudo o que sobrava. O limite está encostado e, com um pouco mais de vento, os preços se separam.'
          : m.presa ? 'Sobra energia dos dois lados: o que o Nordeste tem a mais não encontra quem consuma. O preço fica no piso nos dois, com espaço livre no caminho.' : 'Há espaço no caminho: tudo o que sobra no Nordeste chega ao Sudeste. Os dois dividem a mesma usina mais cara, e o preço é um só.';
    frase.replaceChildren(h('p', {}, texto));
  };
  const mw = (v) => `${num(v)} MW`, mudar = (k) => (v) => { e[k] = v; pintar(); }, p = { sobra: puxador({ rotulo: 'Sobra no Nordeste', max: 14000, passo: 250, valor: e.sobra, ver: mw, aoMudar: mudar('sobra') }), limite: puxador({ rotulo: 'Limite do caminho', max: 14000, passo: 250, valor: e.limite, ver: mw, aoMudar: mudar('limite') }), falta: puxador({ rotulo: 'Falta no Sudeste', max: 14000, passo: 250, valor: e.falta, ver: mw, aoMudar: mudar('falta') }) };
  const casos = segmentos({ rotulo: 'Exemplos', opcoes: Object.entries(CASOS).map(([k, [n]]) => [k, n]), valor: 'aperta', aoMudar: (k) => { Object.assign(e, CASOS[k][1]); for (const [c, q] of Object.entries(p)) q.por(e[c]); pintar(); } }), real = fato(intercambio, 'No DESSEM');
  pintar();
  return exemplo({ titulo: 'Quando o caminho enche, os preços podem se separar', sub: 'Exemplo com números redondos. A sobra do Nordeste é vento e sol além da carga dele, a custo zero; o que falta no Sudeste sai de usinas cada vez mais caras.', nome: 'Dois submercados', desenho, embaixo: h('div', { class: 'conclusao' }, frase, real ? h('p', { class: 'fino' }, h('b', {}, `No plano de ${dia(intercambio.deck.dia)}. `), colar(real)) : null), ref: real ? [LIMITE] : [],
    antes: h('div', { class: 'puxadores so-na-pagina' }, casos, ...Object.values(p)), pegar: () => { const m = mercado(e); return [[['Grandeza', 'texto'], ['MW', 'numero']], [['Sobra no Nordeste', m.sobra], ['Limite', m.limite], ['Falta no Sudeste', m.falta], ['Passa', m.passa], ['Preso no Nordeste', m.presa], ['De usina mais cara no Sudeste', m.cara]]]; } });
}

function limiteDoDia(r) {
  const c = r?.deck?.corredores['ne-se'];
  if (!c?.ida) return null;
  const v = c.ida.filter((y) => y != null), menor = Math.min(...v), k = c.ida.indexOf(menor), hora = (i) => `${Math.floor(i / 2)}h${i % 2 ? '30' : ''}`;
  return grafico({ titulo: `Do Nordeste para o Sudeste, o limite de ${data(r.deck.dia)} vai de ${num(menor)} a ${num(Math.max(...v))} MW`, sub: `O menor é às ${hora(k)}. O caminho é o mesmo; muda o que as outras usinas põem nele.`, nome: 'Limite do dia', unidade: 'MW', x: r.deck.horas.map((_, i) => i / 2), tipoX: 'hora', formatoX: (q) => `${Math.floor(q)}h${q % 1 ? '30' : ''}`, altura: 230,
    series: [{ nome: 'Programado', v: c.fluxo, cor: 'var(--agua)' }, { nome: 'Limite', v: c.ida, cor: 'var(--critico)', traco: true, largura: 1.5, degrau: true }], fonte: 'deck do DESSEM (CCEE)', ref: [LIMITE], recentePrimeiro: false });
}
const CAUSAS = [
  ['Nordeste para o Sudeste', 'sol em Minas Gerais', 'As linhas que trazem a energia do Nordeste entram por Minas, onde as solares já injetam a delas durante o dia. No deck do DESSEM, quando é essa conta que manda, cada 1.000 MW de solar em Minas tiram 850 MW do limite.'],
  ['Nordeste e Norte para o Sudeste', 'geração de Belo Monte', 'Duas linhas de corrente contínua levam a energia de Belo Monte direto ao Sudeste. Quanto mais cheias, menos as linhas vizinhas podem levar, porque seriam elas a segurar a falta se uma das duas caísse.'],
  ['Sudeste para o Sul', 'Itaipu e as usinas do Paranapanema e do Grande', 'Aqui é o contrário: com mais máquinas ligadas no caminho, a tensão fica firme e o limite sobe.'],
  ['Qualquer caminho', 'linha ou equipamento parado', 'O limite não é o que as linhas aguentam, e sim o que elas aguentam se a mais importante cair naquele instante. Com uma já fora, em manutenção, sobra menos.'],
];
const PALAVRAS = [
  ['Afluente e defluente', 'A água que chega ao reservatório e a que sai dele, em m³/s.'], ['Turbinada e vertida', 'As duas partes do que sai: a que gera e a que passa pelo vertedouro sem gerar.'],
  ['Vertimento turbinável', 'Água vertida que caberia em turbina disponível. Sinal de energia sobrando ou de linha faltando.'], ['Volume útil', 'A parte do reservatório que a usina pode usar, de 0% (nível mínimo) a 100% (cheio).'],
  ["Usina a fio d'água", 'A que quase não guarda: gera com o que chega no dia.'], ['Volume de espera', 'Espaço que fica vazio de propósito na época de chuva, para segurar cheias.'],
  ['Rendimento', 'Quantos MW cada m³/s gera. Depende da altura da queda, e por isso cai quando o reservatório baixa.'], ['EAR', 'Energia armazenada: o que a água guardada geraria nela e nas usinas de baixo, em % do máximo.'],
  ['ENA', 'Energia natural afluente: o que a água que chega aos rios geraria, em % da média histórica (MLT).'], ['Intercâmbio', 'A energia que passa de um submercado para outro.'],
  ['Limite de intercâmbio', 'O máximo que o caminho pode levar com segurança. Muda ao longo do dia.'], ['Corte de geração', 'Eólica ou solar mandada gerar menos do que o vento e o sol permitem, por falta de linha ou de consumo.'],
  ['CMO', 'O custo de atender mais 1 MWh, pelo modelo. Zero quer dizer energia sobrando.'], ['PLD', 'O preço que a CCEE publica a partir do CMO, com piso e teto. Por isso o CMO pode ser zero e o PLD, não.'],
];

export default async () => {
  const [u, operacao, intercambio, cascatas] = await Promise.all(['usinas', 'operacao', 'intercambio', 'cascatas'].map(opcional));
  return [
    cabeca('Entenda a operação', 'Como a água, as linhas e os limites viram geração e preço. Os exemplos usam os números do próprio dia, e dá para mexer neles.', [DIA, GERACAO, LIMITE]),
    secao('Quatro perguntas para ler um dia', null, perguntas(operacao, intercambio, cascatas)),
    u ? secao('1. A usina', null, usina(u.usinas, u.dia)) : null,
    u ? secao('2. O rio', null, rio(u.usinas, u.dia)) : null,
    secao('3. O caminho entre as regiões', null, linhas(intercambio)),
    secao('4. Por que o limite muda ao longo do dia', null, limiteDoDia(intercambio), h('dl', { class: 'palavras largas' }, CAUSAS.map(([caminho, causa, porque]) => h('div', {}, h('dt', {}, `${caminho}: ${causa}`), h('dd', {}, porque))))),
    secao('Palavras que aparecem nestas páginas', null, h('dl', { class: 'palavras' }, PALAVRAS.map(([p, q]) => h('div', {}, h('dt', {}, p), h('dd', {}, q))))),
    secao('O que fica de fora destes exemplos', null, notas(['A usina de verdade também tem vazão mínima para o rio, navegação, irrigação e abastecimento, que obrigam a soltar água mesmo sem precisar da energia.', 'O DESSEM decide tudo ao mesmo tempo, para todas as usinas e meias horas do dia, com o custo da água que vem do DECOMP e do NEWAVE. Os exemplos mostram uma peça de cada vez.'])),
    veja(['operacao', 'Operação do dia'], ['intercambio', 'Intercâmbio e limites'], ['cascatas', 'Diagramas das usinas'], ['mapa-usinas', 'Mapa 3D das usinas'], ['preco', 'PLD e CMO']),
  ];
};
