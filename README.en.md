# clochan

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

```
╭─ OVERVIEW ────────────────────╮  ╭─ EXPERTS ────────────────╮
│ DECODE 47.1  PREFILL 1909     │  │ ■ VRAM 43.3%  ■ peer 24.5%│
│ state idle   slots 1/1        │  │ ■ CPU  32.2%  ■ SSD  0.0%│
╰───────────────────────────────╯  ╰───────────────────────────╯
╭─ MEMORY ──────────────────────╮  ╭─ EXPERT MAP ──────────────╮
│ RTX 5060 Ti ████░░░░ 94%      │  │ ■■■■■□□■■■■■■□□□■■■□□    │
│ SYSTEM RAM  ███░░░░░░ 62%     │  │ □□■■■■■■■■□□■■■■■■□□     │
╰───────────────────────────────╯  ╰───────────────────────────╯
╭─ SLOT ────────────────────────╮  ╭─ GRAPHS ──────────────────╮
│ CURRENT 47.1 tok/s  ttft 2.4s │  │ decode  ▁▂▃▅▇▅▃▂▁▂▃▅▇    │
│ draft 73% accepted  win 2.4   │  │ gpu util ▁▁▂▃▃▇▅▃▂▁▁     │
╰───────────────────────────────╯  ╰───────────────────────────╯
```

## How to run

```
python -m venv .venv && .venv/bin/pip install textual
.venv/bin/python clochan.py            # monitor an already-running basalt
.venv/bin/python clochan.py --launch   # start basalt then monitor
```

On the first run a wizard asks for the basalt binary and config paths and saves them to
`~/.config/clochan/config.json`; later runs read the paths from that file.

Keys: `q` quit, `t` theme, `l` launch basalt, `k` stop basalt. On exit clochan finds the
basalt (its own, or one running on its port) and offers to leave it running or stop it; the
dialog navigates with left/right arrows, Enter to choose.

## License

MIT

*Generated with Arch (Hermes) qwen4-35b-a3b-ud-q4_k_xl*
