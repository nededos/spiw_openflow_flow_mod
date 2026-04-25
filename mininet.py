#!/usr/bin/python3
# Plik: project.py

from mininet.topo import Topo
from mininet.net import Mininet
from mininet.node import CPULimitedHost
from mininet.link import TCLink
from mininet.util import dumpNodeConnections
from mininet.log import setLogLevel, info
from mininet.cli import CLI
from functools import partial
from mininet.node import RemoteController
from threading import Timer

# ============================================================
# UWAGA na temat opóźnień w Mininet (TCLink):
#
# TCLink stosuje 'tc netem' na OBU końcach każdego linku.
# Oznacza to, że delay='10ms' na linku s1-s2 dodaje 10ms
# zarówno na interfejsie s1-eth4, jak i s2-eth1.
#
# Rzeczywiste one-way opóźnienie end-to-end dla h1 -> h4:
#   Trasa 1 (s1->s2->s5): 1ms(h1-s1) + 10ms + 10ms + 1ms + 1ms(s5-h4) = 23ms  (RTT ≈ 46ms)
#   Trasa 2 (s1->s3->s5): 1ms(h1-s1) + 50ms + 50ms + 1ms + 1ms(s5-h4) = 103ms (RTT ≈ 206ms)
#   Trasa 3 (s1->s4->s5): 1ms(h1-s1) + 100ms + 100ms + 1ms + 1ms(s5-h4) = 203ms (RTT ≈ 406ms)
#
# POPRAWKA: Aby uniknąć podwajania, parametr delay ustawiamy
# TYLKO po stronie s1 (port1), a drugą stronę zostawiamy bez opóźnienia.
# Realizujemy to przez osobne wywołanie config() po starcie sieci.
# ============================================================

class MyTopo(Topo):
    def __init__(self):
        Topo.__init__(self)
        s1, s2, s3, s4, s5 = [self.addSwitch(f's{i}') for i in range(1, 6)]
        h1, h2, h3, h4, h5, h6 = [self.addHost(f'h{i}', mac=f"0:0:0:0:0:{i}") for i in range(1, 7)]

        # Hosty do s1 - małe opóźnienie, pomijalne w obliczeniach
        self.addLink(h1, s1, port2=1, bw=100, delay='1ms')
        self.addLink(h2, s1, port2=2, bw=100, delay='1ms')
        self.addLink(h3, s1, port2=3, bw=100, delay='1ms')

        # POPRAWKA: Linki głównych tras tworzymy BEZ delay w addLink.
        # Opóźnienie ustawimy ręcznie tylko na interfejsach s1-eth4/5/6
        # po uruchomieniu sieci, żeby uniknąć podwajania przez TCLink.
        self.addLink(s1, s2, port1=4, port2=1, bw=100)  # Trasa 1 - cel: 10ms one-way
        self.addLink(s1, s3, port1=5, port2=1, bw=100)  # Trasa 2 - cel: 50ms one-way
        self.addLink(s1, s4, port1=6, port2=1, bw=100)  # Trasa 3 - cel: 100ms one-way

        # Połączenia switchy s2,s3,s4 do s5 - bez opóźnienia
        self.addLink(s2, s5, port1=2, port2=1, bw=100)
        self.addLink(s3, s5, port1=2, port2=2, bw=100)
        self.addLink(s4, s5, port1=2, port2=3, bw=100)

        # Hosty do s5 - małe opóźnienie
        self.addLink(s5, h4, port1=4, bw=100, delay='1ms')
        self.addLink(s5, h5, port1=5, bw=100, delay='1ms')
        self.addLink(s5, h6, port1=6, bw=100, delay='1ms')

def runExperiment():
    topo = MyTopo()
    net = Mininet(
        topo=topo,
        host=CPULimitedHost,
        link=TCLink,
        controller=partial(RemoteController, ip='127.0.0.1', port=6633)
    )
    net.start()

    s1 = net.get('s1')

    # POPRAWKA: Ustawiamy delay tylko na interfejsie s1 (wyjście),
    # dzięki czemu opóźnienie nie jest podwajane przez TCLink.
    # Rzeczywiste one-way delay h1->h4:
    #   Trasa 1: 1ms(h1) + 10ms(s1-eth4) + 0ms(s2-eth1) + 0ms(s2-eth2) + 1ms(s5-h4) ≈ 12ms
    #   Trasa 2: 1ms(h1) + 50ms(s1-eth5) + ... ≈ 52ms
    #   Trasa 3: 1ms(h1) + 100ms(s1-eth6) + ... ≈ 102ms
    info('\n*** Ustawianie opóźnień na interfejsach s1...\n')
    s1.intf('s1-eth4').config(delay='10ms')
    s1.intf('s1-eth5').config(delay='50ms')
    s1.intf('s1-eth6').config(delay='100ms')

    # Funkcje symulujące awarię i naprawę trasy 1
    def degrade_path():
        info('\n*** [AWARIA t=15s] Opóźnienie na trasie 1 (s1-eth4) rośnie do 200ms!\n')
        s1.intf('s1-eth4').config(delay='200ms')

    def restore_path():
        info('\n*** [NAPRAWA t=30s] Opóźnienie na trasie 1 (s1-eth4) wraca do 10ms!\n')
        s1.intf('s1-eth4').config(delay='10ms')

    Timer(15.0, degrade_path).start()
    Timer(30.0, restore_path).start()

    info('\n*** Sieć gotowa.\n')
    info('*** Wpisz "h1 ping h4" aby testować działanie kontrolera.\n')
    info('*** Oczekiwane RTT: Trasa1≈24ms | Trasa2≈104ms | Trasa3≈204ms\n')
    CLI(net)
    net.stop()

if __name__ == '__main__':
    setLogLevel('info')
    runExperiment()