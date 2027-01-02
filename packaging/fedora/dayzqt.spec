Name:           dayzqt
Version:        0.1.1b1
Release:        1%{?dist}
Summary:        Open-source launcher for DayZ with server browser and mod management

License:        GPL-3.0-or-later
URL:            https://github.com/Astrobald/dayzqt
Source0:        %{name}-%{version}.tar.gz

BuildArch:      noarch

BuildRequires:  pyproject-rpm-macros
BuildRequires:  python3-devel
BuildRequires:  python3-setuptools
BuildRequires:  python3-wheel
BuildRequires:  python3-pip

Requires:       python3 >= 3.12
Requires:       python3-requests >= 2.31.0
Requires:       python3-urllib3 >= 2.0.7
Requires:       python3-charset-normalizer >= 3.3.2
Requires:       python3-PyQt6 >= 6.5.0
Requires:       python3-vdf
Requires:       python3-psutil
Requires:       python3-aiohttp >= 3.8.0
Requires:       python3-aiofiles >= 23.0.0
Requires:       python3-maxminddb >= 2.5.0
Requires:       python3-cryptography >= 48.0.0
Requires:       python3-keyring >= 24.0.0

Provides:       dayzqt = %{version}-%{release}

%description
DayZQt - An open-source launcher for DayZ with server browser and mod management.
Features include server browsing, mod management, and geolocation services
using MaxMind and RIR databases.

This package bundles the qasync asyncio-Qt bridge (BSD-2-Clause), which is
not packaged in Fedora repositories.

%prep
%autosetup

%build
%pyproject_wheel

%install
%pyproject_install

# qasync is pure Python but absent from Fedora repositories; vendor it into
# site-packages so the package stays installable. --target also installs the
# dist-info metadata, which rpm's python generator turns into a
# python3.15dist(qasync) provide satisfying the wheel's Requires-Dist.
# Pin matches the qasync>=0.24.0 floor in pyproject.toml.
python3 -m pip install --target=%{buildroot}%{python3_sitelib} \
    --no-deps --no-compile --no-warn-script-location "qasync==0.28.0"

# The setuptools entry points already provide /usr/bin/dayzqt and
# /usr/bin/dayzqt-cli.
# Desktop entry
mkdir -p %{buildroot}%{_datadir}/applications
cat > %{buildroot}%{_datadir}/applications/dayzqt.desktop <<'EOF'
[Desktop Entry]
Name=DayZQt
Comment=An open-source launcher for DayZ with server browser and mod management
Exec=dayzqt
Icon=dayzqt
Terminal=false
Type=Application
Categories=Game;
EOF

# Icons (hicolor theme, same layout as the PKGBUILD installs)
if [ -d gui/resources/icons/hicolor ]; then
    mkdir -p %{buildroot}%{_datadir}/icons
    cp -r gui/resources/icons/hicolor %{buildroot}%{_datadir}/icons/
fi

%files
%license LICENSE
%{python3_sitelib}/core/
%{python3_sitelib}/gui/
%{python3_sitelib}/main.py
%{python3_sitelib}/main_cli.py
%{python3_sitelib}/qasync/
%{python3_sitelib}/qasync-*.dist-info/
%{python3_sitelib}/__pycache__/
%{python3_sitelib}/dayzqt-*.dist-info/
%{_bindir}/dayzqt
%{_bindir}/dayzqt-cli
%{_datadir}/applications/dayzqt.desktop
%{_datadir}/icons/hicolor/

%changelog
* Fri Jan 01 2027 Astrobald <Astrobald@users.noreply.github.com> - 0.1.1b1-1
- New upstream release

* Fri Dec 25 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b18-1
- New upstream release

* Wed Dec 23 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b17-1
- New upstream release

* Sun Dec 20 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b16-1
- New upstream release

* Sat Dec 19 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b15-1
- New upstream release

* Fri Dec 18 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b14-1
- New upstream release

* Thu Dec 17 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b13-1
- New upstream release

* Wed Dec 16 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b12-1
- New upstream release

* Tue Dec 15 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b11-1
- New upstream release

* Mon Dec 14 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b10-1
- New upstream release

* Sat Dec 12 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b9-1
- New upstream release

* Fri Dec 11 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b8-1
- New upstream release

* Wed Dec 09 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b7-1
- New upstream release

* Tue Dec 08 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b6-1
- New upstream release

* Sun Dec 06 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b5-1
- New upstream release

* Sat Dec 05 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b4-1
- New upstream release

* Sat Dec 05 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b3-1
- New upstream release

* Fri Dec 04 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b2-1
- New upstream release

* Tue Dec 01 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b1-1
- Initial RPM package
