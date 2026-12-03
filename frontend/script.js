let mojeWypozyczenia = {};

async function SprawdzSesje() {
    mojeWypozyczenia = {};
    let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");

    let powitanie = document.getElementById("powitanie-uzytkownika");
    let linkLogowanie = document.getElementById("link-logowanie");
    let linkRejestracja = document.getElementById("link-rejestracja");
    let btnWyloguj = document.getElementById("btn-wyloguj");
    let panelAdmina = document.getElementById("panel-admina");
    let daneProfilu = document.getElementById("dane-profilu");

    if (tekstUzytkownika !== null) {
        let uzytkownik = JSON.parse(tekstUzytkownika);

        try {
            let checkRes = await fetch("/api/uzytkownicy");
            if (checkRes.ok) {
                let uzytkownicy = await checkRes.json();
                let kontoIstnieje = uzytkownicy.some(u => u.id === uzytkownik.id && u.login === uzytkownik.login);

                if (!kontoIstnieje) {
                    localStorage.removeItem("zalogowanyUzytkownik");
                    return;
                }
            }
        } catch (error) {
            console.error("Błąd weryfikacji sesji:", error);
        }

        powitanie.innerText = "Zalogowany: " + uzytkownik.login;
        linkLogowanie.style.display = "none";
        linkRejestracja.style.display  = "none";
        btnWyloguj.style.display = "inline-block";

        if (uzytkownik.rola === "admin") {
            panelAdmina.style.display = "block";
        }

        let wypozyczone = "Brak wypożyczonych pozycji";
        let response = await fetch("/api/wypozyczenia/" + uzytkownik.id);
        if (response.ok) {
            let lista = await response.json();
            if (lista.length > 0) {
                wypozyczone = "";
                lista.forEach(wpis => {
                    mojeWypozyczenia[wpis.ksiazka_id] = wpis.typ;
                    wypozyczone += wpis.tytul + " (" + wpis.typ + "), ";
                });
            }
        }

        daneProfilu.innerHTML = `
            <p>ID konta: <b>${uzytkownik.id}</b></p>
            <p>Login: <b>${uzytkownik.login}</b></p>
            <p>Rola: <b>${uzytkownik.rola}</b></p>
            <p>Zaległości do zapłaty: <b>0 PLN</b></p>
            <p>Twoje pozycje: <b>${wypozyczone}</b></p>
        `;
    }
}

function Wyloguj() {
    localStorage.removeItem("zalogowanyUzytkownik");
    window.location.href = "index.html";

}

async function PobierzKatalog() {
    let pojemnik = document.getElementById("katalog");
    let wybranyRodzaj = document.getElementById("filtr-rodzaj").value;
    let wpisanyRok = document.getElementById("filtr-rok").value;
    pojemnik.innerHTML = "Pobieranie danych z bazy...";

    try {
        let response = await fetch("/api/ksiazki");
        let ksiazki = await response.json();
        ksiazki.sort((a, b) => a.id - b.id);

        pojemnik.innerHTML = "";

        ksiazki.forEach(ksiazka => {
                    let rok = ksiazka.rok;
                    let rodzaj = ksiazka.rodzaj;

                    if (!rok) {
                        rok = "Brak danych";
                    }
                    if (!rodzaj) {
                        rodzaj = "Brak danych";
                    }

                    if (wybranyRodzaj !== "wszystkie" && rodzaj !== wybranyRodzaj) {
                        return;
                    }
                    if (wpisanyRok !== "" && (rok === "Brak danych" || Number(rok) < Number(wpisanyRok))) {
                        return;
                        }
                    let kafelek = document.createElement("div");
                    kafelek.className = "ksiazka-karta";
                    
                    kafelek.innerHTML = `
                        <h3>${ksiazka.tytul}</h3>
                        <p>Autor: <b>${ksiazka.autor}</b></p>
                        <p>Rodzaj: ${rodzaj} | Rok: ${rok}</p>
                        <p>ID: ${ksiazka.id}</p>
                        <input type="button" value="Szczegóły" onclick="PokazSzczegoly(${ksiazka.id})" class="btn btn-red">
                    `;
                    
                    pojemnik.appendChild(kafelek);
                });
    }
    catch (error) {
        pojemnik.innerHTML = "Wystąpił błąd przy połączeniu z API";
        console.error(error);
    }
}

function FiltrujKatalog() {
    PobierzKatalog();
}

async function PokazSzczegoly(idKsiazki) {
    let pojemnikSzczegolow = document.getElementById("szczegoly-pozycji");
    pojemnikSzczegolow.innerHTML = "Ładowanie szczegółów...";

    try {
        let response = await fetch("/api/ksiazki/" + idKsiazki);
        let ksiazka = await response.json();

        let rok = ksiazka.rok;
        let rodzaj = ksiazka.rodzaj;

        if (!rok) {
            rok = "Brak danych";
        }
        if (!rodzaj) {
            rodzaj = "Brak danych";
        }

        let przyciskiAdmina = "";
        let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");
        if (tekstUzytkownika !== null) {
            let uzytkownik = JSON.parse(tekstUzytkownika);
            if (uzytkownik.rola === "admin") {
                przyciskiAdmina = `
                    <input type="button" value="Edytuj" onclick="ZaladujDoEdycji(${ksiazka.id}, '${ksiazka.tytul}', '${ksiazka.autor}', ${ksiazka.rok}, '${ksiazka.kolor_okladki}')" class="btn btn-red">
                    <input type="button" value="Usuń" onclick="UsunKsiazke(${ksiazka.id})" class="btn btn-red"> 
                    <input type="button" value="Historia" onclick="PokazHistorieKsiazki(${ksiazka.id})" class="btn btn-red">
                `;
            }
        }
        let statusPozycji = mojeWypozyczenia[ksiazka.id];
        let atrybutDisabled = statusPozycji ? "disabled" : "";
        let infoStatus = statusPozycji
            ? `<p class="info-status">Ta pozycja jest już na Twoim koncie (${statusPozycji}).</p>`
            : "";
        pojemnikSzczegolow.innerHTML = `
                <div class="ksiazka-karta">
                <div class="okladka-ksiazki" style="background: linear-gradient(135deg, ${ksiazka.kolor_okladki || '#8b131b'}, #4a070b);">
                    <img src="Logo.png" alt="Logo" class="okladka-logo">
                    <div class="okladka-tytul">${ksiazka.tytul}</div>
                    <div class="okladka-autor">${ksiazka.autor}</div>
                </div>
                <h3>${ksiazka.tytul}</h3>
                <p>Autor: <b>${ksiazka.autor}</b></p>
                <p>Rodzaj: ${rodzaj} | Rok: ${rok}</p>
                <p>ID: ${ksiazka.id}</p>
                ${infoStatus}
                <input type="button" value="Wypożycz" onclick="WypozyczLubZarezerwuj(${ksiazka.id}, 'wypożyczono')" class="btn btn-red" ${atrybutDisabled}>
                <input type="button" value="Zarezerwuj" onclick="WypozyczLubZarezerwuj(${ksiazka.id}, 'zarezerwowano')" class="btn btn-red" ${atrybutDisabled}>
                ${przyciskiAdmina}
                <div id="historia-pozycji"></div>
            </div>
        `;
    }
    catch (error) {
        pojemnikSzczegolow.innerHTML = "Wystąpił błąd przy pobieraniu szczegółów";
        console.log(error);
    }
}

async function WypozyczLubZarezerwuj(idKsiazki,akcja) {
    let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");

    if (tekstUzytkownika === null) {
        alert("Musisz się zalogować, aby wypożyczyć lub zarezerwować pozycję!");
        return;
    }

    let uzytkownik = JSON.parse(tekstUzytkownika);

    let response = await fetch("/api/wypozyczenia", {
        method: "POST",
        headers: {
            "Content-Type": "application/json"
        },
        body: JSON.stringify({
            ksiazka_id: idKsiazki,
            uzytkownik_id: uzytkownik.id,
            typ: akcja
        })
    });

    if (!response.ok) {
        let blad = await response.json().catch(() => ({}));
        alert(blad.detail || "Nie udało się wykonać operacji.");
        return;
    }
    
    await SprawdzSesje();
    await PokazSzczegoly(idKsiazki);
}

async function DodajLubEdytujKsiazke(event) {
    event.preventDefault();

    let idEdycji = document.getElementById("edytuj-id").value;
    let tytul = document.getElementById("tytul-ksiazki").value;
    let autor = document.getElementById("autor-ksiazki").value;
    let rok = document.getElementById("rok-ksiazki").value;
    let rodzaj = document.getElementById("rodzaj-ksiazki").value;
    let kolor = document.getElementById("kolor-ksiazki").value;
    let komunikat = document.getElementById("komunikat-admin");

    let metoda = "POST";
    let adres = "/api/ksiazki";

    if (idEdycji !== "") {
        metoda = "PUT";
        adres = "/api/ksiazki/" + idEdycji;
    }

    try {
        let response = await fetch(adres, {
            method: metoda,
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({ tytul: tytul, autor: autor, rok: Number(rok), rodzaj: rodzaj, kolor_okladki: kolor})
        });

        if (response.ok) {

            komunikat.style.color = "green";
            komunikat.innerText = "Zapisano pozycję w bazie!";
            
            let zapamietaneId = idEdycji; //zapamiętanie ID przed wyczyszczeniem formularza

            document.getElementById("formularz-ksiazki").reset();
            document.getElementById("edytuj-id").value = "";
            document.getElementById("btn-zapisz-ksiazke").innerText = "Dodaj pozycję";

            await PobierzKatalog();

            if (zapamietaneId !== "") {
                await PokazSzczegoly(zapamietaneId); 
                await SprawdzSesje(); 
            }
        } else {
            komunikat.style.color = "red";
            komunikat.innerText = "Błąd zapisu danych.";
        }
    }
    catch (error) {
        komunikat.style.color = "red";
        komunikat.innerText = "Brak połączenia z API.";
        console.error(error);
    }
}

function ZaladujDoEdycji(id, tytul, autor, rok, kolor) {
    document.getElementById("edytuj-id").value = id;
    document.getElementById("tytul-ksiazki").value = tytul;
    document.getElementById("autor-ksiazki").value = autor;
    document.getElementById("rok-ksiazki").value = rok;
    if (kolor && kolor !== "undefined") {
        document.getElementById("kolor-ksiazki").value = kolor;
    }
    document.getElementById("btn-zapisz-ksiazke").innerText = "Zapisz zmiany (ID: " + id + ")";
}

async function UsunKsiazke(idKsiazki) {
    try {
        let response = await fetch("/api/ksiazki/" + idKsiazki, {
            method: "DELETE"
        });

        if (response.ok) {
            document.getElementById("szczegoly-pozycji").innerHTML = "<p>Usunięto pozycję z bazy.</p>";
            await PobierzKatalog();
            await SprawdzSesje();
        }
    }
    catch (error) {
        console.error(error);
    }
}

async function PokazHistorieKsiazki(idKsiazki) {
    let pojemnik = document.getElementById("historia-pozycji");
    if (!pojemnik) return;

    pojemnik.innerHTML = "<p>Ładowanie historii...</p>";

    try {
        let response = await fetch(`/api/ksiazki/${idKsiazki}/history`);
        if (!response.ok) {
            pojemnik.innerHTML = "<p>Nie udało się pobrać historii zmian.</p>";
            return;
        }

        let wpisy = await response.json();
        if (wpisy.length === 0) {
            pojemnik.innerHTML = "<p>Brak zapisanych zmian dla tej pozycji.</p>";
            return;
        }

        let html = "<h4>Historia zmian</h4><ul>";
        wpisy.forEach(w => {
            html += `<li><b>${w.akcja}</b> - ${w.wykonawca} (${w.data_zmiany}): ${w.szczegoly || ""}</li>`;
        });
        html += "</ul>";
        pojemnik.innerHTML = html;
    } catch (error) {
        pojemnik.innerHTML = "<p>Błąd połączenia przy pobieraniu historii.</p>";
        console.error(error);
    }
}

SprawdzSesje();
if (document.getElementById("katalog")) {
    PobierzKatalog();
}