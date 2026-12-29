<a href="../README.md"><img src="../docs/logo/logo.svg" width="64" align="right" alt="astro-tools"></a>

# tsplan

Prints the night's plan from the
[Target Scheduler](https://tcpalmer.github.io/nina-scheduler/) plugin for
N.I.N.A., without opening N.I.N.A.'s Plan Preview tab. It asks the plugin's
HTTP API for the preview and prints it as a table.

## Install

Python 3 only. No packages.

## Setup on the N.I.N.A. PC

Needs Target Scheduler 5.9.0.0 or later.

1. In Target Scheduler, open Profile Preferences and tick Enable API. The
   default port is 8188.
2. Allow inbound TCP on that port from the PC you run `tsplan` on. The API has
   no password, so keep it to a private network.

N.I.N.A. must be running when you ask.

## Use

```
python tsplan.py --host rig-pc
python tsplan.py --host rig-pc --start 2026-11-26T13:00
python tsplan.py --host rig-pc --profile "Default"
python tsplan.py --host rig-pc --json > D:\Astro\plan.json
```

| option | meaning |
|---|---|
| `--host` | PC that runs N.I.N.A. Default `localhost`. |
| `--port` | API port. Default 8188. |
| `--profile` | N.I.N.A. profile name or id. Default: the active profile. |
| `--start` | Plan from this local time on the N.I.N.A. PC. Default: 13:00 today. |
| `--json` | Print the API's JSON instead of the table. |
| `--timeout` | Seconds to wait for an answer. Default 60. |

## Output

```
2026-11-25
start  end    hours  target           exposures
13:00  18:33   5.56  (wait)
18:33  18:43   0.17  Veil Panel 4     O 1x600s
18:53  19:45   0.87  Veil Panel 4     O 4x600s, R 4x60s, G 4x60s, B 4x60s
21:58  22:58   1.00  Sh2 240 Panel 2  H 6x600s
22:58  06:47   7.82  NGC 2264         R 23x60s, G 23x60s, B 23x60s, H 40x600s

target           hours  exposures
Veil Panel 4      1.03  O 5x600s, R 4x60s, G 4x60s, B 4x60s
Sh2 240 Panel 2   1.00  H 6x600s
NGC 2264          7.82  R 23x60s, G 23x60s, B 23x60s, H 40x600s
```

- The first table has one line per block, in time order. A target can appear
  more than once.
- The second table is the total per target. Its hours are exposure time only.
- Times are local time on the N.I.N.A. PC.

## Limits

- The preview is the plugin's own estimate. It assumes slews, autofocus,
  meridian flips and filter changes take no time, and that every sub is kept.
  A real night gets fewer subs.
- The API does not return scores or the reason a target was left out. Those are
  in the Target Scheduler log.

## Tests

```
python -m pytest -q tsplan
```
