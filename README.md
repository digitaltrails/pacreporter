
# enos-notify-updates

EndeavourOS login-time update summary: generates a timestamped HTML report
of pending official and AUR updates, with per-package descriptions, change
notes, upstream links, and release-notes search links, plus a desktop
notification that opens the report when clicked.

Mostly vibe-coded using DeepSeek.

## Features

- **Official updates** via `checkupdates` (safe temporary database) and
  `pacman -Qu` (captures packages held back by `IgnorePkg`, listed in a
  separate dimmed section).
- **AUR updates** via `paru -Qua` (falls back to `yay -Qua`).
- **Per-package details**: description from `pacman -Si` / AUR RPC, latest
  Arch packaging or AUR commit message as a change note (best-effort,
  network failures degrade to `—`), upstream homepage link on the package
  name (with description as tooltip), and a Google search link on the new
  version for release notes.
- **Arch News** from `https://archlinux.org/feeds/news/` — items from the
  last 14 days, shown in an amber box at the top of the report.
- **Banners** for pending `.pacnew`/`.pacsave` files and pending kernel
  updates (reboot required).
- **Timestamped reports** in `~/Downloads/web/` if that directory exists,
  otherwise `~/.cache/`, pruned to the last 10. A stable
  `enos_update_report.html` symlink always points at the latest.
- **Desktop notification** with update counts, an ignored count if
  applicable, and a click action that opens the report. Notification
  timeout is 5 minutes.
- **Self-installing autostart** for KDE (`--install-autostart`).


## Sample report

[View a sample report](samples/enos_update_report_sample.html)


## Requirements

Arch / EndeavourOS packages:

```bash
sudo pacman -S python-notify2 python-gobject pacman-contrib