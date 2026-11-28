from unittest.mock import patch
import pytest
from datetime import date, timedelta
from main import app, polacz_z_db

def test_health_ok(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

def test_health_db_error(client):
    with patch("main.polacz_z_db", side_effect=Exception("DB down")):
        res = client.get("/health")
    assert res.status_code == 503

def test_get_ksiazki(client):
    res = client.get("/ksiazki")
    assert res.status_code == 200
    dane = res.json()
    assert isinstance(dane, list)
    assert len(dane) >= 1


def test_get_ksiazka_by_id_ok(client):
    res = client.get("/ksiazki/1")
    assert res.status_code == 200
    assert res.json()["id"] == 1


def test_get_ksiazka_by_id_not_found(client):
    res = client.get("/ksiazki/999999")
    assert res.status_code == 404


def test_create_ksiazka_ok(client):
    payload = {
        "tytul": "[TEST] Diuna Testowa",
        "autor": "[TEST] Frank Herbert",
        "rok": 1965,
        "rodzaj": "Książka",
        "kolor_okladki": "#8b131b",
    }
    res = client.post("/ksiazki", json=payload)
    assert res.status_code == 201
    dane = res.json()
    assert dane["tytul"] == payload["tytul"]
    assert "id" in dane


def test_create_ksiazka_empty_fields_400(client):
    payload = {
        "tytul": "   ",
        "autor": "",
        "rok": 2020,
        "rodzaj": "Książka",
    }
    res = client.post("/ksiazki", json=payload)
    assert res.status_code == 400


def test_update_ksiazka_ok(client):
    utworzona = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Przed edycją",
            "autor": "[TEST] Autor",
            "rok": 2000,
            "rodzaj": "Książka",
        },
    ).json()

    res = client.put(
        f"/ksiazki/{utworzona['id']}",
        json={
            "tytul": "[TEST] Po edycji",
            "autor": "[TEST] Autor",
            "rok": 2001,
            "rodzaj": "Książka",
            "kolor_okladki": "#123456",
        },
    )
    assert res.status_code == 200
    assert res.json()["tytul"] == "[TEST] Po edycji"
    assert res.json()["rok"] == 2001


def test_update_ksiazka_not_found_404(client):
    res = client.put(
        "/ksiazki/999999",
        json={
            "tytul": "[TEST] Brak",
            "autor": "[TEST] Brak",
            "rok": 2000,
            "rodzaj": "Książka",
        },
    )
    assert res.status_code == 404


def test_delete_ksiazka_ok(client):
    utworzona = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Do usunięcia",
            "autor": "[TEST] Autor",
            "rok": 1999,
            "rodzaj": "Komiks",
        },
    ).json()

    res = client.delete(f"/ksiazki/{utworzona['id']}")
    assert res.status_code == 200
    assert res.json()["usuniete_id"] == utworzona["id"]

    po_usunieciu = client.get(f"/ksiazki/{utworzona['id']}")
    assert po_usunieciu.status_code == 404


def test_delete_ksiazka_not_found_404(client):
    res = client.delete("/ksiazki/999999")
    assert res.status_code == 404


def test_historia_zmian_create_update_delete(client):
    utworzona = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Historia Książki",
            "autor": "[TEST] Tester",
            "rok": 2024,
            "rodzaj": "Książka",
        },
    )
    assert utworzona.status_code == 201
    book_id = utworzona.json()["id"]

    edytowana = client.put(
        f"/ksiazki/{book_id}",
        json={
            "tytul": "[TEST] Historia Książki v2",
            "autor": "[TEST] Tester",
            "rok": 2025,
            "rodzaj": "Książka",
            "kolor_okladki": "#8b131b",
        },
    )
    assert edytowana.status_code == 200

    historia_res = client.get(f"/ksiazki/{book_id}/history")
    assert historia_res.status_code == 200
    wpisy = historia_res.json()
    akcje = [w["akcja"] for w in wpisy]
    assert "CREATE" in akcje
    assert "UPDATE" in akcje

    usunieta = client.delete(f"/ksiazki/{book_id}")
    assert usunieta.status_code == 200

    conn = polacz_z_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT akcja FROM historia_zmian WHERE akcja = 'DELETE' AND szczegoly LIKE %s;",
        ("%[TEST] Historia Książki v2%",),
    )
    wpis_delete = cursor.fetchone()
    cursor.close()
    conn.close()
    assert wpis_delete is not None


def test_historia_ksiazki_not_found_404(client):
    res = client.get("/ksiazki/999999/history")
    assert res.status_code == 404



def test_get_uzytkownicy(client):
    res = client.get("/uzytkownicy")
    assert res.status_code == 200
    dane = res.json()
    assert isinstance(dane, list)
    assert any(u["login"] == "admin" for u in dane)


def test_register_and_login_ok(client):
    reg = client.post("/uzytkownicy", json={"login": "uzyt1", "haslo": "haslo123"})
    assert reg.status_code == 201
    assert reg.json()["login"] == "uzyt1"
    assert reg.json()["rola"] == "user"

    login = client.post("/logowanie", json={"login": "uzyt1", "haslo": "haslo123"})
    assert login.status_code == 200
    assert login.json()["login"] == "uzyt1"


def test_register_duplicate_login_400(client):
    client.post("/uzytkownicy", json={"login": "uzyt2", "haslo": "haslo123"})
    dup = client.post("/uzytkownicy", json={"login": "uzyt2", "haslo": "haslo123"})
    assert dup.status_code == 400


def test_login_invalid_credentials_401(client):
    res = client.post("/logowanie", json={"login": "admin", "haslo": "zle_haslo"})
    assert res.status_code == 401



def test_wypozyczenia_flow_and_duplicate_400(client):
    user = client.post("/uzytkownicy", json={"login": "uzyt3", "haslo": "haslo123"}).json()
    book = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Wypożyczana",
            "autor": "[TEST] Autor",
            "rok": 2020,
            "rodzaj": "Książka",
        },
    ).json()

    utworzone = client.post(
        "/wypozyczenia",
        json={"ksiazka_id": book["id"], "uzytkownik_id": user["id"], "typ": "wypożyczono"},
    )
    assert utworzone.status_code == 201

    duplikat = client.post(
        "/wypozyczenia",
        json={"ksiazka_id": book["id"], "uzytkownik_id": user["id"], "typ": "wypożyczono"},
    )
    assert duplikat.status_code == 400

    lista = client.get(f"/wypozyczenia/{user['id']}")
    assert lista.status_code == 200
    assert len(lista.json()) == 1
    assert lista.json()[0]["tytul"] == "[TEST] Wypożyczana"


def test_wypozyczenia_fk_error_400(client):
    res = client.post(
        "/wypozyczenia",
        json={"ksiazka_id": 999999, "uzytkownik_id": 999999, "typ": "wypożyczono"},
    )
    assert res.status_code == 400


def test_get_wypozyczenia_user_not_found_404(client):
    res = client.get("/wypozyczenia/999999")
    assert res.status_code == 404

def test_pobierz_cala_historie_i_filtry(client):
    
    res_create = client.post("/ksiazki", json={
        "tytul": "Test Historia Pelna",
        "autor": "Autor Testowy",
        "rok": 2025,
        "rodzaj": "Książka",
        "kolor_okladki": "#8b131b",
    })
    assert res_create.status_code == 201
    ksiazka_id = res_create.json()["id"]

    res_update = client.put(f"/ksiazki/{ksiazka_id}", json={
        "tytul": "Test Historia Edytowana",
        "autor": "Autor Testowy",
        "rok": 2026,
        "rodzaj": "Książka",
        "kolor_okladki": "#111111",
    })
    assert res_update.status_code == 200

    
    res_by_id = client.get(f"/historia?ksiazka_id={ksiazka_id}")
    assert res_by_id.status_code == 200
    wpisy_id = res_by_id.json()
    assert len(wpisy_id) >= 2
    assert all(w["ksiazka_id"] == ksiazka_id for w in wpisy_id)

    
    res_delete = client.delete(f"/ksiazki/{ksiazka_id}")
    assert res_delete.status_code == 200

    
    res_all = client.get("/historia")
    assert res_all.status_code == 200
    assert len(res_all.json()) >= 3

    
    res_del = client.get("/historia?akcja=delete")
    assert res_del.status_code == 200
    wpisy_del = res_del.json()
    assert len(wpisy_del) >= 1
    assert all(w["akcja"] == "DELETE" for w in wpisy_del)

    
    res_wyk = client.get("/historia?wykonawca=adm")
    assert res_wyk.status_code == 200
    wpisy_wyk = res_wyk.json()
    assert len(wpisy_wyk) >= 1
    assert all("adm" in w["wykonawca"].lower() for w in wpisy_wyk)

    
    wczoraj = (date.today() - timedelta(days=1)).isoformat()
    jutro = (date.today() + timedelta(days=1)).isoformat()
    res_daty = client.get(f"/historia?data_od={wczoraj}&data_do={jutro}")
    assert res_daty.status_code == 200
    assert len(res_daty.json()) >= 1


def test_historia_niepoprawny_format_daty(client):
    res_od = client.get("/historia?data_od=zla-data")
    assert res_od.status_code == 400

    res_do = client.get("/historia?data_do=99-99-9999")
    assert res_do.status_code == 400