# Running the hunt on the Pi (for the owner to approve)

Not installed anywhere. No deploy, timer or script installs it.

Install, on the Pi, from a checkout of this branch:

    sudo mkdir -p /opt/record-hunt && sudo cp -r hunt /opt/record-hunt/ && sudo cp hunt/pi/record-hunt.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now record-hunt

Needs `gcc` and `python3`. Remove it with
`sudo systemctl disable --now record-hunt && sudo rm -r /opt/record-hunt /etc/systemd/system/record-hunt.service /var/lib/private/record-hunt`.

What keeps it out of the live agent's way:

| Limit | Setting |
|---|---|
| Only runs when nothing else wants the processor | `CPUSchedulingPolicy=idle`, `Nice=19`, `CPUWeight=1`, idle disk class |
| At most one core of four | `CPUQuota=100%` |
| 512 MB of memory, killed first if memory runs short | `MemoryMax`, `OOMScoreAdjust=1000` |
| Temperature | starts below 55 °C, stops the round at 65 °C (`MAX_TEMP_C`), checked every 10 s |
| Rounds of 20 minutes, 5 minutes apart | `run.sh`, `RuntimeMaxSec=1500`, `RestartSec=300` |
| No network, no home directories, no secrets | `PrivateNetwork`, `ProtectHome`, `DynamicUser` |

It only searches. Finds land in `/var/lib/private/record-hunt/hunt/candidates/`, attempts in `.../log/attempts.tsv`.
It cannot submit anything. Before a find is called a record, someone must compare it with the live table again.

Tested: the three programs were cross-compiled for ARM64 and run under emulation; `run.sh` was run on the build
machine. Not tested: a real Pi, the unit under systemd, real speed or heat.
