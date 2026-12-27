# RPM recipe for Linux Command Center (Fedora, Fedora Atomic, Bazzite).
# Built by COPR from this repository (.copr/Makefile), or by hand:
#   make -f .copr/Makefile srpm outdir=/tmp/out && rpmbuild --rebuild /tmp/out/*.src.rpm
# It installs the app, its launcher and its software-centre entry. It does NOT install the Polkit
# policy for destructive operations (data/*.policy): that waits for the owner's decision, and
# no destructive operation exists.

# Dependencies are listed by hand below, by Fedora package name.
%{?python_disable_dependency_generator}

Name:           linux-command-center
Version:        0.1.0
Release:        1%{?dist}
Summary:        A graphical, safety-first Linux system command center
License:        GPL-3.0-only
URL:            https://github.com/jonkellyrice-cmyk/Linux-cmnd-cntr
Source0:        Linux-cmnd-cntr-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  python3-devel
BuildRequires:  python3-pip
BuildRequires:  python3-setuptools
BuildRequires:  python3-wheel
BuildRequires:  desktop-file-utils
BuildRequires:  libappstream-glib

Requires:       python3 >= 3.11
Requires:       python3-pyside6
Requires:       python3-psutil
Requires:       python3-jeepney
# Programs and services the app reads from (each operation says so if one is missing).
Requires:       util-linux
Requires:       iproute
Requires:       systemd
Requires:       polkit
Recommends:     flatpak
Recommends:     SDL3

%description
A point-and-click command center for Linux. Each task is a named button with
a plain-English explanation and a safety label from read-only to high.
Changes are previewed, confirmed and authorised by Polkit; nothing
destructive is enabled. Includes a one-button self-test.

%prep
%autosetup -n Linux-cmnd-cntr-%{version}

%build
%{python3} -m pip wheel --no-deps --no-build-isolation --no-index --wheel-dir dist .

%install
%{python3} -m pip install --no-deps --no-build-isolation --no-index --no-compile \
    --root %{buildroot} --prefix %{_prefix} dist/*.whl
# As Fedora's %%pyproject_install does: the files belong to RPM, so pip must not think it can
# uninstall them (no RECORD), and INSTALLER says rpm.
distinfo=%{buildroot}%{python3_sitelib}/linux_command_center-%{version}.dist-info
rm -f "$distinfo/direct_url.json" "$distinfo/RECORD" "$distinfo/REQUESTED"
echo rpm > "$distinfo/INSTALLER"
install -Dpm 0644 data/io.github.jonkellyrice.LinuxCommandCenter.desktop \
    %{buildroot}%{_datadir}/applications/io.github.jonkellyrice.LinuxCommandCenter.desktop
install -Dpm 0644 data/io.github.jonkellyrice.LinuxCommandCenter.metainfo.xml \
    %{buildroot}%{_metainfodir}/io.github.jonkellyrice.LinuxCommandCenter.metainfo.xml

%check
appstream-util validate-relax --nonet %{buildroot}%{_metainfodir}/io.github.jonkellyrice.LinuxCommandCenter.metainfo.xml
desktop-file-validate %{buildroot}%{_datadir}/applications/io.github.jonkellyrice.LinuxCommandCenter.desktop
PYTHONPATH=%{buildroot}%{python3_sitelib} %{python3} -c "import lcc.core.service, lcc.selftest.report"

%files
%license LICENSE
%doc README.md
%{_bindir}/linux-command-center
%{python3_sitelib}/lcc/
%{python3_sitelib}/linux_command_center-%{version}.dist-info/
%{_datadir}/applications/io.github.jonkellyrice.LinuxCommandCenter.desktop
%{_metainfodir}/io.github.jonkellyrice.LinuxCommandCenter.metainfo.xml

%changelog
* Sun Dec 27 2026 Linux Command Center maintainers - 0.1.0-1
- First package: Phases 1 to 7 (read-only tools, maintenance, Advanced Mode, self-test).
