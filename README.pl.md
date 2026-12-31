# colab-pool

Bezzależnościowy router **failover dla wielu kont**, silnik **cooldown**, routing właściciela sesji (`sessions.json`) oraz potok headless **Blender Cycles GPU** dla [`google-colab-cli`](https://github.com/googlecolab/colab-cli).

> **Język:** [English (README.md)](README.md) | Polski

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
