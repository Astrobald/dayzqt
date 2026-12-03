Name:           dayzqt
Version:        0.1.0b1
Release:        1%{?dist}
Summary:        Modern launcher for DayZ with server browser and mod management

License:        GPL-3.0-or-later
URL:            https://github.com/Astrobald/dayzqt
Source0:        %{name}-%{version}.tar.gz

BuildArch:      noarch

BuildRequires:  pyproject-rpm-macros
BuildRequires:  python3-devel
BuildRequires:  python3-setuptools
BuildRequires:  python3-wheel
BuildRequires:  python3-pip

Requires:       python3 >= 3.11
Requires:       python3-requests >= 2.32.0
Requires:       python3-urllib3 = 2.2.3
Requires:       python3-chardet = 5.2.0
Requires:       python3-charset-normalizer = 3.3.2
Requires:       python3-PyQt6 >= 6.5.0
Requires:       python3-qasync >= 0.27.0
Requires:       python3-PyYAML >= 6.0
Requires:       python3-vdf
Requires:       python3-psutil
Requires:       python3-aiohttp >= 3.8.0
Requires:       python3-aiofiles >= 23.0.0
Requires:       python3-maxminddb >= 2.6.0
Requires:       python3-cryptography >= 48.0.0
Requires:       python3-keyring >= 25.0.0
Requires:       python3-watchdog >= 4.0.0

Provides:       dayzqt = %{version}-%{release}

%description
DayZQt - A modern launcher for DayZ with server browser and mod management.
Features include server browsing, mod management, and geolocation services
using MaxMind and RIR databases.

%prep
%autosetup

%build
%pyproject_wheel

%install
%pyproject_install

# Launcher script
mkdir -p %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/dayzqt <<'EOF'
#!/bin/sh
export QT_LOGGING_RULES="qt.qpa.wayland.textinput=false"
exec python3 -m main "$@"
EOF
chmod 755 %{buildroot}%{_bindir}/dayzqt

# Desktop entry
mkdir -p %{buildroot}%{_datadir}/applications
cat > %{buildroot}%{_datadir}/applications/dayzqt.desktop <<'EOF'
[Desktop Entry]
Name=DayZQt
Comment=A modern launcher for DayZ with server browser and mod management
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
%{python3_sitelib}/__pycache__/
%{python3_sitelib}/dayzqt-*.dist-info/
%{_bindir}/dayzqt
%{_datadir}/applications/dayzqt.desktop
%{_datadir}/icons/hicolor/

%changelog
* Tue Dec 01 2026 Astrobald <Astrobald@users.noreply.github.com> - 0.1.0b1-1
- Initial RPM package