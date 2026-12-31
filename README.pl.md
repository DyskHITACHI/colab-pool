# colab-pool

[English](README.md) · **Polski**

Sprawdź, do którego profilu Colab należy sesja. Kolejne polecenia trafiają do właściwego konta, a program zapisuje, kiedy dany profil jest niedostępny.

**Stale rozwijam ten projekt.** [Napisz do mnie na GitHubie](https://github.com/DyskHITACHI/colab-pool/issues/new?template=help.md) po polsku lub angielsku. Podaj wersję, kroki i oczekiwany wynik. Usuń z logów klucze, adresy i dane osobowe. [Luki bezpieczeństwa zgłoś prywatnie](https://github.com/DyskHITACHI/colab-pool/security/advisories/new).

## Jak wykorzystać projekt

Zacznij od `colab-pool list`. Po uruchomieniu zadania sprawdź jego profil przez `colab-pool sessions-map`. To może pomóc zespołowi znaleźć przerwane zadanie przed ponownym uruchomieniem. Korzystaj z uprawnionych kont zgodnie z limitami usługi.

| Problem | Co sprawdzić |
| --- | --- |
| Brak profilu | Sprawdź COLAB_ACCOUNTS_DIR oraz logowanie w źródłowym CLI. |
| Zadanie czeka | Uruchom `colab-pool cooldowns` i sprawdź przyczynę przed ponowieniem. |
| Błędny program CLI | Wskaż w COLAB_BIN pełną ścieżkę do oryginalnego programu Colab. |

## Funkcje

- Izolowane profile w `~/.colab-accounts/<profile>/` (`chmod 0700`, atomowy zapis JSON `0600`).
- Priorytet: profil domyślny → `pro*` → własne → `free*` (sortowanie naturalne).
- Klasyfikacja błędów po oczyszczeniu kodów ANSI (`auth`: 6 h, `quota/limit`: 60 min, `error`: 5 min); błędy składni CLI i brakujące lokalne pliki **nie wywołują** przełączania konta.
- Routing sesji: `exec`, `upload`, `download`, `log`, `stop -s <nazwa>` trafiają zawsze do konta, które utworzyło sesję.
- `blender-colab`: alokuje VM GPU, wysyła `.blend`, renderuje w Cycles CUDA, pobiera PNG i **zawsze zatrzymuje VM** w bloku `finally`.

## Szybki start

```bash
pip install -e .
colab-pool list
colab-pool run run --gpu T4 train.py
blender-colab scene.blend --gpu T4 --frame 1 --samples 64 --out-dir ./renders
```

## Testy

```bash
python3 -m unittest discover -s tests -v
```

## Licencja

[MIT License](LICENSE)
