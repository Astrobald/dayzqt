# Fedora / RPM packaging

Files:

- `dayzqt.spec` — RPM spec: `Source0` tarball, `BuildRequires`
  (`pyproject-rpm-macros`, `python3-devel`, `python3-setuptools`,
  `python3-wheel`, `python3-pip`), `Requires` (`python3 >= 3.12` plus runtime
  dependencies), `Provides: dayzqt`, and a `%description` noting the bundled
  `qasync` bridge (not packaged in Fedora repos).

## Build

- `make rpm` — Makefile target.
- `rpkg build` — recommended.
- `rpmbuild -ba packaging/fedora/dayzqt.spec` — direct build.
- Use `mock` for a clean build root.

Output: a noarch RPM (`~/rpmbuild/RPMS/noarch/` with direct rpmbuild, or the
current directory with the Makefile). See the root [`../README.md`](../README.md) (RPM section)
for mock setup and troubleshooting.