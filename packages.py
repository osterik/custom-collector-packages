#!/usr/bin/env python3

from __future__ import print_function

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time


OUTPUT_DIR = os.environ.get(
    "APT_METRICS_DIR",
    "/opt/node_exporter/textfile_collector"
)

COLLECTOR_NAME = os.path.splitext(
    os.path.basename(__file__)
)[0]

OUTPUT_FILE = os.path.join(
    OUTPUT_DIR,
    COLLECTOR_NAME + ".prom"
)

METADATA_TIMEOUT = 600
QUERY_TIMEOUT = 300


class CollectorError(Exception):
    pass


def run_command(command, timeout=QUERY_TIMEOUT):
    """
    Run command and return:
        (return_code, stdout, stderr)

    Compatible with Python 3.6.
    """

    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=timeout,
            env=dict(
                os.environ,
                LC_ALL="C",
                LANG="C"
            )
        )

        return (
            result.returncode,
            result.stdout or "",
            result.stderr or ""
        )

    except subprocess.TimeoutExpired:
        raise CollectorError(
            "Command timed out after {} seconds: {}".format(
                timeout,
                " ".join(command)
            )
        )

    except OSError as exc:
        raise CollectorError(
            "Failed to execute {}: {}".format(
                command[0],
                exc
            )
        )


def detect_package_manager():
    """
    Detect package manager.

    dnf must be checked before yum because on modern RPM systems
    yum can be a compatibility wrapper around dnf.
    """

    if shutil.which("apt-get"):
        return "apt"

    if shutil.which("dnf"):
        return "dnf"

    if shutil.which("yum"):
        return "yum"

    raise CollectorError(
        "No supported package manager found "
        "(apt-get, dnf or yum)"
    )


# ----------------------------------------------------------------------
# APT
# ----------------------------------------------------------------------

def apt_update_metadata():
    rc, stdout, stderr = run_command(
        [
            "apt-get",
            "update",
            "-qq"
        ],
        timeout=METADATA_TIMEOUT
    )

    return rc == 0


def apt_collect_using_python_apt():
    """
    Preferred APT implementation.

    python3-apt gives us candidate repository metadata and therefore
    allows reasonably reliable detection of security updates.
    """

    try:
        import apt
    except ImportError:
        return None

    try:
        cache = apt.Cache()
    except Exception:
        return None

    upgradable = 0
    security = 0

    try:
        for package in cache:
            if not package.is_upgradable:
                continue

            upgradable += 1

            candidate = package.candidate

            if candidate is None:
                continue

            for origin in candidate.origins:
                fields = [
                    getattr(origin, "archive", ""),
                    getattr(origin, "label", ""),
                    getattr(origin, "origin", ""),
                    getattr(origin, "site", ""),
                    getattr(origin, "component", "")
                ]

                origin_text = " ".join(
                    str(value).lower()
                    for value in fields
                    if value
                )

                if "security" in origin_text:
                    security += 1
                    break

    except Exception as exc:
        raise CollectorError(
            "Failed to inspect APT cache: {}".format(exc)
        )

    return upgradable, security


def apt_parse_upgradable_list(output):
    """
    Parse:

        apt list --upgradable

    Example:

        curl/jammy-updates 7.81... amd64 [upgradable from: ...]
    """

    packages = set()

    for raw_line in output.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        if line.startswith("Listing"):
            continue

        if "/" not in line:
            continue

        first_field = line.split()[0]

        package_name = first_field.split("/", 1)[0]

        if package_name:
            packages.add(package_name)

    return packages


def apt_collect_fallback():
    """
    CLI-only fallback for systems where python3-apt is unavailable.

    Total updates:
        apt list --upgradable

    Security updates:
        apt-get -s upgrade

    Security detection from apt-get simulation is less elegant than
    python3-apt, but works as a fallback.
    """

    if not shutil.which("apt"):
        raise CollectorError(
            "python3-apt is unavailable and apt command was not found"
        )

    rc, stdout, stderr = run_command(
        [
            "apt",
            "list",
            "--upgradable"
        ]
    )

    if rc != 0:
        raise CollectorError(
            "apt list --upgradable failed: {}".format(
                stderr.strip()
            )
        )

    upgradable_packages = apt_parse_upgradable_list(stdout)

    security_packages = set()

    rc, stdout, stderr = run_command(
        [
            "apt-get",
            "-s",
            "-o",
            "Debug::NoLocking=true",
            "upgrade"
        ]
    )

    if rc == 0:
        for raw_line in stdout.splitlines():
            line = raw_line.strip()

            if not line.startswith("Inst "):
                continue

            if "security" not in line.lower():
                continue

            parts = line.split()

            if len(parts) >= 2:
                security_packages.add(parts[1])

    return (
        len(upgradable_packages),
        len(security_packages)
    )


def apt_collect_packages():
    result = apt_collect_using_python_apt()

    if result is not None:
        return result

    return apt_collect_fallback()


def apt_reboot_required():
    return int(
        os.path.exists("/run/reboot-required")
        or os.path.exists("/var/run/reboot-required")
    )


# ----------------------------------------------------------------------
# RPM / DNF / YUM
# ----------------------------------------------------------------------

def rpm_update_metadata(manager):
    if manager == "dnf":
        command = [
            "dnf",
            "-q",
            "makecache",
            "--refresh"
        ]

    else:
        command = [
            "yum",
            "-q",
            "makecache"
        ]

    rc, stdout, stderr = run_command(
        command,
        timeout=METADATA_TIMEOUT
    )

    return rc == 0


def rpm_parse_check_update(output):
    """
    Parse yum/dnf check-update.

    Typical format:

        bash.x86_64       4.4.20-6.el8       baseos
        curl.x86_64       7.61.1-34.el8      baseos

    Returns a set because duplicated rows should not inflate
    package count.
    """

    packages = set()

    skip_prefixes = (
        "Last metadata expiration check:",
        "Last metadata expiration",
        "Loaded plugins:",
        "Obsoleting Packages",
        "Security:",
        "Update notice",
    )

    for raw_line in output.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        if line.startswith(skip_prefixes):
            continue

        fields = line.split()

        if len(fields) < 3:
            continue

        package_field = fields[0]

        # RPM package entries normally contain architecture:
        # package.x86_64
        # package.noarch
        # package.i686
        if "." not in package_field:
            continue

        packages.add(package_field)

    return packages


def rpm_collect_upgradable(manager):
    rc, stdout, stderr = run_command(
        [
            manager,
            "-q",
            "check-update"
        ]
    )

    # yum/dnf semantics:
    #
    #   0   = no updates
    #   100 = updates available
    #   1   = error
    #
    if rc not in (0, 100):
        raise CollectorError(
            "{} check-update failed with exit code {}: {}".format(
                manager,
                rc,
                stderr.strip()
            )
        )

    if rc == 0:
        return 0

    packages = rpm_parse_check_update(stdout)

    return len(packages)


def rpm_parse_security_updates(output):
    """
    Parse:

        dnf updateinfo list updates security
        yum updateinfo list updates security

    Common examples:

        RHSA-2024:1234 Important/Sec. openssl-1.1.1k-...
        RHSA-2024:5678 Moderate/Sec. curl-...

    The package NEVRA is normally the last field.

    We count unique package entries.
    """

    packages = set()

    for raw_line in output.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        lower_line = line.lower()

        if lower_line.startswith("last metadata"):
            continue

        if lower_line.startswith("loaded plugins"):
            continue

        if lower_line.startswith("updateinfo"):
            continue

        if lower_line.startswith("security:"):
            continue

        fields = line.split()

        if len(fields) < 2:
            continue

        package_field = fields[-1]

        # Ignore obvious summaries / headers.
        if package_field.endswith(":"):
            continue

        if package_field.lower() in (
            "notice(s)",
            "notices",
            "security"
        ):
            continue

        packages.add(package_field)

    return len(packages)


def rpm_collect_security(manager):
    """
    Security collection is best-effort.

    Some old CentOS/YUM installations don't have updateinfo/security
    metadata or the required yum plugin.

    Per project requirements we don't export an additional metric
    indicating whether security metadata is supported.

    If the command is unavailable/fails, return 0.
    """

    commands = []

    if manager == "dnf":
        commands = [
            [
                "dnf",
                "-q",
                "updateinfo",
                "list",
                "updates",
                "security"
            ],
            [
                "dnf",
                "-q",
                "updateinfo",
                "list",
                "security"
            ]
        ]

    else:
        commands = [
            [
                "yum",
                "-q",
                "updateinfo",
                "list",
                "updates",
                "security"
            ],
            [
                "yum",
                "-q",
                "updateinfo",
                "list",
                "security"
            ]
        ]

    for command in commands:
        try:
            rc, stdout, stderr = run_command(command)
        except CollectorError:
            continue

        if rc == 0:
            return rpm_parse_security_updates(stdout)

        # Some implementations may use 100 in situations where
        # updates are available. Parse stdout if it contains data.
        if rc == 100 and stdout.strip():
            return rpm_parse_security_updates(stdout)

    return 0


# ----------------------------------------------------------------------
# RPM reboot detection
# ----------------------------------------------------------------------

def rpm_reboot_using_dnf():
    """
    dnf needs-restarting -r

    Expected semantics:

        0 = reboot not required
        1 = reboot required

    Returns:
        True / False / None

    None means method is unavailable or produced an unexpected result.
    """

    if not shutil.which("dnf"):
        return None

    try:
        rc, stdout, stderr = run_command(
            [
                "dnf",
                "-q",
                "needs-restarting",
                "-r"
            ]
        )
    except CollectorError:
        return None

    if rc == 0:
        return False

    if rc == 1:
        return True

    return None


def rpm_reboot_using_needs_restarting():
    """
    Standalone needs-restarting, typically supplied by yum-utils.

    Newer versions support:

        needs-restarting -r

    Older CentOS versions may not support -r, in which case we fall
    back to kernel comparison.
    """

    command = shutil.which("needs-restarting")

    if not command:
        return None

    try:
        rc, stdout, stderr = run_command(
            [
                command,
                "-r"
            ]
        )
    except CollectorError:
        return None

    combined_output = "{}\n{}".format(
        stdout,
        stderr
    ).lower()

    # Old needs-restarting may reject -r.
    unsupported_patterns = (
        "no such option",
        "unknown option",
        "invalid option",
        "unrecognized option",
        "usage:"
    )

    for pattern in unsupported_patterns:
        if pattern in combined_output:
            return None

    if rc == 0:
        return False

    if rc == 1:
        return True

    return None


def get_running_kernel():
    rc, stdout, stderr = run_command(
        [
            "uname",
            "-r"
        ]
    )

    if rc != 0:
        raise CollectorError(
            "uname -r failed: {}".format(
                stderr.strip()
            )
        )

    return stdout.strip()


def rpm_get_installed_kernels(package_name):
    """
    Returns:

        [
            (install_time, kernel_release),
            ...
        ]

    kernel_release is formatted like uname -r:

        3.10.0-1160.el7.x86_64
        4.18.0-553.el8_10.x86_64
    """

    query_format = (
        "%{INSTALLTIME} "
        "%{VERSION}-%{RELEASE}.%{ARCH}\\n"
    )

    rc, stdout, stderr = run_command(
        [
            "rpm",
            "-q",
            "--qf",
            query_format,
            package_name
        ]
    )

    if rc != 0:
        return []

    kernels = []

    for raw_line in stdout.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        parts = line.split(None, 1)

        if len(parts) != 2:
            continue

        try:
            install_time = int(parts[0])
        except ValueError:
            continue

        release = parts[1].strip()

        if not release:
            continue

        kernels.append(
            (
                install_time,
                release
            )
        )

    return kernels


def rpm_reboot_using_kernel():
    """
    Fallback reboot detection.

    Compare currently running kernel with the most recently installed
    kernel package.

    CentOS/RHEL family:
      - EL6/EL7 commonly uses package 'kernel'
      - EL8/EL9 commonly has 'kernel-core'

    We try both.
    """

    running_kernel = get_running_kernel()

    installed = []

    for package_name in (
        "kernel-core",
        "kernel"
    ):
        installed.extend(
            rpm_get_installed_kernels(package_name)
        )

    if not installed:
        # Cannot prove that reboot is required.
        return False

    installed.sort(
        key=lambda item: item[0],
        reverse=True
    )

    newest_kernel = installed[0][1]

    return running_kernel != newest_kernel


def rpm_reboot_required():
    result = rpm_reboot_using_dnf()

    if result is not None:
        return int(result)

    result = rpm_reboot_using_needs_restarting()

    if result is not None:
        return int(result)

    return int(
        rpm_reboot_using_kernel()
    )


# ----------------------------------------------------------------------
# Collection
# ----------------------------------------------------------------------

def collect_apt():
    update_success = apt_update_metadata()

    upgradable, security = apt_collect_packages()

    reboot_required = apt_reboot_required()

    return {
        "upgradable": upgradable,
        "security": security,
        "update_success": int(update_success),
        "reboot_required": reboot_required,
        "timestamp": int(time.time())
    }


def collect_rpm(manager):
    update_success = rpm_update_metadata(manager)

    upgradable = rpm_collect_upgradable(manager)

    security = rpm_collect_security(manager)

    reboot_required = rpm_reboot_required()

    return {
        "upgradable": upgradable,
        "security": security,
        "update_success": int(update_success),
        "reboot_required": reboot_required,
        "timestamp": int(time.time())
    }


def collect():
    manager = detect_package_manager()

    if manager == "apt":
        return collect_apt()

    if manager in ("dnf", "yum"):
        return collect_rpm(manager)

    raise CollectorError(
        "Unsupported package manager: {}".format(manager)
    )


# ----------------------------------------------------------------------
# Prometheus output
# ----------------------------------------------------------------------

def render_prometheus(metrics):
    return """# HELP node_pkg_upgradable_packages Number of packages that can be upgraded.
# TYPE node_pkg_upgradable_packages gauge
node_pkg_upgradable_packages {upgradable}

# HELP node_pkg_security_upgradable_packages Number of security packages that can be upgraded.
# TYPE node_pkg_security_upgradable_packages gauge
node_pkg_security_upgradable_packages {security}

# HELP node_pkg_update_success Whether the last package metadata update succeeded.
# TYPE node_pkg_update_success gauge
node_pkg_update_success {update_success}

# HELP node_pkg_reboot_required Whether the system requires a reboot.
# TYPE node_pkg_reboot_required gauge
node_pkg_reboot_required {reboot_required}

# HELP node_pkg_metrics_timestamp_seconds Unix timestamp when package metrics were generated.
# TYPE node_pkg_metrics_timestamp_seconds gauge
node_pkg_metrics_timestamp_seconds {timestamp}
""".format(
        upgradable=metrics["upgradable"],
        security=metrics["security"],
        update_success=metrics["update_success"],
        reboot_required=metrics["reboot_required"],
        timestamp=metrics["timestamp"]
    )


def atomic_write(content):
    """
    Write to a temporary file first and then atomically replace
    packages.prom.

    This prevents node_exporter from reading a partially written file.
    """

    if not os.path.isdir(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    fd, tmp_file = tempfile.mkstemp(
        prefix=".{}.".format(COLLECTOR_NAME),
        suffix=".prom",
        dir=OUTPUT_DIR
    )

    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())

        os.chmod(
            tmp_file,
            0o644
        )

        os.replace(
            tmp_file,
            OUTPUT_FILE
        )

    except Exception:
        try:
            os.unlink(tmp_file)
        except OSError:
            pass

        raise


def main():
    try:
        metrics = collect()

        content = render_prometheus(metrics)

        atomic_write(content)

        return 0

    except CollectorError as exc:
        print(
            "{}: {}".format(
                COLLECTOR_NAME,
                exc
            ),
            file=sys.stderr
        )

        return 1

    except Exception as exc:
        print(
            "{}: unexpected error: {}".format(
                COLLECTOR_NAME,
                exc
            ),
            file=sys.stderr
        )

        return 1


if __name__ == "__main__":
    sys.exit(main())
    