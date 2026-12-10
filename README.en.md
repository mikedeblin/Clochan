# Clochan

[Русский](README.md) | English

## What it is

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


`clochan` is a console dashboard and launcher for the local **Basalt** inference engine
(`http://127.0.0.1:8080`). It replaces the multi-tab web UI with a single screen: engine
metrics, memory, expert map, and launching basalt with one command. It is read-only against
`/metrics` — it never writes to the engine.

![Dashboard](clochan.png)

## How to run

```
python -m venv .venv && .venv/bin/pip install textual
.venv/bin/python clochan.py            # monitor an already-running basalt
.venv/bin/python clochan.py --launch   # start basalt then monitor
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

*Generated with Arch (Hermes) qwen4-35b-a3b-ud-q4_k_xl*
