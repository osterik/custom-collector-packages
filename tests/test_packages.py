from __future__ import print_function

import importlib.util
import os
import subprocess
import sys
import types

import pytest


# ----------------------------------------------------------------------
# Load collector directly from collectors/packages.py.
#
# This does not require collectors/ to be a Python package.
# ----------------------------------------------------------------------

PROJECT_DIR = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)
    )
)

PACKAGES_PATH = os.path.join(
    PROJECT_DIR,
    "packages.py"
)


@pytest.fixture
def packages_module():
    """
    Load a fresh instance of packages.py for every test.

    This prevents monkeypatches and module-level constants from leaking
    between tests.
    """

    module_name = "custom_exporter_packages_test"

    spec = importlib.util.spec_from_file_location(
        module_name,
        PACKAGES_PATH
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


# ======================================================================
# Package manager detection
# ======================================================================

def test_detect_package_manager_prefers_apt(packages_module, monkeypatch):
    available = {
        "apt-get": "/usr/bin/apt-get",
        "dnf": "/usr/bin/dnf",
        "yum": "/usr/bin/yum",
    }

    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: available.get(command)
    )

    assert packages_module.detect_package_manager() == "apt"


def test_detect_package_manager_prefers_dnf_over_yum(
    packages_module,
    monkeypatch
):
    available = {
        "apt-get": None,
        "dnf": "/usr/bin/dnf",
        "yum": "/usr/bin/yum",
    }

    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: available.get(command)
    )

    assert packages_module.detect_package_manager() == "dnf"


def test_detect_package_manager_yum(packages_module, monkeypatch):
    available = {
        "apt-get": None,
        "dnf": None,
        "yum": "/usr/bin/yum",
    }

    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: available.get(command)
    )

    assert packages_module.detect_package_manager() == "yum"


def test_detect_package_manager_unsupported(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: None
    )

    with pytest.raises(packages_module.CollectorError):
        packages_module.detect_package_manager()


# ======================================================================
# run_command()
# ======================================================================

def test_run_command_sets_c_locale(
    packages_module,
    monkeypatch
):
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs

        return types.SimpleNamespace(
            returncode=0,
            stdout="ok",
            stderr=""
        )

    monkeypatch.setattr(
        packages_module.subprocess,
        "run",
        fake_run
    )

    rc, stdout, stderr = packages_module.run_command(
        ["example", "arg"]
    )

    assert rc == 0
    assert stdout == "ok"
    assert stderr == ""

    assert captured["kwargs"]["env"]["LC_ALL"] == "C"
    assert captured["kwargs"]["env"]["LANG"] == "C"


def test_run_command_does_not_use_shell(
    packages_module,
    monkeypatch
):
    captured = {}

    def fake_run(command, **kwargs):
        captured.update(kwargs)

        return types.SimpleNamespace(
            returncode=0,
            stdout="",
            stderr=""
        )

    monkeypatch.setattr(
        packages_module.subprocess,
        "run",
        fake_run
    )

    packages_module.run_command(["example"])

    assert captured.get("shell", False) is False


def test_run_command_uses_timeout(
    packages_module,
    monkeypatch
):
    captured = {}

    def fake_run(command, **kwargs):
        captured["timeout"] = kwargs.get("timeout")

        return types.SimpleNamespace(
            returncode=0,
            stdout="",
            stderr=""
        )

    monkeypatch.setattr(
        packages_module.subprocess,
        "run",
        fake_run
    )

    packages_module.run_command(
        ["example"],
        timeout=123
    )

    assert captured["timeout"] == 123


def test_run_command_timeout_becomes_collector_error(
    packages_module,
    monkeypatch
):
    def fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(
            command,
            kwargs.get("timeout")
        )

    monkeypatch.setattr(
        packages_module.subprocess,
        "run",
        fake_run
    )

    with pytest.raises(
        packages_module.CollectorError
    ) as exc:
        packages_module.run_command(
            ["example"],
            timeout=5
        )

    assert "timed out" in str(exc.value).lower()


def test_run_command_oserror_becomes_collector_error(
    packages_module,
    monkeypatch
):
    def fake_run(command, **kwargs):
        raise OSError("command not found")

    monkeypatch.setattr(
        packages_module.subprocess,
        "run",
        fake_run
    )

    with pytest.raises(
        packages_module.CollectorError
    ):
        packages_module.run_command(["example"])


# ======================================================================
# APT metadata update
# ======================================================================

def test_apt_update_metadata_success(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command, timeout=None: (0, "", "")
    )

    assert packages_module.apt_update_metadata() is True


def test_apt_update_metadata_failure(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command, timeout=None: (
            100,
            "",
            "repository unavailable"
        )
    )

    assert packages_module.apt_update_metadata() is False


def test_apt_update_uses_expected_command(
    packages_module,
    monkeypatch
):
    captured = {}

    def fake_run(command, timeout=None):
        captured["command"] = command
        captured["timeout"] = timeout
        return 0, "", ""

    monkeypatch.setattr(
        packages_module,
        "run_command",
        fake_run
    )

    packages_module.apt_update_metadata()

    assert captured["command"] == [
        "apt-get",
        "update",
        "-qq"
    ]

    assert captured["timeout"] == packages_module.METADATA_TIMEOUT


# ======================================================================
# APT CLI parsing
# ======================================================================

def test_apt_parse_upgradable_list(packages_module):
    output = """
Listing...
bash/jammy-updates 5.1 amd64 [upgradable from: 5.0]
curl/jammy-security 7.81 amd64 [upgradable from: 7.80]
openssl/jammy-security 3.0 amd64 [upgradable from: 2.9]
"""

    result = packages_module.apt_parse_upgradable_list(
        output
    )

    assert result == {
        "bash",
        "curl",
        "openssl"
    }


def test_apt_parse_upgradable_ignores_listing_line(
    packages_module
):
    result = packages_module.apt_parse_upgradable_list(
        "Listing...\n"
    )

    assert result == set()


def test_apt_parse_upgradable_deduplicates_packages(
    packages_module
):
    output = """
curl/jammy-updates 1 amd64
curl/jammy-security 2 amd64
"""

    result = packages_module.apt_parse_upgradable_list(
        output
    )

    assert result == {"curl"}


# ======================================================================
# python3-apt collection
# ======================================================================

def test_python_apt_counts_upgradable_packages(
    packages_module,
    monkeypatch
):
    normal_origin = types.SimpleNamespace(
        archive="bookworm",
        label="Debian",
        origin="Debian",
        site="deb.debian.org",
        component="main"
    )

    security_origin = types.SimpleNamespace(
        archive="bookworm-security",
        label="Debian-Security",
        origin="Debian",
        site="security.debian.org",
        component="main"
    )

    packages = [
        types.SimpleNamespace(
            is_upgradable=True,
            candidate=types.SimpleNamespace(
                origins=[normal_origin]
            )
        ),
        types.SimpleNamespace(
            is_upgradable=True,
            candidate=types.SimpleNamespace(
                origins=[security_origin]
            )
        ),
        types.SimpleNamespace(
            is_upgradable=False,
            candidate=types.SimpleNamespace(
                origins=[security_origin]
            )
        ),
    ]

    fake_apt = types.ModuleType("apt")
    fake_apt.Cache = lambda: packages

    monkeypatch.setitem(
        sys.modules,
        "apt",
        fake_apt
    )

    upgradable, security = (
        packages_module.apt_collect_using_python_apt()
    )

    assert upgradable == 2
    assert security == 1


def test_python_apt_security_case_insensitive(
    packages_module,
    monkeypatch
):
    origin = types.SimpleNamespace(
        archive="NOBLE-SECURITY",
        label="Ubuntu",
        origin="Ubuntu",
        site="archive.ubuntu.com",
        component="main"
    )

    packages = [
        types.SimpleNamespace(
            is_upgradable=True,
            candidate=types.SimpleNamespace(
                origins=[origin]
            )
        )
    ]

    fake_apt = types.ModuleType("apt")
    fake_apt.Cache = lambda: packages

    monkeypatch.setitem(
        sys.modules,
        "apt",
        fake_apt
    )

    upgradable, security = (
        packages_module.apt_collect_using_python_apt()
    )

    assert upgradable == 1
    assert security == 1


def test_python_apt_package_counted_once_if_multiple_security_origins(
    packages_module,
    monkeypatch
):
    origin1 = types.SimpleNamespace(
        archive="jammy-security",
        label="security",
        origin="Ubuntu",
        site="security.ubuntu.com",
        component="main"
    )

    origin2 = types.SimpleNamespace(
        archive="jammy-security",
        label="Ubuntu",
        origin="Ubuntu",
        site="security.ubuntu.com",
        component="security"
    )

    packages = [
        types.SimpleNamespace(
            is_upgradable=True,
            candidate=types.SimpleNamespace(
                origins=[
                    origin1,
                    origin2
                ]
            )
        )
    ]

    fake_apt = types.ModuleType("apt")
    fake_apt.Cache = lambda: packages

    monkeypatch.setitem(
        sys.modules,
        "apt",
        fake_apt
    )

    upgradable, security = (
        packages_module.apt_collect_using_python_apt()
    )

    assert upgradable == 1
    assert security == 1


def test_python_apt_handles_candidate_none(
    packages_module,
    monkeypatch
):
    packages = [
        types.SimpleNamespace(
            is_upgradable=True,
            candidate=None
        )
    ]

    fake_apt = types.ModuleType("apt")
    fake_apt.Cache = lambda: packages

    monkeypatch.setitem(
        sys.modules,
        "apt",
        fake_apt
    )

    upgradable, security = (
        packages_module.apt_collect_using_python_apt()
    )

    assert upgradable == 1
    assert security == 0


# ======================================================================
# APT CLI fallback
# ======================================================================

def test_apt_cli_fallback_counts_updates_and_security(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: "/usr/bin/apt"
        if command == "apt"
        else None
    )

    def fake_run(command, timeout=300):
        if command[:2] == ["apt", "list"]:
            return (
                0,
                """
Listing...
bash/jammy-updates 1 amd64
curl/jammy-security 2 amd64
openssl/jammy-security 3 amd64
""",
                ""
            )

        if command[:2] == ["apt-get", "-s"]:
            return (
                0,
                """
Inst bash [1] (2 Ubuntu:jammy-updates)
Inst curl [1] (2 Ubuntu:jammy-security [amd64])
Inst openssl [1] (3 Ubuntu:jammy-security [amd64])
""",
                ""
            )

        raise AssertionError(
            "Unexpected command: {!r}".format(command)
        )

    monkeypatch.setattr(
        packages_module,
        "run_command",
        fake_run
    )

    upgradable, security = (
        packages_module.apt_collect_fallback()
    )

    assert upgradable == 3
    assert security == 2


def test_apt_cli_fallback_requires_apt_command(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: None
    )

    with pytest.raises(
        packages_module.CollectorError
    ):
        packages_module.apt_collect_fallback()


# ======================================================================
# Debian / Ubuntu reboot detection
# ======================================================================

def test_apt_reboot_required_when_run_file_exists(
    packages_module,
    monkeypatch
):
    def fake_exists(path):
        return path == "/run/reboot-required"

    monkeypatch.setattr(
        packages_module.os.path,
        "exists",
        fake_exists
    )

    assert packages_module.apt_reboot_required() == 1


def test_apt_reboot_required_when_var_run_file_exists(
    packages_module,
    monkeypatch
):
    def fake_exists(path):
        return path == "/var/run/reboot-required"

    monkeypatch.setattr(
        packages_module.os.path,
        "exists",
        fake_exists
    )

    assert packages_module.apt_reboot_required() == 1


def test_apt_reboot_not_required(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.os.path,
        "exists",
        lambda path: False
    )

    assert packages_module.apt_reboot_required() == 0


# ======================================================================
# collect_apt()
# ======================================================================

def test_collect_apt_metadata_failure_does_not_abort(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "apt_update_metadata",
        lambda: False
    )

    monkeypatch.setattr(
        packages_module,
        "apt_collect_packages",
        lambda: (8, 2)
    )

    monkeypatch.setattr(
        packages_module,
        "apt_reboot_required",
        lambda: 0
    )

    monkeypatch.setattr(
        packages_module.time,
        "time",
        lambda: 1234567890
    )

    result = packages_module.collect_apt()

    assert result == {
        "upgradable": 8,
        "security": 2,
        "update_success": 0,
        "reboot_required": 0,
        "timestamp": 1234567890
    }


# ======================================================================
# RPM metadata
# ======================================================================

def test_dnf_metadata_command(
    packages_module,
    monkeypatch
):
    captured = {}

    def fake_run(command, timeout=None):
        captured["command"] = command
        captured["timeout"] = timeout
        return 0, "", ""

    monkeypatch.setattr(
        packages_module,
        "run_command",
        fake_run
    )

    assert packages_module.rpm_update_metadata("dnf") is True

    assert captured["command"] == [
        "dnf",
        "-q",
        "makecache",
        "--refresh"
    ]


def test_yum_metadata_command(
    packages_module,
    monkeypatch
):
    captured = {}

    def fake_run(command, timeout=None):
        captured["command"] = command
        return 0, "", ""

    monkeypatch.setattr(
        packages_module,
        "run_command",
        fake_run
    )

    assert packages_module.rpm_update_metadata("yum") is True

    assert captured["command"] == [
        "yum",
        "-q",
        "makecache"
    ]


def test_rpm_metadata_failure_returns_false(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command, timeout=None: (
            1,
            "",
            "repository error"
        )
    )

    assert packages_module.rpm_update_metadata("dnf") is False


# ======================================================================
# RPM check-update parsing
# ======================================================================

def test_rpm_parse_check_update(packages_module):
    output = """
Last metadata expiration check: 0:01:00 ago.

bash.x86_64            4.4.20-6.el8       baseos
curl.x86_64            7.61.1-34.el8      baseos
python3.noarch          3.6.8-99.el8       appstream
"""

    result = packages_module.rpm_parse_check_update(
        output
    )

    assert result == {
        "bash.x86_64",
        "curl.x86_64",
        "python3.noarch"
    }


def test_rpm_parse_check_update_deduplicates(
    packages_module
):
    output = """
curl.x86_64  1.0  baseos
curl.x86_64  1.0  updates
"""

    result = packages_module.rpm_parse_check_update(
        output
    )

    assert result == {"curl.x86_64"}


def test_rpm_check_update_exit_zero_means_no_updates(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (0, "", "")
    )

    assert (
        packages_module.rpm_collect_upgradable("dnf")
        == 0
    )


def test_rpm_check_update_exit_100_means_updates_available(
    packages_module,
    monkeypatch
):
    output = """
bash.x86_64  1.1  baseos
curl.x86_64  2.2  updates
"""

    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (
            100,
            output,
            ""
        )
    )

    assert (
        packages_module.rpm_collect_upgradable("dnf")
        == 2
    )


def test_rpm_check_update_exit_one_is_error(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (
            1,
            "",
            "repository failed"
        )
    )

    with pytest.raises(
        packages_module.CollectorError
    ):
        packages_module.rpm_collect_upgradable(
            "yum"
        )


# ======================================================================
# RPM security updates
# ======================================================================

def test_rpm_parse_security_updates(
    packages_module
):
    output = """
RHSA-2026:1001 Important/Sec. openssl-1.1.1k-1.el8.x86_64
RHSA-2026:1002 Moderate/Sec. curl-7.61.1-1.el8.x86_64
"""

    assert (
        packages_module.rpm_parse_security_updates(
            output
        )
        == 2
    )


def test_rpm_security_updates_are_deduplicated(
    packages_module
):
    output = """
RHSA-2026:1001 Important/Sec. openssl-1.1.1k-1.el8.x86_64
RHSA-2026:1002 Important/Sec. openssl-1.1.1k-1.el8.x86_64
"""

    assert (
        packages_module.rpm_parse_security_updates(
            output
        )
        == 1
    )


def test_rpm_security_failure_returns_zero(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (
            1,
            "",
            "updateinfo unavailable"
        )
    )

    assert (
        packages_module.rpm_collect_security("yum")
        == 0
    )


def test_rpm_security_tries_fallback_command(
    packages_module,
    monkeypatch
):
    calls = []

    def fake_run(command):
        calls.append(command)

        if len(calls) == 1:
            return 1, "", "unsupported"

        return (
            0,
            "RHSA-1 Important/Sec. openssl-1.x86_64\n",
            ""
        )

    monkeypatch.setattr(
        packages_module,
        "run_command",
        fake_run
    )

    result = packages_module.rpm_collect_security(
        "dnf"
    )

    assert result == 1
    assert len(calls) == 2

    assert calls[0] == [
        "dnf",
        "-q",
        "updateinfo",
        "list",
        "updates",
        "security"
    ]

    assert calls[1] == [
        "dnf",
        "-q",
        "updateinfo",
        "list",
        "security"
    ]


# ======================================================================
# RPM reboot: DNF
# ======================================================================

def test_dnf_reboot_exit_zero_means_no_reboot(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: "/usr/bin/dnf"
        if command == "dnf"
        else None
    )

    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (0, "", "")
    )

    assert (
        packages_module.rpm_reboot_using_dnf()
        is False
    )


def test_dnf_reboot_exit_one_means_reboot_required(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: "/usr/bin/dnf"
        if command == "dnf"
        else None
    )

    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (1, "", "")
    )

    assert (
        packages_module.rpm_reboot_using_dnf()
        is True
    )


def test_dnf_reboot_unexpected_exit_means_unknown(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: "/usr/bin/dnf"
    )

    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (
            2,
            "",
            "plugin error"
        )
    )

    assert (
        packages_module.rpm_reboot_using_dnf()
        is None
    )


# ======================================================================
# RPM reboot: standalone needs-restarting
# ======================================================================

def test_needs_restarting_exit_one_means_reboot(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: "/usr/bin/needs-restarting"
    )

    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (1, "", "")
    )

    assert (
        packages_module.rpm_reboot_using_needs_restarting()
        is True
    )


def test_old_needs_restarting_without_r_returns_none(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module.shutil,
        "which",
        lambda command: "/usr/bin/needs-restarting"
    )

    monkeypatch.setattr(
        packages_module,
        "run_command",
        lambda command: (
            2,
            "",
            "no such option: -r"
        )
    )

    assert (
        packages_module.rpm_reboot_using_needs_restarting()
        is None
    )


# ======================================================================
# Kernel fallback
# ======================================================================

def test_kernel_fallback_detects_new_kernel(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "get_running_kernel",
        lambda: "3.10.0-1160.el7.x86_64"
    )

    def fake_installed(package_name):
        if package_name == "kernel":
            return [
                (
                    100,
                    "3.10.0-1160.el7.x86_64"
                ),
                (
                    200,
                    "3.10.0-1160.120.el7.x86_64"
                ),
            ]

        return []

    monkeypatch.setattr(
        packages_module,
        "rpm_get_installed_kernels",
        fake_installed
    )

    assert (
        packages_module.rpm_reboot_using_kernel()
        is True
    )


def test_kernel_fallback_no_reboot_when_latest_running(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "get_running_kernel",
        lambda: "3.10.0-1160.120.el7.x86_64"
    )

    monkeypatch.setattr(
        packages_module,
        "rpm_get_installed_kernels",
        lambda package_name: [
            (
                200,
                "3.10.0-1160.120.el7.x86_64"
            )
        ]
        if package_name == "kernel"
        else []
    )

    assert (
        packages_module.rpm_reboot_using_kernel()
        is False
    )


def test_kernel_fallback_no_kernel_information_returns_false(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "get_running_kernel",
        lambda: "3.10.0-test"
    )

    monkeypatch.setattr(
        packages_module,
        "rpm_get_installed_kernels",
        lambda package_name: []
    )

    assert (
        packages_module.rpm_reboot_using_kernel()
        is False
    )


# ======================================================================
# Reboot cascade
# ======================================================================

def test_rpm_reboot_prefers_dnf_method(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "rpm_reboot_using_dnf",
        lambda: True
    )

    def should_not_run():
        raise AssertionError(
            "fallback should not have been called"
        )

    monkeypatch.setattr(
        packages_module,
        "rpm_reboot_using_needs_restarting",
        should_not_run
    )

    assert packages_module.rpm_reboot_required() == 1


def test_rpm_reboot_falls_back_to_needs_restarting(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "rpm_reboot_using_dnf",
        lambda: None
    )

    monkeypatch.setattr(
        packages_module,
        "rpm_reboot_using_needs_restarting",
        lambda: True
    )

    assert packages_module.rpm_reboot_required() == 1


def test_rpm_reboot_falls_back_to_kernel(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "rpm_reboot_using_dnf",
        lambda: None
    )

    monkeypatch.setattr(
        packages_module,
        "rpm_reboot_using_needs_restarting",
        lambda: None
    )

    monkeypatch.setattr(
        packages_module,
        "rpm_reboot_using_kernel",
        lambda: True
    )

    assert packages_module.rpm_reboot_required() == 1


# ======================================================================
# collect_rpm()
# ======================================================================

def test_collect_rpm_metadata_failure_does_not_abort(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "rpm_update_metadata",
        lambda manager: False
    )

    monkeypatch.setattr(
        packages_module,
        "rpm_collect_upgradable",
        lambda manager: 10
    )

    monkeypatch.setattr(
        packages_module,
        "rpm_collect_security",
        lambda manager: 2
    )

    monkeypatch.setattr(
        packages_module,
        "rpm_reboot_required",
        lambda: 1
    )

    monkeypatch.setattr(
        packages_module.time,
        "time",
        lambda: 1234567890
    )

    result = packages_module.collect_rpm("dnf")

    assert result == {
        "upgradable": 10,
        "security": 2,
        "update_success": 0,
        "reboot_required": 1,
        "timestamp": 1234567890
    }


# ======================================================================
# Dispatcher
# ======================================================================

def test_collect_dispatches_to_apt(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "detect_package_manager",
        lambda: "apt"
    )

    expected = {"test": "apt"}

    monkeypatch.setattr(
        packages_module,
        "collect_apt",
        lambda: expected
    )

    assert packages_module.collect() == expected


def test_collect_dispatches_to_dnf(
    packages_module,
    monkeypatch
):
    monkeypatch.setattr(
        packages_module,
        "detect_package_manager",
        lambda: "dnf"
    )

    received = {}

    def fake_collect(manager):
        received["manager"] = manager
        return {"test": "rpm"}

    monkeypatch.setattr(
        packages_module,
        "collect_rpm",
        fake_collect
    )

    result = packages_module.collect()

    assert result == {"test": "rpm"}
    assert received["manager"] == "dnf"


# ======================================================================
# Prometheus exposition
# ======================================================================

def test_render_prometheus_contains_required_metrics(
    packages_module
):
    content = packages_module.render_prometheus(
        {
            "upgradable": 17,
            "security": 3,
            "update_success": 1,
            "reboot_required": 1,
            "timestamp": 1234567890
        }
    )

    assert "node_pkg_upgradable_packages 17" in content

    assert (
        "node_pkg_security_upgradable_packages 3"
        in content
    )

    assert "node_pkg_update_success 1" in content

    assert "node_pkg_reboot_required 1" in content

    assert (
        "node_pkg_metrics_timestamp_seconds 1234567890"
        in content
    )


def test_render_prometheus_uses_only_node_pkg_namespace(
    packages_module
):
    content = packages_module.render_prometheus(
        {
            "upgradable": 1,
            "security": 0,
            "update_success": 1,
            "reboot_required": 0,
            "timestamp": 1
        }
    )

    metric_lines = []

    for line in content.splitlines():
        if not line:
            continue

        if line.startswith("#"):
            continue

        metric_lines.append(line)

    assert len(metric_lines) == 5

    for line in metric_lines:
        assert line.startswith("node_pkg_")


def test_render_prometheus_does_not_expose_package_manager(
    packages_module
):
    content = packages_module.render_prometheus(
        {
            "upgradable": 1,
            "security": 0,
            "update_success": 1,
            "reboot_required": 0,
            "timestamp": 1
        }
    )

    assert "package_manager" not in content
    assert "manager=" not in content


def test_render_prometheus_does_not_expose_security_capability(
    packages_module
):
    content = packages_module.render_prometheus(
        {
            "upgradable": 1,
            "security": 0,
            "update_success": 1,
            "reboot_required": 0,
            "timestamp": 1
        }
    )

    assert (
        "security_update_info_available"
        not in content
    )


def test_render_prometheus_does_not_expose_reboot_method(
    packages_module
):
    content = packages_module.render_prometheus(
        {
            "upgradable": 1,
            "security": 0,
            "update_success": 1,
            "reboot_required": 0,
            "timestamp": 1
        }
    )

    assert "reboot_check_info" not in content
    assert "method=" not in content


def test_render_prometheus_has_no_labels(
    packages_module
):
    content = packages_module.render_prometheus(
        {
            "upgradable": 1,
            "security": 0,
            "update_success": 1,
            "reboot_required": 0,
            "timestamp": 1
        }
    )

    for line in content.splitlines():
        if line.startswith("node_pkg_"):
            assert "{" not in line
            assert "}" not in line


def test_every_metric_has_help_and_type(
    packages_module
):
    content = packages_module.render_prometheus(
        {
            "upgradable": 1,
            "security": 2,
            "update_success": 1,
            "reboot_required": 0,
            "timestamp": 3
        }
    )

    metrics = [
        "node_pkg_upgradable_packages",
        "node_pkg_security_upgradable_packages",
        "node_pkg_update_success",
        "node_pkg_reboot_required",
        "node_pkg_metrics_timestamp_seconds",
    ]

    for metric in metrics:
        assert "# HELP {} ".format(metric) in content

        assert (
            "# TYPE {} gauge".format(metric)
            in content
        )


# ======================================================================
# Atomic write
# ======================================================================

def test_atomic_write_creates_packages_prom(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_dir = str(tmp_path)

    output_file = os.path.join(
        output_dir,
        "packages.prom"
    )

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        output_dir
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    packages_module.atomic_write(
        "node_pkg_test 1\n"
    )

    assert os.path.exists(output_file)

    with open(output_file, "r") as handle:
        assert handle.read() == "node_pkg_test 1\n"


def test_atomic_write_sets_mode_0644(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_dir = str(tmp_path)

    output_file = os.path.join(
        output_dir,
        "packages.prom"
    )

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        output_dir
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    packages_module.atomic_write("test\n")

    mode = os.stat(output_file).st_mode & 0o777

    assert mode == 0o644


def test_atomic_write_uses_os_replace(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_dir = str(tmp_path)

    output_file = os.path.join(
        output_dir,
        "packages.prom"
    )

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        output_dir
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    original_replace = os.replace
    calls = []

    def fake_replace(source, destination):
        calls.append(
            (
                source,
                destination
            )
        )

        original_replace(
            source,
            destination
        )

    monkeypatch.setattr(
        packages_module.os,
        "replace",
        fake_replace
    )

    packages_module.atomic_write(
        "node_pkg_test 1\n"
    )

    assert len(calls) == 1

    source, destination = calls[0]

    assert source != output_file
    assert destination == output_file


def test_atomic_write_replaces_complete_old_file(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_dir = str(tmp_path)

    output_file = os.path.join(
        output_dir,
        "packages.prom"
    )

    with open(output_file, "w") as handle:
        handle.write("old-data\n")

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        output_dir
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    packages_module.atomic_write(
        "new-complete-data\n"
    )

    with open(output_file, "r") as handle:
        assert handle.read() == "new-complete-data\n"


# ======================================================================
# main()
# ======================================================================

def test_main_success_writes_new_metrics(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_dir = str(tmp_path)

    output_file = os.path.join(
        output_dir,
        "packages.prom"
    )

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        output_dir
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    monkeypatch.setattr(
        packages_module,
        "collect",
        lambda: {
            "upgradable": 4,
            "security": 1,
            "update_success": 1,
            "reboot_required": 0,
            "timestamp": 100
        }
    )

    rc = packages_module.main()

    assert rc == 0
    assert os.path.exists(output_file)

    with open(output_file, "r") as handle:
        content = handle.read()

    assert "node_pkg_upgradable_packages 4" in content
    assert "node_pkg_security_upgradable_packages 1" in content


def test_main_critical_error_preserves_previous_output(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_dir = str(tmp_path)

    output_file = os.path.join(
        output_dir,
        "packages.prom"
    )

    old_content = (
        "node_pkg_metrics_timestamp_seconds 123\n"
    )

    with open(output_file, "w") as handle:
        handle.write(old_content)

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        output_dir
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    def fail_collect():
        raise packages_module.CollectorError(
            "package query failed"
        )

    monkeypatch.setattr(
        packages_module,
        "collect",
        fail_collect
    )

    rc = packages_module.main()

    assert rc != 0

    with open(output_file, "r") as handle:
        assert handle.read() == old_content


def test_main_unexpected_exception_preserves_previous_output(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_dir = str(tmp_path)

    output_file = os.path.join(
        output_dir,
        "packages.prom"
    )

    with open(output_file, "w") as handle:
        handle.write("old\n")

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        output_dir
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    def fail_collect():
        raise RuntimeError("unexpected")

    monkeypatch.setattr(
        packages_module,
        "collect",
        fail_collect
    )

    rc = packages_module.main()

    assert rc != 0

    with open(output_file, "r") as handle:
        assert handle.read() == "old\n"


def test_main_does_not_write_output_when_collection_fails(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_file = os.path.join(
        str(tmp_path),
        "packages.prom"
    )

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        str(tmp_path)
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    def fail_collect():
        raise packages_module.CollectorError(
            "failure"
        )

    monkeypatch.setattr(
        packages_module,
        "collect",
        fail_collect
    )

    rc = packages_module.main()

    assert rc != 0
    assert not os.path.exists(output_file)


def test_atomic_write_removes_temp_file_on_replace_failure(
    packages_module,
    monkeypatch,
    tmp_path
):
    output_dir = str(tmp_path)

    output_file = os.path.join(
        output_dir,
        "packages.prom"
    )

    monkeypatch.setattr(
        packages_module,
        "TEXTFILE_DIR",
        output_dir
    )

    monkeypatch.setattr(
        packages_module,
        "OUTPUT_FILE",
        output_file
    )

    def fail_replace(source, destination):
        raise OSError("replace failed")

    monkeypatch.setattr(
        packages_module.os,
        "replace",
        fail_replace
    )

    with pytest.raises(OSError):
        packages_module.atomic_write("test\n")

    files = os.listdir(output_dir)

    assert "packages.prom" not in files

    temporary_files = [
        name
        for name in files
        if name.startswith(".packages.")
    ]

    assert temporary_files == []

@pytest.mark.parametrize(
    "fixture_directory",
    fixture_directories(),
    ids=lambda path: os.path.basename(path)
)
def test_real_reboot_fixture(fixture_directory):
    packages = load_packages_module()
    fixture = load_fixture(fixture_directory)

    expected = fixture.expected[
        "reboot_required"
    ]

    if fixture.manager == "apt":
        marker_file = os.path.join(
            fixture_directory,
            "reboot_required"
        )

        actual = int(
            os.path.exists(marker_file)
        )

        assert actual == expected
        return

    test_rpm_reboot_fixture(
        packages,
        fixture,
        expected
    )


def test_rpm_reboot_fixture(
    packages,
    fixture,
    expected
):
    manager = fixture.manager

    if manager == "dnf":
        filename = os.path.join(
            fixture.directory,
            "dnf_needs_restarting.rc"
        )

        if os.path.exists(filename):
            rc = read_rc(filename)

            if rc in (0, 1):
                assert int(rc == 1) == expected
                return

    filename = os.path.join(
        fixture.directory,
        "needs_restarting.rc"
    )

    if os.path.exists(filename):
        rc = read_rc(filename)

        stdout = read_file(
            os.path.join(
                fixture.directory,
                "needs_restarting.stdout"
            )
        )

        stderr = read_file(
            os.path.join(
                fixture.directory,
                "needs_restarting.stderr"
            )
        )

        text = (
            stdout + "\n" + stderr
        ).lower()

        unsupported = any(
            item in text
            for item in (
                "no such option",
                "unknown option",
                "invalid option",
                "unrecognized option",
                "usage:"
            )
        )

        if not unsupported and rc in (0, 1):
            assert int(rc == 1) == expected
            return

    running_kernel = read_file(
        os.path.join(
            fixture.directory,
            "uname_r.stdout"
        )
    ).strip()

    installed = []

    for name in (
        "rpm_kernel",
        "rpm_kernel_core"
    ):
        path = os.path.join(
            fixture.directory,
            name + ".stdout"
        )

        if not os.path.exists(path):
            continue

        output = read_file(path)

        for line in output.splitlines():
            parts = line.strip().split(
                None,
                1
            )

            if len(parts) != 2:
                continue

            installed.append(
                (
                    int(parts[0]),
                    parts[1]
                )
            )

    if not installed:
        actual = 0
    else:
        installed.sort(
            key=lambda item: item[0],
            reverse=True
        )

        newest = installed[0][1]

        actual = int(
            newest != running_kernel
        )

    assert actual == expected
