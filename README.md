# Szept

Komunikator internetowy (FastAPI + SQLite + WebSocket). Wersja developerska 0.2.0.

## Co działa

- Konta: rejestracja, logowanie, wylogowanie, sesje (cookie HttpOnly, hash tokenu w bazie).
- Profile publiczne, kontakty (jednostronne), wyszukiwanie użytkowników.
- Kanał testowy `general` (REST + WebSocket) — niezależny od rozmów prywatnych.
- **Prywatne rozmowy 1:1** (REST + WebSocket na żywo), historia z paginacją, lista rozmów,
  wskaźnik pisania.
- Panel/strona administracyjna `/debug` tylko dla `is_admin`.

Nie zrealizowano jeszcze: edycji profilu i zdjęć profilowych, grup, edycji/usuwania wiadomości,
odpowiedzi i reakcji, potwierdzeń odczytu, plików (do 30 MB), blokowania użytkowników,
weryfikacji e-mail, powiadomień. Zob. „Dalszy rozwój”.

## Uruchomienie (Linux/Fedora)

```bash
cd Szept
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt          # testy: backend/requirements-dev.txt
cp backend/.env.example backend/.env
python backend/scripts/migrate.py                # kopia zapasowa bazy + alembic upgrade head
uvicorn app.main:app --app-dir backend --reload
```

Otwórz http://127.0.0.1:8000 · strony testowe: `/test-chat` (logowanie i `general`),
`/test-contacts` (znajomi), `/test-private` (rozmowy prywatne) · API: `/docs`.

Ścieżki (baza SQLite, `.env`) są liczone od katalogu głównego projektu, więc serwer i Alembic
można uruchamiać z dowolnego katalogu. Alembic działa też bezpośrednio z katalogu głównego
(`alembic upgrade head`), ale zalecany jest `backend/scripts/migrate.py`, który najpierw robi
spójną kopię bazy do `backups/`.

## Migracje

Łańcuch: `6b1f9d30c81e → 007aa51e6415 → 0e75ee96d8f1 → e46634aef059 → 703476262964 →
a547d0299b4b → c3a91f7d2b54`.

`c3a91f7d2b54` (nowa) wymusza integralność rozmów:
- `conversations`: `CHECK (user1_id < user2_id)` — jedna rozmowa na parę, bez rozmów z samym sobą;
- `messages`: constraint rozdzielający wiadomości publiczne (`conversation_id IS NULL`, kanał
  ≠ `private`) od prywatnych (`conversation_id` ustawione, `channel = 'private'`);
- indeks `(conversation_id, id)`.

Istniejące dane są normalizowane bez utraty wiadomości (odwrócone pary są zamieniane, zduplikowane
rozmowy łączone). Rozmowa użytkownika z samym sobą przerywa migrację z komunikatem — napraw rekord
ręcznie po wykonaniu kopii. Downgrade jest dostępny. **Przed migracją wykonaj kopię bazy**
(skrypt `migrate.py` robi to automatycznie).

## Prywatne rozmowy — zasady

- Jedna rozmowa na parę, tworzona dopiero przy pierwszej wiadomości (brak pustych rozmów).
- Dostęp do historii i listy mają tylko uczestnicy; dla innych rozmowa „nie istnieje” (404).
- Nadawca zawsze wynika z sesji — nie można go podać w żądaniu.
- Kontakty są jednostronne. Wysyłać można, gdy: (a) masz odbiorcę w kontaktach, albo (b) rozmowa
  już istnieje i to druga strona ma Ciebie w kontaktach (możesz odpowiedzieć na wiadomość osoby,
  która Cię dodała). Gdy usuniesz kontakt, nie możesz już pisać do tej osoby, a ona do Ciebie
  też nie (nie ma Cię w kontaktach „od Ciebie”). **Historia zostaje czytelna dla obu stron.**

### REST

| Metoda i ścieżka | Opis |
|---|---|
| `GET /api/conversations` | lista rozmów (ostatnia wiadomość, `can_send`) |
| `GET /api/conversations/with/{user_id}` | `conversation_id` (lub `null`) i `can_send`; niczego nie tworzy |
| `POST /api/conversations/with/{user_id}/messages` | wysłanie; pierwsza wiadomość tworzy rozmowę |
| `GET /api/conversations/{id}/messages?limit=&before_id=` | historia (limit 1–100) |

### WebSocket `/ws/conversations`

Jedno połączenie na kartę, dostarcza wiadomości ze wszystkich rozmów użytkownika. Ramki JSON:

- klient → serwer: `{"type":"send","to_user_id":5,"content":"…","client_id":"x"}`,
  `{"type":"typing","to_user_id":5}`, `{"type":"ping"}`;
- serwer → klient: `message`, `ack`, `typing`, `pong`, `error` (`code`, `detail`).

Zabezpieczenia: sesja z cookie, kontrola `Origin`, ponowna weryfikacja sesji przy każdej ramce,
zamykanie gniazd przy wylogowaniu i wygaśnięciu sesji, limit ramki 16 KB, limit 30 ramek / 10 s,
niepoprawne ramki nie zrywają połączenia. Protokół jest niezależny od przeglądarki (klient TUI
w Rust może użyć tego samego cookie lub w przyszłości tokenu).

## Bezpieczeństwo — zmiany w tej wersji

- `PRAGMA foreign_keys=ON` (wcześniej `ON DELETE CASCADE` nie działał w SQLite).
- Usunięto `print` z treścią wiadomości; komenda czyszczenia `general` wymaga `is_admin`
  (`/clear`, alias `/clean-test1user123`), a nie konkretnego nicku.
- `/static` serwuje tylko `css/` i `js/`; strony HTML idą jawnymi trasami (admin: `/debug`).
- Limity prób logowania (8/min na IP+login) i rejestracji (5/10 min na IP); wyrównany czas
  odpowiedzi dla nieistniejącego konta; czyszczenie wygasłych sesji.
- Kontrola `Origin` dla POST/PUT/PATCH/DELETE i WebSocketów (`ALLOWED_ORIGINS` w `.env`).
- Wyszukiwanie: min. 3 znaki po stronie serwera, znaki `%` i `_` traktowane dosłownie, tylko
  aktywni użytkownicy.
- Daty zwracane jako UTC ze strefą; `/docs` wyłączone przy `APP_ENV=production`.

## Testy

```bash
pip install -r backend/requirements-dev.txt
python -m pytest backend
```

Testy działają na tymczasowej bazie utworzonej od zera migracjami (nigdy na prawdziwych danych)
i obejmują migracje (w tym normalizację duplikatów), integralność bazy, uwierzytelnianie,
limity, kontrolę Origin, uprawnienia, rozmowy prywatne (REST i WebSocket), wyścig przy
równoczesnych pierwszych wiadomościach oraz regresje kanału `general`.

## Wdrożenie publiczne (przed użyciem poza LAN)

`APP_ENV=production` (cookie `Secure`), HTTPS/WSS na reverse proxy, własny `ALLOWED_ORIGINS`,
serwer produkcyjny zamiast `--reload`, PostgreSQL (limiter prób jest w pamięci procesu — przy
wielu procesach potrzebny współdzielony magazyn), kopie zapasowe.

## Dalszy rozwój

Edycja profilu i awatary (upload + serwowanie z `storage/avatars` z kontrolą dostępu), blokowanie,
edycja/usuwanie/odpowiedzi/reakcje, potwierdzenia dostarczenia i odczytu, grupy, pliki do 30 MB,
powiadomienia, wydzielenie `shared/api-spec` pod klientów TUI/GUI. Architektura E2E: treść
wiadomości przechodzi przez jedną funkcję serializacji (`services/conversations.py`), a rozmowa
ma stałą parę uczestników — dodanie szyfrogramu i metadanych kluczy nie wymaga zmiany API rozmów.
