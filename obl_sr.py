import re
import os

def oblicz_srednia_ping(nazwa_pliku):
    suma_czasow = 0.0
    liczba_probek = 0
    
    # Wyrażenie regularne szukające wzorca "time=LICZBA"
    wzorzec = re.compile(r'time=([\d.]+)')
    
    try:
        with open(nazwa_pliku, 'r', encoding='utf-8') as plik:
            for linia in plik:
                dopasowanie = wzorzec.search(linia)
                if dopasowanie:
                    # Wyciągamy znalezioną liczbę i zamieniamy na float
                    czas = float(dopasowanie.group(1))
                    suma_czasow += czas
                    liczba_probek += 1
                    
        if liczba_probek > 0:
            srednia = suma_czasow / liczba_probek
            print(f"Plik: {nazwa_pliku}")
            print(f"  -> Przeanalizowano próbek: {liczba_probek}")
            print(f"  -> Średni czas pingu: {srednia:.2f} ms\n")
        else:
            print(f"Plik: {nazwa_pliku}\n  -> Nie znaleziono żadnych wyników 'time=' w pliku.\n")
            
    except FileNotFoundError:
        print(f"Błąd: Nie znaleziono pliku '{nazwa_pliku}'. Upewnij się, że nazwa jest poprawna.\n")

if __name__ == '__main__':
    # Lista plików do przeanalizowania (zgodnie z nazwami na Twoim zrzucie ekranu)
    pliki_do_sprawdzenia = [
        'testh2h6sc1.txt',
        'testh2h6sc2.txt'
    ]
    
    print("--- Analiza logów z Minineta ---\n")
    for plik in pliki_do_sprawdzenia:
        oblicz_srednia_ping(plik)