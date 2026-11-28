async function SprawdzUprawnieniaAdmina() {
    let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");
    let brakDostepu = document.getElementById("brak-dostepu");
    let panelHistorii = document.getElementById("panel-historii");
    let powitanie = document.getElementById("powitanie-uzytkownika");
    let btnWyloguj = document.getElementById("btn-wyloguj");

    if (tekstUzytkownika === null) {
        brakDostepu.style.display = "block";
        return;
    }

    let uzytkownik = JSON.parse(tekstUzytkownika);
    let czyAdmin = false;

    try {
        let res = await fetch("/api/uzytkownicy");
        if (res.ok) {
            let uzytkownicy = await res.json();
            czyAdmin = uzytkownicy.some(
                u => u.id === uzytkownik.id && u.login === uzytkownik.login && u.rola === "admin"
            );
        }
    } catch (error) {
        console.error("Błąd weryfikacji uprawnień:", error);
    }

    if (!czyAdmin) {
        brakDostepu.style.display = "block";
        return;
    }

    powitanie.innerText = "Zalogowany: " + uzytkownik.login;
    btnWyloguj.style.display = "inline-block";
    panelHistorii.style.display = "block";

    await PobierzHistorie();
}

function Wyloguj() {
    localStorage.removeItem("zalogowanyUzytkownik");
    window.location.href = "index.html";
}

async function PobierzHistorie() {
    let tbody = document.getElementById("historia-tabela-body");
    let licznik = document.getElementById("historia-licznik");

    let ksiazkaId = document.getElementById("filtr-historia-id").value.trim();
    let akcja = document.getElementById("filtr-historia-akcja").value.trim();
    let wykonawca = document.getElementById("filtr-historia-wykonawca").value.trim();
    let dataOd = document.getElementById("filtr-historia-od").value;
    let dataDo = document.getElementById("filtr-historia-do").value;

    let params = new URLSearchParams();
    if (ksiazkaId !== "") params.append("ksiazka_id", ksiazkaId);
    if (akcja !== "") params.append("akcja", akcja);
    if (wykonawca !== "") params.append("wykonawca", wykonawca);
    if (dataOd !== "") params.append("data_od", dataOd);
    if (dataDo !== "") params.append("data_do", dataDo);

    let url = "/api/historia";
    if (params.toString() !== "") {
        url += "?" + params.toString();
    }

    tbody.innerHTML = '<tr><td colspan="6">Ładowanie historii zmian...</td></tr>';
    licznik.innerText = "";

    try {
        let response = await fetch(url);
        if (!response.ok) {
            let blad = await response.json().catch(() => ({}));
            tbody.innerHTML = `<tr><td colspan="6">${blad.detail || "Błąd podczas pobierania historii."}</td></tr>`;
            return;
        }

        let wpisy = await response.json();
        licznik.innerText = "Znaleziono wpisów: " + wpisy.length;

        if (wpisy.length === 0) {
            tbody.innerHTML = '<tr><td colspan="6">Brak wpisów spełniających wybrane filtry.</td></tr>';
            return;
        }

        let html = "";
        wpisy.forEach(w => {
            let ksiazkaTekst = w.ksiazka_id !== null ? w.ksiazka_id : "— (usunięta)";
            let dataTekst = w.data_zmiany
                ? new Date(w.data_zmiany).toLocaleString("pl-PL")
                : "Brak danych";
            let akcjaKlasa = (w.akcja || "").toLowerCase();

            html += `
                <tr>
                    <td>${w.id}</td>
                    <td>${ksiazkaTekst}</td>
                    <td><span class="badge-akcja akcja-${akcjaKlasa}">${w.akcja}</span></td>
                    <td>${w.wykonawca}</td>
                    <td>${w.szczegoly || ""}</td>
                    <td>${dataTekst}</td>
                </tr>
            `;
        });

        tbody.innerHTML = html;
    } catch (error) {
        tbody.innerHTML = '<tr><td colspan="6">Brak połączenia z API.</td></tr>';
        console.error(error);
    }
}

function WyczyscFiltry() {
    document.getElementById("filtr-historia-id").value = "";
    document.getElementById("filtr-historia-akcja").value = "";
    document.getElementById("filtr-historia-wykonawca").value = "";
    document.getElementById("filtr-historia-od").value = "";
    document.getElementById("filtr-historia-do").value = "";
    PobierzHistorie();
}

SprawdzUprawnieniaAdmina();