# Reference deployment

`install-reference.sh` is the authoritative deployment inventory for the
LowRider reference machine. It defaults to a dry run and prints every source
and destination. Apply mode requires root, creates a timestamped coherent
backup, installs exact bytes, and records before/after SHA-256 manifests.

```sh
./deploy/install-reference.sh
sudo ./deploy/install-reference.sh --apply
sudo ./deploy/install-reference.sh --apply --restart
```

Do not use `--restart` during a job or while position recovery matters.
Moonraker restart reloads custom components. A separate Klipper restart is
needed after macro/configuration changes and clears homing and physical
references. Re-home and re-establish work/tool zeros before machining.

The installer intentionally excludes private addresses, MCU identifiers,
credentials, personal G-code, and complete machine configuration. The exact
reference Pi snapshot is retained in the private consolidation archive, not in
the public repository.
