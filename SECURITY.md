# Security

Please report a security problem **privately**: open the repository's **Security** tab and choose
**Report a vulnerability**. Do not open a public issue for it. Fixes go into the latest version only.

## What to expect from HenCall

- It runs as your user, in a `systemd --user` service. It never runs as root.
- It listens only on a unix socket in your runtime directory, readable by you alone. It opens no network port
  and makes no network connection of its own. The one way out is `hencall update`, which you run yourself: it
  calls `git` in the folder you installed from (a fast-forward pull only) and then that folder's `install.sh`.
- `install.sh` uses `sudo` for one thing: installing system packages that are missing, with the command shown
  first. `./install.sh --no-deps` never does that.
