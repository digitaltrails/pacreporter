<!-- 
SPDX-FileCopyrightText: 2026 Contributors to vdu_controls <https://github.com/digitaltrails/pacreporter>
SPDX-License-Identifier: GPL-2.0-or-later
-->

# pacreporter - pacman and AUR update reporter

Pacman and AUR update summary: generates a timestamped HTML report
for reviewing the ___what and why___ of pending official and AUR updates. The report
includes per-package descriptions, change notes, upstream links, and release-notes 
search-links. Designed to run at login with an on-completion desktop-notification 
that opens the report when clicked.

### Screenshot and sample report

![Custom](docs/Screenshot.png?v=1)

1. Warning badges for reboot-required, low disk-space and more.
2. Arch news headlines with links to the full Arch News item.
3. Package-name link to the package's upstream URL.
4. Package new version-number link to search for upstream release-notes.
5. Package upstream version change indicator.
6. Report packages held back by `IgnorePkg` options in `/etc/pacman.conf`.

View a complete [sample report](https://digitaltrails.github.io/pacreporter/pacreporter_sample.html).

## Objectives

For Pacman and AUR updates, provide the means to get indepth
information on what's being changed and why.
- **Describe what**: provide a way to get the upstream info about a package.
- **Describe why**: provide a way to search out the reasons for an
  upstream version bump or package-level version bump.
- **Note issues**: note update related issues, such as what's currently being 
  ignored for updates, or whether a reboot will be required.
- **Promote awareness**: provide the desired information automatically
  at login, as well as on demand at any time.

Developed and tested in the EndeavourOS environment. It should function
on any Arch-based distribution with `pacman`, `pacman-contrib`, and an AUR
helper (`paru` or `yay`).

## Features

- **Pacman-updates report** via `checkupdates` (safe temporary database) and
  `pacman -Qu` (captures packages held back by `IgnorePkg`, listed in a
  separate dimmed section).
- **AUR-updates report** via `paru -Qua` (falls back to `yay -Qua`).
- **Per-package details**: what it is, why it has been updated.
  - **Package description** from `pacman -Si` / AUR RPC, latest Arch packaging or 
    AUR commit message as a change note (best-effort, network failures 
    degrade to `—`). 
  - **Upstream homepage-link** on the package-name (with description as tooltip). 
  - **Search-engine link** on the new package-version to seek upstream
    version release notes.
- **Arch News** from `https://archlinux.org/feeds/news/` — items from the
  last 14 days, shown in an amber box at the top of the report.
- **Banner warnings** badges for:
  - Pending `.pacnew`/`.pacsave` files.
  - Pending kernel updates (reboot required),
  - OS low disk space (/ and /var).
  - Ignored packages.
  - Pacman cache size.
  - Orphaned packages.
- **Timestamped reports** in `~/.cache/`, or optionally elsewhere, pruned 
  to the last 10. A stable `pacreporter.html` symlink always points 
  at the latest.
- **Desktop notification** with update counts, an ignored count if
  applicable, and a click action that opens the report. Notification
  timeout is 5 minutes.
- **Self-installing autostart** for KDE (`--install-autostart`).

## Usage

```
usage: pacreporter.py [-h] [--install-autostart] [--remove-autostart] [--install-desktop] [--remove-desktop] [--create-config] [--no-notifications] [--browse] [--report-dir DIR] [--search ENGINE]

Pacman+AUR update summary: HTML report + desktop notification

options:
  -h, --help           show this help message and exit
  --install-autostart  Write a XDG autostart/login entry for this script and exit.
  --remove-autostart   Remove the autostart entry and exit.
  --install-desktop    Write an XDG application entry so pacreporter appears in the menu, then exit.
  --remove-desktop     Remove the application entry and exit.
  --create-config      Write the current configuration to config.toml and exit.
  --no-notifications   Do not issue any desktop notifications.
  --browse             Open the report in the default web browser (optionally combine with --no-notifications).
  --report-dir DIR     Directory to write reports into (default: ~/.cache) (value persists for subsequent runs).
  --search ENGINE      Search engine for release-notes links (brave, duckduckgo, google; default: google) (value persists for subsequent runs).
Default (report in ~/.cache):

```bash
# Report with desktop notification - suitable for background job 
pacreporter
# Report only
pacreporter --no-notifications
# Install as desktop KDE/Plasma background login script (with notification): 
pacreporter --install-autostart
# Help on other options:
pacreporter --help
```

Override the report location for a jailed browser:
```bash
# Report with desktop notification, --report-dir value persists for future runs
pacreporter --report-dir ~/Downloads/web
```

The .desktop autostart file is placed in `~/.config/autostart/` and follow the XDG 
Autostart specification.  It likely works across GNOME, XFCE, Cinnamon, and LXQt—not,
(but has on been tested using KDE Plasma).

### Persistent configuration

Settings passed via `--report-dir` and `--search` are remembered in
`~/.config/pacreporter/config.toml` and used as defaults on subsequent
runs. 

```toml
# ~/.config/pacreporter/config.toml
report_dir = "/home/michael/Downloads/web"
search = "duckduckgo"
```

A complete customizable config file, including news feed options, can be created by `--create-config`:

```bash
# New config file with all the defaults:
python src/pacreporter/pacreporter.py --create-config
# New config file overriding the default search and report-dir options:
python src/pacreporter/pacreporter.py --search duckduckgo --report-dir=/home/michael/Downloads/web --create-config
```

### Info/warning badges

The heading of the report may feature the following informational/warning badges
to assist with deciding whether a system is a good state for an update.

- **reboot**: Proposed updates or previously applied updates require a reboot.
- **pacnew**: There are .pacnew files that need attending to (run `pacdiff`).
- **orphan**: There are orphaned packages.
- **disk**: OS disk space seems quite full.
- **cache**: A large amount of pacman cache is in use.
- **ignored**: Some packages are set to be ignored for updates.

### News feeds

The report will retrieve recent headline-items from update related news-feeds. 
The Arch news-feed is "universal" and is always consulted. On EndeavourOS, the 
forum's "Important notifications" and "Announcements" feeds are also consulted. 

![Custom](docs/Screenshot_feeds.png?v=1)

You can add feeds, or modify/remove the built-ins, with a `[[news_feeds]]` 
array in `~/.config/pacreporter/config.toml`.  You can use the `--create-config` 
command line option to pre-populate the config file with editable feed options.

A config entry whose `key` matches a built-in feed **replaces** that
feed entirely — including its `platforms` setting. For example:

```toml
[[news_feeds]]
key = "arch"
os_id = "arch"
title = "Arch"
feed_url = "https://archlinux.org/feeds/news/"
site_link = "https://archlinux.org/news/"
max_items = 10
max_days = 21
universal = true

[[news_feeds]]
key = "endeavouros-important-notifications"
os_id = "endeavouros"
feed_url = "https://forum.endeavouros.com/c/important-notifications/125.rss"
site_link = "https://forum.endeavouros.com/c/important-notifications/125"
title = "EndeavourOS - Important Notifications"
max_items = 5
max_days = 50
universal = false
```

A feed can be disabled by specifying an empty `feed_url` or by setting
is os_id so it no longer matches.  A feed marked as `universal` is always
consulted no matter what os_id is defined.

## Requirements

Arch / EndeavourOS packages:

```bash
sudo pacman -S python-notify2 python-gobject pacman-contrib
```

## Installation

The `pacreporter` script is contained in only one source file. 
After installing the requirements, [download the pacreporter.py script](src/pacreporter/pacreporter.py), 
copy the script to somewhere appropriate and make it executable. 

```
cp pacreporter.py ~/.local/bin/pacreporter
chmod u+x ~/.local/bin/pacreporter

# Using the defaults:
~/.local/bin/pacreporter

# Brief help
~/.local/bin/pacreporter --help

# Customise
~/.local/bin/pacreporter --report-dir ~/my_browser_jail --search duckduckgo --create-config

# Install as desktop application in the application menu
~/.local/bin/pacreporter --install-desktop

# Setup as a Plasma/XDE job to run at login
~/.local/bin/pacreporter --install-autostart
```

The source also includes `PKGBUILD` and `pyproject.toml` files for those
who wish to perform a more formal installation.  The PKGBUILD installs 
`pacreporter` in the desktop Utilities menu, it can then also be run
from the application-launcher.

## Acknowledgements

Mostly vibe-coded using DeepSeek, but with all code vetted and amended
by the human in the loop.
