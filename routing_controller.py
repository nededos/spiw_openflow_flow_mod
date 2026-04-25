"""
Plik: project_controller.py
Opis: Inteligentny sterownik SDN dla POX obsługujący 3 scenariusze:
      1. Utrzymanie opóźnienia poniżej progu SLA
      2. Najniższe opóźnienie z histerezą
      3. Najwyższa przepustowość (Load Balancing)

Per-flow routing: każda para (src_ip, dst_ip) ma własny aktywny port
i jest śledzona niezależnie. Dzięki temu h1->h4 i h2->h5 nie
interferują ze sobą w logach ani w decyzjach routingu.
"""

from pox.core import core
import pox.openflow.libopenflow_01 as of
from pox.lib.recoco import Timer

log = core.getLogger()

# ============================================================
# KONFIGURACJA
# ============================================================
AKTYWNY_SCENARIUSZ   = 1
PROG_RTT_MS          = 67   # Scenariusz 1: maks. akceptowalny RTT
HISTEREZA_MS         = 15   # Scenariusz 2: min. różnica one-way do zmiany trasy
MIN_ROZNICA_PAKIETOW = 10   # Scenariusz 3: min. różnica pakietów do zmiany trasy
# ============================================================

# DPIDy switchy
s1_dpid = s2_dpid = s3_dpid = s4_dpid = s5_dpid = 0

# Hosty po lewej stronie (za s1) i prawej (za s5)
HOSTY_S1 = {"10.0.0.1": 1, "10.0.0.2": 2, "10.0.0.3": 3}
HOSTY_S5 = {"10.0.0.4": 4, "10.0.0.5": 5, "10.0.0.6": 6}

# Trasy główne w s1: port -> opóźnienie one-way e2e (ms)
opoznienia = {4: 12, 5: 52, 6: 102}
sekundy    = 0

# ============================================================
# STAN PER-FLOW
#
# aktywne_porty[(src_ip, dst_ip)] = port wyjściowy w s1
# Inicjalizowany domyślnie portem 4 przy pierwszym pakiecie.
# ============================================================
aktywne_porty = {}

# Scenariusz 3: statystyki per port
ruch_porty    = {4: 0, 5: 0, 6: 0}
prev_tx_porty = {4: 0, 5: 0, 6: 0}


def get_rtt(port):
    return opoznienia[port] * 2

def nazwa_hosta(ip):
    """Zamienia IP na czytelną nazwę np. '10.0.0.3' -> 'h3'."""
    return f"h{ip.split('.')[-1]}"

def get_lub_inicjuj_port(src_ip, dst_ip):
    """Zwraca aktywny port dla pary. Jeśli nie istnieje - inicjuje port 4."""
    klucz = (src_ip, dst_ip)
    if klucz not in aktywne_porty:
        aktywne_porty[klucz] = 4
    return aktywne_porty[klucz]

def zmien_trase(src_ip, dst_ip, nowy_port):
    """
    Aktualizuje port dla konkretnej pary (src_ip, dst_ip) w s1.
    Instaluje FLOW_MOD dopasowany do src+dst, nie nadpisując innych par.
    """
    global s1_dpid
    klucz     = (src_ip, dst_ip)
    stary_port = aktywne_porty.get(klucz, 4)

    if nowy_port == stary_port:
        return

    src_name = nazwa_hosta(src_ip)
    dst_name = nazwa_hosta(dst_ip)
    print(
        f"\n[DECYZJA] {src_name}->{dst_name}: "
        f"PORT {stary_port} (RTT≈{get_rtt(stary_port)}ms) "
        f"-> PORT {nowy_port} (RTT≈{get_rtt(nowy_port)}ms)"
    )
    aktywne_porty[klucz] = nowy_port

    conn = core.openflow.getConnection(s1_dpid)
    if conn is None:
        return

    # FLOW_MOD z dopasowaniem src_ip + dst_ip -> unikalny dla tej pary
    msg = of.ofp_flow_mod()
    msg.command       = of.OFPFC_MODIFY_STRICT
    msg.priority      = 200
    msg.match.dl_type = 0x0800
    msg.match.nw_src  = src_ip
    msg.match.nw_dst  = dst_ip
    msg.actions.append(of.ofp_action_output(port=nowy_port))
    conn.send(msg)

def zastosuj_scenariusz(src_ip, dst_ip):
    """Uruchamia aktywny scenariusz dla jednej pary hostów."""
    klucz       = (src_ip, dst_ip)
    obecny_port = aktywne_porty.get(klucz, 4)
    obecny_ow   = opoznienia[obecny_port]
    obecny_rtt  = get_rtt(obecny_port)
    src_name    = nazwa_hosta(src_ip)
    dst_name    = nazwa_hosta(dst_ip)

    print(
        f"  [{src_name}->{dst_name}] port={obecny_port} "
        f"one-way={obecny_ow}ms RTT≈{obecny_rtt}ms"
    )

    if AKTYWNY_SCENARIUSZ == 1:
        # CEL: Znajdź dowolną trasę poniżej progu SLA i na niej zostań.
        # Zmiana następuje TYLKO gdy obecna trasa przekracza próg.
        # Gdy obecna trasa spełnia SLA - nie zmieniamy, nawet jeśli
        # istnieje szybsza (nie o to chodzi w tym scenariuszu).
        if obecny_rtt > PROG_RTT_MS:
            print(f"  [SC1] RTT {obecny_rtt}ms przekracza próg {PROG_RTT_MS}ms, szukam trasy poniżej progu...")
            for port, _ in sorted(opoznienia.items(), key=lambda x: x[1]):
                if get_rtt(port) <= PROG_RTT_MS:
                    zmien_trase(src_ip, dst_ip, port)
                    return
            # Żadna trasa nie spełnia SLA - wybierz najmniej złą
            print(f"  [SC1] Brak trasy spełniającej SLA! Wybieram najlepszą dostępną.")
            zmien_trase(src_ip, dst_ip, min(opoznienia, key=opoznienia.get))
        else:
            print(f"  [SC1] RTT {obecny_rtt}ms OK (próg {PROG_RTT_MS}ms), brak zmiany.")

    elif AKTYWNY_SCENARIUSZ == 2:
        # CEL: Zawsze używaj najszybszej dostępnej trasy.
        # Histereza zapobiega flappingowi gdy trasy mają zbliżone opóźnienia.
        # W przeciwieństwie do SC1 - aktywnie wróci na trasę 1 gdy ta
        # zostanie naprawiona i znów będzie najszybsza.
        najlepszy_port = min(opoznienia, key=opoznienia.get)
        roznica = obecny_ow - opoznienia[najlepszy_port]
        if roznica > HISTEREZA_MS:
            print(f"  [SC2] Różnica {roznica}ms > histereza {HISTEREZA_MS}ms, przełączam na port {najlepszy_port}.")
            zmien_trase(src_ip, dst_ip, najlepszy_port)
        else:
            print(f"  [SC2] Różnica {roznica}ms <= histereza, pozostaję na porcie {obecny_port}.")

    elif AKTYWNY_SCENARIUSZ == 3:
        # Najniższe obciążenie
        najluzniejszy   = min(ruch_porty, key=ruch_porty.get)
        najbardziej_zaj = max(ruch_porty, key=ruch_porty.get)
        roznica_pkts    = ruch_porty[najbardziej_zaj] - ruch_porty[najluzniejszy]
        if roznica_pkts >= MIN_ROZNICA_PAKIETOW:
            zmien_trase(src_ip, dst_ip, najluzniejszy)

def _timer_func():
    """Główna pętla co 2 sekundy."""
    global sekundy, opoznienia, s1_dpid
    if core.openflow.getConnection(s1_dpid) is None:
        return

    # Pobierz statystyki portów (Scenariusz 3)
    core.openflow.getConnection(s1_dpid).send(
        of.ofp_stats_request(body=of.ofp_port_stats_request())
    )

    # Symulacja awarii/naprawy zsynchronizowana z project.py
    sekundy += 2
    if sekundy == 16:
        opoznienia[4] = 202
        print(f"\n[AWARIA  t={sekundy}s] Trasa 1: one-way={opoznienia[4]}ms RTT≈{get_rtt(4)}ms")
    elif sekundy == 32:
        opoznienia[4] = 12
        print(f"\n[NAPRAWA t={sekundy}s] Trasa 1: one-way={opoznienia[4]}ms RTT≈{get_rtt(4)}ms")

    # Zastosuj scenariusz dla każdej aktywnej pary osobno
    if not aktywne_porty:
        print(f"[{sekundy}s] Brak aktywnych przepływów.")
        return

    print(f"\n[{sekundy}s] Scenariusz {AKTYWNY_SCENARIUSZ} | Sprawdzam {len(aktywne_porty)} przepływ(ów):")
    for (src_ip, dst_ip) in list(aktywne_porty.keys()):
        zastosuj_scenariusz(src_ip, dst_ip)

def _handle_portstats_received(event):
    global s1_dpid, ruch_porty, prev_tx_porty
    if event.connection.dpid != s1_dpid:
        return
    for f in event.stats:
        if f.port_no in [4, 5, 6]:
            ruch_porty[f.port_no]    = f.tx_packets - prev_tx_porty[f.port_no]
            prev_tx_porty[f.port_no] = f.tx_packets

def _handle_ConnectionUp(event):
    global s1_dpid, s2_dpid, s3_dpid, s4_dpid, s5_dpid
    dpid = event.connection.dpid
    for m in event.connection.features.ports:
        if   m.name == "s1-eth1": s1_dpid = dpid
        elif m.name == "s2-eth1": s2_dpid = dpid
        elif m.name == "s3-eth1": s3_dpid = dpid
        elif m.name == "s4-eth1": s4_dpid = dpid
        elif m.name == "s5-eth1": s5_dpid = dpid

    if all([s1_dpid, s2_dpid, s3_dpid, s4_dpid, s5_dpid]):
        print("=" * 60)
        print(f"Wszystkie switche połączone. Scenariusz: {AKTYWNY_SCENARIUSZ}")
        print(f"Opóźnienia one-way e2e: {opoznienia}")
        print("=" * 60)
        Timer(2, _timer_func, recurring=True)

def _handle_PacketIn(event):
    """
    Obsługa pierwszego pakietu nowego przepływu.
    Rejestruje parę (src, dst) i instaluje reguły per-flow w switchach.
    """
    global s1_dpid, s2_dpid, s3_dpid, s4_dpid, s5_dpid
    packet = event.parsed
    arp_pkt = packet.find('arp')
    ip_pkt  = packet.find('ipv4')
    dpid    = event.connection.dpid

    # --- S1 ---
    if dpid == s1_dpid:
        # Ustal src i dst IP
        if ip_pkt:
            src_ip = str(ip_pkt.srcip)
            dst_ip = str(ip_pkt.dstip)
        elif arp_pkt:
            src_ip = str(arp_pkt.protosrc)
            dst_ip = str(arp_pkt.protodst)
        else:
            return

        # Ruch wychodzący z lewej (h1/h2/h3) -> prawa (h4/h5/h6)
        if src_ip in HOSTY_S1 and dst_ip in HOSTY_S5:
            port = get_lub_inicjuj_port(src_ip, dst_ip)
            print(
                f"[PacketIn s1] Nowy przepływ "
                f"{nazwa_hosta(src_ip)}->{nazwa_hosta(dst_ip)}, port={port}"
            )

            if arp_pkt:
                msg = of.ofp_packet_out(data=event.ofp)
                msg.actions.append(of.ofp_action_output(port=port))
                event.connection.send(msg)

            # Reguła per-flow: dopasowanie src+dst
            msg = of.ofp_flow_mod()
            msg.priority      = 200
            msg.match.dl_type = 0x0800
            msg.match.nw_src  = src_ip
            msg.match.nw_dst  = dst_ip
            msg.actions.append(of.ofp_action_output(port=port))
            event.connection.send(msg)

        # Ruch powrotny: prawa -> lewa
        elif src_ip in HOSTY_S5 and dst_ip in HOSTY_S1:
            out_port = HOSTY_S1[dst_ip]
            if arp_pkt:
                msg = of.ofp_packet_out(data=event.ofp)
                msg.actions.append(of.ofp_action_output(port=out_port))
                event.connection.send(msg)
            msg = of.ofp_flow_mod()
            msg.priority      = 100
            msg.match.dl_type = 0x0800
            msg.match.nw_dst  = dst_ip
            msg.actions.append(of.ofp_action_output(port=out_port))
            event.connection.send(msg)

    # --- s2, s3, s4: proste przekazywanie port1 <-> port2 ---
    elif dpid in [s2_dpid, s3_dpid, s4_dpid]:
        for in_p, out_p in [(1, 2), (2, 1)]:
            msg = of.ofp_flow_mod()
            msg.priority      = 10
            msg.match.in_port = in_p
            msg.actions.append(of.ofp_action_output(port=out_p))
            event.connection.send(msg)

    # --- S5 ---
    elif dpid == s5_dpid:
        if ip_pkt:
            dst_ip = str(ip_pkt.dstip)
        elif arp_pkt:
            dst_ip = str(arp_pkt.protodst)
        else:
            return

        # Ruch do h4/h5/h6
        if dst_ip in HOSTY_S5:
            out_port = HOSTY_S5[dst_ip]
            if arp_pkt:
                msg = of.ofp_packet_out(data=event.ofp)
                msg.actions.append(of.ofp_action_output(port=out_port))
                event.connection.send(msg)
            msg = of.ofp_flow_mod()
            msg.priority      = 100
            msg.match.dl_type = 0x0800
            msg.match.nw_dst  = dst_ip
            msg.actions.append(of.ofp_action_output(port=out_port))
            event.connection.send(msg)

        # Powrót do h1/h2/h3 - odsyłamy portem 1 (przez s2, uproszczenie)
        elif dst_ip in HOSTY_S1:
            if arp_pkt:
                msg = of.ofp_packet_out(data=event.ofp)
                msg.actions.append(of.ofp_action_output(port=1))
                event.connection.send(msg)
            msg = of.ofp_flow_mod()
            msg.priority      = 100
            msg.match.dl_type = 0x0800
            msg.match.nw_dst  = dst_ip
            msg.actions.append(of.ofp_action_output(port=1))
            event.connection.send(msg)

def launch():
    core.openflow.addListenerByName("PortStatsReceived", _handle_portstats_received)
    core.openflow.addListenerByName("ConnectionUp",      _handle_ConnectionUp)
    core.openflow.addListenerByName("PacketIn",          _handle_PacketIn)