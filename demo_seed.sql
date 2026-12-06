-- 1. Konta testowe czytelników (hasła bez '$' zahashują się automatycznie przy pierwszym logowaniu)
INSERT INTO uzytkownicy (login, haslo, rola)
VALUES
    ('user1', 'haslo1', 'user'),
    ('user2', 'haslo2', 'user')
ON CONFLICT (login) DO NOTHING;

-- 2. Książka z 1 egzemplarzem (ID 1: Biblia) -> szybki pokaz przejścia Wypożycz -> Zarezerwuj
UPDATE ksiazki
SET liczba_egzemplarzy = 1
WHERE id = 1;

-- 3. Wyczyszczenie poprzednich wpisów testowych dla książek ID 1 i 2 (przydatne po próbie generalnej)
DELETE FROM wypozyczenia
WHERE ksiazka_id IN (1, 2)
  AND uzytkownik_id IN (SELECT id FROM uzytkownicy WHERE login IN ('user1', 'user2'));

-- 4. Przetrzymane wypożyczenie dla user1 (ID 2: Neuromancer, 5 dni po terminie -> 5.00 PLN kary)
INSERT INTO wypozyczenia (ksiazka_id, uzytkownik_id, typ, status, data_wypozyczenia, termin_zwrotu)
VALUES (
    2,
    (SELECT id FROM uzytkownicy WHERE login = 'user1'),
    'wypożyczono',
    'wypozyczone',
    CURRENT_TIMESTAMP - INTERVAL '19 days',
    CURRENT_TIMESTAMP - INTERVAL '5 days'
);