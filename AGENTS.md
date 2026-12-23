# prometheus-pve-exporter

Prometheus exporter for Proxmox VE (Python package `pve_exporter` in `src/`). This is a
fork of prometheus-pve/prometheus-pve-exporter: keep changes small and upstream-friendly.

## Commands

Setup once: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-test.txt -e .`

- Full check (lint + unit tests): `make check`
- Lint only (what CI enforces): `make lint` = `pylint pve_exporter` and `pyflakes src/pve_exporter`
- Lint one file: `.venv/bin/pylint src/pve_exporter/<file>.py && .venv/bin/pyflakes src/pve_exporter/<file>.py`
- Unit tests: `make test` (stdlib unittest, no network)
- There is no formatter. Match the style of the surrounding code; pylint (`pylintrc.toml`) is the style gate.
- `make hooks` turns on the pre-push hook that runs `make lint`.

`pylint pve_exporter` lints the installed package: the editable install (`-e .`) above makes
that the working tree.

## Generated files

- `requirements.txt` is compiled from `requirements.in` with pip-compile (hashes). Do not
  edit it by hand; change `requirements.in` and recompile.
- Linter versions are pinned in `requirements-test.txt`; CI installs from it.

## Rules

- Never silence a check (nolint, eslint-disable, noqa, type: ignore, `as any`,
  rubocop:disable, `pylint: disable`) to get green. Fix the cause. A suppression needs the
  specific rule name and a reason.
- No new dependencies without a line in `requirements.in`.
- Metric names and labels are a public interface; do not rename them.
