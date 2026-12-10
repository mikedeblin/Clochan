# Clochan

[Русский](README.md) | English

## What it is

```
       .##.
      .####.
     ########               ▄▀▒░  ▀█                █▀▀                  
    ##########            ▄█   ▒█ ▒█                █▒                   
   ############          █▓▌  ▄▀  ▓█     ▄█     ▄█  █▓ ▄░     ▄▄▄▄ ▀█ ▄█ 
  ##############         ██       █░   ▄▀ ▓█  ▄▀ ▀  ██▀ ▒░  ▄▀ █▒  ▒█▀ █▒
  ##############         █░    ▄   ▒  ░▒  ██ █▒     ░█  ░▒ █▒  ▒░  ▓█  ▒░
  ###        ###          ▀▄  ▄▓▌ ▒░  ▀░   ▀ ▀░  ▄█ ▒░  ▒▀ ▀░ ▄█▀  ██  ░▀
  ###        ###            ▀▀▀▀   ▀▀   ▀▀▀    ▀▀▀█ ▀▀▀ ▀▀   ▀ ▀▀  ▀▀▀ ▀▀
  ###        ###
 ################
```


`clochan` is a console dashboard and launcher for the local **Basalt** inference engine
(`http://127.0.0.1:8080`). It folds everything the web UI spreads across tabs — overview
(decode/prefill, context, cache), experts, hardware (load, power, PCIe), requests, history
and totals — into one screen with btop-like area charts. It can launch and stop basalt,
switch between 8 themes, and track token usage while it runs. Read-only against `/metrics`
and `/health`; it never writes to the engine.

![Dashboard](clochan.png)

## How to run

```
python -m venv .venv && .venv/bin/pip install textual
.venv/bin/python clochan.py            # monitor an already-running basalt
.venv/bin/python clochan.py --launch   # start basalt then monitor
.venv/bin/python clochan.py --url http://host:port   # point at another engine address
```

On the first run a wizard asks for the basalt binary and config paths and saves them to
`~/.config/clochan/config.json`; later runs read the paths from that file.

Keys: `q` quit, `t` theme, `l` launch basalt, `k` stop basalt, `u` Usage. On exit clochan
finds the basalt (its own, or one running on its port) and offers to leave it running or stop
it; the dialog navigates with left/right arrows, Enter to choose.

While clochan is open it tracks usage: `u` opens the Usage panel (today / current session /
by day) with prompt/output/cache tokens, time, and average read & generation speeds. Deltas
are stored in SQLite at `~/.config/clochan/usage.db` and survive restarts.

## License

MIT

Copyright (c) 2026 Mike Deblin

## Disclaimer

This software is provided "as is", without warranty of any kind, express or implied,
including but not limited to the warranties of merchantability and fitness for a
particular purpose. The authors and copyright holders disclaim all liability for any
direct, indirect, incidental or consequential damages arising from the use or
inability to use this software.

*Generated with Arch (Hermes) qwen4-35b-a3b-ud-q4_k_xl*
