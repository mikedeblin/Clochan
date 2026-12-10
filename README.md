# Clochan

Русский | [English](README.en.md)

## Что это
```
       .##.
      .####.
     ########
    ##########
   ############
  ##############
  ##############
  ###        ###
  ###        ###
  ###        ###
 ################
```


`clochan` — консольный дашборд и лаунчер для локального inference-движка **Basalt**
(`http://127.0.0.1:8080`). Собирает в один экран всё, что веб-интерфейс раскидал по
вкладкам: обзор (decode/prefill, контекст, кэш), experts, hardware (загрузка, питание,
PCIe), requests, history и totals — с area-графиками в духе btop. Умеет запускать и
останавливать basalt, переключать 8 тем и вести учёт расхода токенов, пока работает.
К `/metrics` и `/health` относится read-only — в движок ничего не пишет.

![Дашбоард](clochan.png)

## Как запустить

```
python -m venv .venv && .venv/bin/pip install textual
.venv/bin/python clochan.py            # мониторить уже запущенный basalt
.venv/bin/python clochan.py --launch   # запустить basalt и мониторить
.venv/bin/python clochan.py --url http://host:port   # другой адрес движка
```

При первом запуске мастер спросит пути до бинарника и конфига basalt и сохранит их в
`~/.config/clochan/config.json`; дальше пути читаются из файла.

Клавиши: `q` — выход, `t` — тема, `l` — запустить basalt, `k` — остановить basalt, `u` — Usage.
При выходе clochan находит basalt (свой или запущенный на его порту) и предлагает оставить
его работать или остановить; в диалоге навигация ←/→, Enter — выбор.

Пока clochan открыт, он ведёт учёт расхода: `u` — панель Usage (сегодня / текущая сессия /
по дням) с токенами prompt/output/кэш, временем и средними скоростями read и генерации.
Дельты пишутся в SQLite `~/.config/clochan/usage.db` и переживают перезапуск.

## Лицензия

MIT

Copyright (c) 2026 Mike Deblin

*Сгенерировано с Arch (Hermes) qwen4-35b-a3b-ud-q4_k_xl*
