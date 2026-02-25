# Methodology — come sono implementati i metodi di classificazione (V3)

Questo documento spiega la metodologia usata in:

- `tooling/registerFaultFinderV3.py`

Obiettivo del tool: a partire da **trace gem5 (tick+PC)** e **ELF RISC‑V**, generare una lista **ordinata (ranked)** di punti di iniezione (principalmente *register faults*), con un punteggio aggregato e motivazioni (“reasons”).

Vincolo chiave: la trace disponibile contiene solo **tick e PC**. Quindi i metodi sono **euristici**, basati su:

- proprietà delle istruzioni (decodifica minima dal `.text` dell’ELF)
- struttura del flusso di controllo *osservato* nella trace
- dipendenze leggere tra registri inferite da un decode minimale

---

## Tool/librerie usate (e cosa fanno)

### 1) `pyelftools`

- Usata per leggere il file ELF e ottenere la sezione `.text`.
- Serve a ricostruire la mappa `PC → bytes istruzione → encoding`.
- In pratica abilita la risoluzione: “dato un PC dalla trace, qual è l’istruzione esatta (16/32 bit) eseguita?”.

Nel codice:

- `ELFFile(...)`, `get_section_by_name('.text')`, `text['sh_addr']`, `text.data()`
- Funzione: `build_text_map()`

### 2) Regex + parser trace

- Il tool non assume un formato gem5 rigidissimo: cerca `tick` e un `PC` in esadecimale.
- Regex:
  - `^\s*(\d+):?.*?(0x[0-9a-fA-F]+)`

Nel codice:

- Funzione: `parse_exec_trace()`

### 3) Decodifica RISC‑V “minimale” (non un disassembler completo)

Per mantenere robustezza e semplicità:

- Determina lunghezza istruzione (RVC 16-bit vs 32-bit) usando i 2 bit meno significativi del primo halfword.
- Per 32-bit:
  - riconosce opcode principali
  - estrae `rd` per classi che scrivono un registro
  - estrae `rs1/rs2` per classi rilevanti
  - per i branch condizionali (`opcode 0x63`) calcola target e fallthrough
- Per 16-bit (RVC): estrae alcune sorgenti “pratiche” per migliorare `write-before-use` su binari compressi.

Nel codice:

- `instr_len_riscv()`
- `opcode32()`, `rd_from_32()`, `srcs_from_32()`
- `branch_target_from_32()`
- `srcs_from_16_basic()`
- Costruzione eventi: `build_exec_events()` → lista di `ExecEvent`

### 4) `jq` (esterno, non usato dal tool)

Nei README viene suggerito per estrarre:

- `fault.fault_string` per creare fault-file
- eventuali `nop.multi_inj.faults[].fault_string`

---

## Pipeline logica (alto livello)

1. **ELF parsing**: costruisce `text_map: Dict[pc, TextInstr]` dalla `.text`.
2. **Trace parsing**: estrae sequenza `[(tick, pc), ...]`.
3. **Event building**: per ogni `(tick,pc)` risolto in `.text`, crea un `ExecEvent` con:
   - encoding e size
   - info minime su `rd`, `srcs`, branch operands/target/fallthrough
4. **Metriche dinamiche (V3)** derivate dalla trace:
   - branch entropy
   - basic-block hotness
   - (opzionale) dominator/post-dominator su CFG dinamico
5. **Ranking**: genera candidati `(tick, pc, reg)` e accumula score/reasons.
6. **Dedup opzionale**: raggruppa per `(pc, reg)` mantenendo il tick migliore.
7. **Output**: JSON con score + motivazioni + fault_string.

---

## Metodi di classificazione (heuristics) — cosa usano e come sono implementati

Di seguito, per ogni metodo, indico:

- **Input**: quali dati usa (trace, ELF, decode)
- **Idea**: perché può essere utile
- **Implementazione**: come viene calcolato in pratica
- **Reason**: stringa che finisce in `reasons[]`

### A) Branch operand

- **Input**: `ExecEvent.is_branch`, `br_rs1`, `br_rs2`
- **Idea**: corrompere un operando di branch può cambiare la direzione del controllo.
- **Implementazione**:
  - per ogni evento branch (solo 32-bit `opcode 0x63`), emette candidati su `x{rs1}` e `x{rs2}` al tick del branch.
- **Reason**: `branch-operand`

### B) Border branch (successore non osservato)

- **Input**: insieme `visited_pcs` (PC risolti nella trace) + `br_target`, `br_fallthrough`
- **Idea**: un branch che punta (target o fallthrough) verso codice mai eseguito nel run “golden” è un punto in cui un fault potrebbe esplorare percorsi nuovi.
- **Implementazione**:
  - se `br_target` non è in `visited_pcs` oppure `br_fallthrough` non è in `visited_pcs`, aggiunge bonus sugli stessi operand registers.
- **Reason**: `border-branch(unvisited-successor)`

### C) Near divergence (modalità due trace)

- **Input**: `--trace2`, confronto sequenze di PC; `--div-window`
- **Idea**: se due run divergono, faultare qualcosa appena prima della divergenza è plausibilmente efficace.
- **Implementazione**:
  - trova il primo indice di divergenza tra `pcs1` e `pcs2`.
  - definisce finestra `[div - div_window, div)`.
  - se un branch cade dentro questa finestra, aggiunge bonus agli operandi.
  - inoltre, anche `write-before-use` dentro la finestra riceve un bonus.
- **Reason**: `near-divergence`

### D) Last control-flow in prefix (modalità due trace)

- **Input**: `--trace2`, posizione divergenza, scan all’indietro per ultimo CF (`branch/jal/jalr`)
- **Idea**: l’ultimo punto di controllo-flusso prima della divergenza è spesso un “gate” decisivo.
- **Implementazione**:
  - identifica l’ultimo evento con opcode in `{BRANCH, JALR, JAL}` nella parte comune.
  - se è un branch condizionale, aggiunge un bonus forte sugli operand registers.
- **Reason**: `last-control-flow-in-prefix`

### E) Write-before-use (dataflow leggero)

- **Input**: `rd` (solo per 32-bit, classi opcode note) + `srcs` su eventi successivi
- **Idea**: se un registro appena scritto viene usato a breve, corrompere la scrittura può propagare l’effetto rapidamente.
- **Implementazione**:
  - per ogni evento con `rd` valido, scansiona i prossimi `--lookahead` eventi.
  - se `rd` compare in `srcs` di un evento futuro, emette candidato su `x{rd}`.
- **Reason**: `write-before-use(lookahead=N)`

---

## Metodi V3 (nuovi) — segnali “trace-only”

### F) Basic-block hotness

- **Input**: sequenza di `ExecEvent` (PC e size) + controllo “sequentiality”
- **Idea**: blocchi che vengono eseguiti spesso sono potenzialmente influenti.
- **Implementazione**:
  - segmenta dinamicamente i basic-block:
    - nuovo blocco se l’istruzione precedente è control-flow (branch/jal/jalr) **o** se il PC non è sequenziale (`pc != prev_pc + prev_size`).
  - conta quante volte ogni block-start PC viene “entrato”.
  - aggiunge bonus `bb_weight * log1p(freq)`.
- **Reason**: `bb-hot(freq=...)`

### G) Dynamic branch entropy

- **Input**: trace raw “PC→nextPC”, più decode branch target/fallthrough da ELF
- **Idea**: branch con comportamento incerto (taken-rate ~50%) sono più “decision-like”.
- **Implementazione**:
  - per ogni coppia consecutiva `(pc, next_pc)` nella trace:
    - se `pc` è un branch condizionale (opcode `0x63`):
      - se `next_pc == target` → taken++
      - se `next_pc == fallthrough` → not_taken++
  - per PC con almeno `--branch-entropy-min-samples` campioni:
    - calcola $p = taken/(taken+not\_taken)$
    - calcola entropia di Shannon (Bernoulli):
      $$H(p) = -p\log_2 p - (1-p)\log_2(1-p)$$
  - aggiunge bonus `branch_entropy_weight * H` ai candidati legati a quel branch.
- **Reason**: `branch-entropy(H=...)`

### H) Branch operand last-definition targeting

- **Input**: `rd` (writer) nel tempo, e branch operands `rs1/rs2`
- **Idea**: invece di colpire l’operando al branch, colpire la **scrittura più recente** che l’ha prodotto può essere più efficace (effetto “puro” sulla definizione).
- **Implementazione**:
  - mantiene una tabella `last_def[reg] = (event_index, tick, pc)` aggiornata quando vede una write a `rd`.
  - quando incontra un branch:
    - per ciascun operando `r`, cerca `last_def[r]` se esiste e se dista ≤ `--branch-def-lookback` eventi.
    - emette candidato al tick/pc della definizione con peso `--branch-def-weight`.
- **Reason**: `branch-operand-last-def`

### I) Dominator / Post-dominator su CFG dinamico

- **Input**: CFG *dinamico* costruito dalle transizioni osservate nella trace (solo nodi in `.text`).
- **Idea**:
  - Un **dominator** (su quel grafo osservato) “domina” molti nodi: ogni cammino dagli entry osservati a quei nodi passa da lì.
  - Un **post-dominator** (dual sul grafo inverso) è spesso un punto di confluenza/uscita: molti cammini verso gli exit osservati passano da lì.

- **Implementazione** (in V3):
  1) Costruisce il CFG dinamico da trace: edge `pc → next_pc` quando entrambi sono in `.text`.
  2) Sceglie root(s) dinamiche:
     - il primo PC risolto della trace
     - tutti i nodi senza predecessori
     - eventuali componenti non raggiungibili vengono trattate come ulteriori roots (per robustezza)
  3) Calcola dominatori con un algoritmo iterativo su bitset (adatto a grafi medi):
     - inizializza `dom[n] = ALL`, poi converge con intersezioni dei predecessori.
  4) Estrae una dominator tree e calcola la **subtree size** (quanti nodi sono nel sottoalbero dominato).
  5) Bonus: `dom_weight * log1p(subtree_size)`.
  6) Per post-dominators:
     - applica lo stesso calcolo al grafo invertito (dominators sul reverse graph) con roots=exits.

- **Safety**:
  - se i nodi dinamici superano `--dom-max-nodes`, l’analisi viene skippata per evitare costi eccessivi.

- **Reasons**:
  - `dominator(size=...)`
  - `postdominator(size=...)`

**Limite importante**: questi (post)dominator sono rispetto al **CFG osservato** nella trace, non al CFG statico completo del binario. Se un edge non appare mai nella trace, non esiste nel grafo e non influenza il risultato.

---

## Metodi NOP/skip (opzionali, “overlay”)

### J) NOP skippability scoring / metadata

- **Input**: encoding istruzione (16/32) dal `.text` + modello + budget `k`
- **Idea**: se un’istruzione può essere trasformata in NOP con pochi flip, è un candidato interessante per “instruction skip”.
- **Implementazione**:
  - target NOP:
    - 32-bit: `addi x0,x0,0` (`0x00000013`)
    - 16-bit: `c.nop` (`0x0001`)
  - calcola `diff_mask = enc XOR nop_encoding`.
  - valuta fattibilità secondo `--nop-model`:
    - `exact`: `diff_mask` deve essere una singola run consecutiva di 1 con lunghezza ≤ `k`
    - `window`: tutti i bit che differiscono devono stare in una finestra di lunghezza ≤ `k`
    - `popcount`: numero di bit diversi ≤ `k`
  - se `--nop-weight > 0`, aggiunge un bonus al candidato se l’istruzione al suo PC è “possible”.
- **Reason**: `nop-skippable(model=...,k=...,metric=...)`

### K) Multi-injection planning (`--multi-inj`)

- **Input**: `diff_mask` della conversione a NOP.
- **Idea**: se il mask non è una run consecutiva unica, la conversione esatta richiede più fault (una per ogni run di 1).
- **Implementazione**:
  - decomposizione del mask in runs: `ones_runs(mask)`.
  - per ogni run, produce una fault line “memoria” con indirizzo `pc + start_bit//8` e `bit_index = start_bit%8`.
  - include `mem_size` (2 o 4) per limitare effetti collaterali.

Nota: è un *piano*, perché il runner tipicamente esegue un fault per simulazione.

Formato output (compatto):

- `nop.multi_inj.tick_start`, `base_address`, `mem_size`, `min_faults`
- `nop.multi_inj.faults[]` contiene voci con:
  - `insn_bit_range` come stringa `"[a, b]"`
  - `byte_offset` (offset in byte rispetto a `base_address`)
  - `bit_index`, `num_bits`

Quindi l’indirizzo effettivo della sotto-iniezione è:

`mem_address = base_address + byte_offset`


---

## Metodi “flip istruzione” (opzionali, security-relevant)

### L) Instruction semantic flips (`--flip-instruction`)

- **Input**: encoding istruzione (16/32) dal `.text` + modello + budget `k`
- **Idea**: alcune modifiche mantengono lo stesso formato/operandi ma cambiano la semantica (es. `beq↔bne`, `add↔sub`), e possono essere ottenute con pochissimi bit flip.
- **Implementazione**:
  - genera varianti “same operands” (toccando solo `funct3` o bit 30) per classi note:
    - branch inversion: `beq↔bne`, `blt↔bge`, `bltu↔bgeu` (tipicamente 1 bit)
    - ALU: `add↔sub`, `srl↔sra`, `srli↔srai`, `slt↔sltu`
    - LOAD: `lb↔lbu`, `lh↔lhu`
    - CSR: `csrrs↔csrrc`, `csrrsi↔csrrci`
    - RVC: `c.beqz↔c.bnez`
  - calcola `mask = original XOR target` e valuta fattibilità con `--flip-model` e `--flip-max-bits`.
  - se esiste almeno una trasformazione fattibile, aggiunge un bonus (pesato per “security relevance”) e una reason:
    - `flip(kind=...,model=...,k=...,metric=...)`
- **Output**:
  - campo JSON `flip`: lista di trasformazioni possibili con `flip_kind`, `description` (es. `beq <-> bne`), `original`, `mask`, `target`.

---

## Note pratiche

- Le euristiche sono pensate per essere **robuste con poca informazione** (tick+PC).
- Alcuni metodi (branch entropy, dom/postdom) dipendono dalla qualità della trace e dalla risoluzione PC→.text.
- Dominators/post-dominators sono **dinamici**: utili per “importanza sul run”, non per proprietà statiche del programma.
