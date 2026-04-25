# SDN Adaptive Routing — POX + Mininet

Projekt laboratoryjny z zakresu **Software Defined Networking (SDN)**. Implementuje inteligentny sterownik OpenFlow w środowisku POX + Mininet, który dynamicznie dostosowuje trasy w sieci według trzech różnych strategii routingu.

---

## Topologia sieci

```
h1 ─┐                    ┌─ h4
h2 ─┤─ s1 ─[10ms]──  s2 ─┤
h3 ─┘    └─[50ms]──  s3 ─┤─ s5 ─┬─ h5
          └─[100ms]─ s4 ─┘      └─ h6
```

- **h1, h2, h3** — hosty źródłowe (podłączone do s1)
- **h4, h5, h6** — hosty docelowe (podłączone do s5)
- **s1** — switch decyzyjny, tutaj kontroler instaluje reguły routingu
- **s2, s3, s4** — switche tranzytowe z różnymi opóźnieniami
- **s5** — switch agregujący po stronie docelowej

Trzy główne trasy przez s1 (opóźnienie one-way e2e):

| Port s1 | Trasa | Opóźnienie one-way | RTT (ping) |
|---------|-------|-------------------|------------|
| 4 | s1 → s2 → s5 | ~12 ms | ~24 ms |
| 5 | s1 → s3 → s5 | ~52 ms | ~104 ms |
| 6 | s1 → s4 → s5 | ~102 ms | ~204 ms |

### Symulacja awarii

W trakcie eksperymentu topologia automatycznie symuluje awarię i naprawę trasy 1:

| Czas | Zdarzenie | RTT trasy 1 |
|------|-----------|-------------|
| 0s   | Start | ~24 ms |
| 15s  | **Awaria** — opóźnienie na s1-eth4 rośnie do 200ms | ~404 ms |
| 30s  | **Naprawa** — opóźnienie wraca do 10ms | ~24 ms |

---

## Scenariusze routingu

Scenariusz wybiera się zmieniając wartość `AKTYWNY_SCENARIUSZ` w `project_controller.py`.

### Scenariusz 1 — SLA Threshold (`AKTYWNY_SCENARIUSZ = 1`)

**Cel:** Utrzymaj RTT przepływu poniżej zadanego progu (`PROG_RTT_MS = 60ms`).

- Jeśli obecna trasa **spełnia próg** → nie zmieniaj, nawet jeśli istnieje szybsza
- Jeśli obecna trasa **przekracza próg** → przełącz na pierwszą trasę spełniającą SLA
- Jeśli **żadna trasa** nie spełnia SLA → wybierz najmniej złą

Zachowanie podczas awarii/naprawy:

```
t=0s:  Trasa 1 RTT=24ms ✓  → zostaje na trasie 1
t=15s: Trasa 1 RTT=404ms ✗ → przełącza na trasę 2 (RTT=104ms > 60ms)
                              przełącza na trasę 3? nie, szuka <60ms
                              brak trasy <60ms → wybiera trasę 2 (najlepsza)
t=30s: Trasa 1 RTT=24ms ✓  → ZOSTAJE na trasie 2 (też spełnia SLA)
```

### Scenariusz 2 — Lowest Latency (`AKTYWNY_SCENARIUSZ = 2`)

**Cel:** Zawsze używaj najszybszej dostępnej trasy.

- Zmiana trasy następuje tylko gdy lepsza trasa jest o `HISTEREZA_MS = 15ms` szybsza (one-way)
- Histereza zapobiega ciągłemu przełączaniu przy zbliżonych opóźnieniach (flapping)
- Aktywnie **wraca** na szybszą trasę gdy ta zostaje naprawiona

Zachowanie podczas awarii/naprawy:

```
t=0s:  Trasa 1 najszybsza (12ms) → trasa 1
t=15s: Trasa 1=202ms, Trasa 2=52ms, różnica=150ms > 15ms → przełącza na trasę 2
t=30s: Trasa 1=12ms, różnica=40ms > 15ms → WRACA na trasę 1
```

> Kluczowa różnica względem SC1: po naprawie SC2 aktywnie wraca na najszybszą trasę, SC1 zostaje tam gdzie jest.

### Scenariusz 3 — Load Balancing (`AKTYWNY_SCENARIUSZ = 3`)

**Cel:** Równomiernie rozłóż ruch między dostępne trasy.

- Co 2 sekundy kontroler odpytuje s1 o statystyki pakietów per port
- Jeśli przepływ siedzi na **najbardziej obciążonym** porcie i różnica względem najluźniejszego przekracza `MIN_ROZNICA_PAKIETOW = 10` → przenieś go na najluźniejszy port
- Przepływy na spokojnych portach nie są ruszane

Przykładowe logi SC3:

```
[SC3] Ruch portów: {4: 150, 5: 3, 6: 3} | Różnica: 147 pkt
  [h1->h4] port=4 - przeciążony, przenoszę na port 5
  [h2->h5] port=4 - przeciążony, przenoszę na port 6

[SC3] Ruch portów: {4: 50, 5: 55, 6: 48} | Różnica: 7 pkt
  [SC3] Ruch wyrównany (różnica 7 < 10), brak zmiany.
```

---

## Wymagania

- [Mininet](http://mininet.org/) (≥ 2.3)
- [POX controller](https://github.com/noxrepo/pox) (wersja `ichthyosaur` / 0.9.0)
- Python 3
- System Linux (testowane na Ubuntu)

---

## Uruchomienie

### 1. Sklonuj repozytorium i skopiuj kontroler do POX

```bash
git clone <url-repozytorium>
cd <nazwa-repozytorium>
cp project_controller.py ~/pox/ext/
```

### 2. Uruchom kontroler POX

```bash
sudo python3 ~/pox/pox.py project_controller
```

Aby zmienić scenariusz, edytuj linię w `project_controller.py`:

```python
AKTYWNY_SCENARIUSZ = 1  # zmień na 2 lub 3
```

### 3. W osobnym terminalu uruchom topologię Mininet

```bash
sudo python3 project.py
```

### 4. Testowanie

**Scenariusze 1 i 2** — zwykły ping:

```bash
mininet> h1 ping h4
```

**Scenariusz 3** — potrzebny ruch iperf:

```bash
# Uruchom serwery iperf na hostach docelowych
mininet> h4 iperf -s &
mininet> h5 iperf -s &
mininet> h6 iperf -s &

# Generuj ruch z kilku hostów jednocześnie
mininet> h1 iperf -c 10.0.0.4 -t 60 &
mininet> h2 iperf -c 10.0.0.5 -t 60 &
mininet> h3 iperf -c 10.0.0.6 -t 60 &
```

---

## Struktura projektu

```
.
├── project.py             # Definicja topologii Mininet
├── project_controller.py  # Sterownik POX (3 scenariusze)
└── README.md
```

---

## Parametry konfiguracyjne

Wszystkie parametry znajdują się na górze `project_controller.py`:

| Parametr | Domyślnie | Opis |
|----------|-----------|------|
| `AKTYWNY_SCENARIUSZ` | `1` | Wybór scenariusza (1, 2 lub 3) |
| `PROG_RTT_MS` | `60` | SC1: maksymalny akceptowalny RTT (ms) |
| `HISTEREZA_MS` | `15` | SC2: minimalna różnica one-way do zmiany trasy (ms) |
| `MIN_ROZNICA_PAKIETOW` | `10` | SC3: minimalna różnica pakietów do zmiany trasy |

---

## Architektura sterownika

Sterownik obsługuje trzy typy zdarzeń OpenFlow:

```
Switch → Sterownik          Sterownik → Switch
─────────────────           ──────────────────
PacketIn          ───────▶  PacketOut (ARP)
PortStatsReceived ───────▶  FlowMod (instalacja reguł)
                            StatsRequest (odpytanie portów)
```

Kluczowe cechy implementacji:

- **Per-flow routing** — każda para `(src_ip, dst_ip)` ma własny aktywny port w s1, śledzone niezależnie w słowniku `aktywne_porty`
- **FlowMod z dopasowaniem src+dst** — reguły dla różnych par nie nadpisują się nawzajem (priorytet 200)
- **Timer co 2 sekundy** — główna pętla decyzyjna sprawdza wszystkie aktywne przepływy
- **Symulacja opóźnień** — kontroler synchronizuje wewnętrzną tabelę `opoznienia[]` z timerami awarii/naprawy z `project.py`
